"""Stripe Checkout reservations. A lease serializes creation, the Stripe key survives retries."""
import asyncio
import os
import secrets
import string
import time
from uuid import uuid4

from dotenv import load_dotenv
from fastapi import HTTPException
import stripe

from api.controllers.unlock_orders import record_payment, update_unpaid_session


load_dotenv()
stripe_client = stripe.StripeClient(
    os.environ["STRIPE_API_KEY"], max_network_retries=1,
    http_client=stripe.RequestsClient(timeout=8),
)
sessions = stripe_client.v1.checkout.sessions


async def retrieve_session(session_id):
    try:
        session = await asyncio.to_thread(sessions.retrieve, session_id)
    except stripe.InvalidRequestError:
        raise HTTPException(402, "Payment session not found") from None
    except Exception:
        raise HTTPException(502, "Payment verification unavailable") from None
    return session.to_dict()


frontend_url = os.environ["FRONTEND_URL"]
unlock_price_id = os.environ["STRIPE_UNLOCK_PRICE_ID"]
CHECKOUT_SECONDS = 3600
CREATE_LEASE_SECONDS = 45


def _attempt(owner):
    # Freeze mutable config and the expiry for every retry of this key.
    return {
        "id": str(uuid4()), "owner": owner, "price": unlock_price_id, "origin": frontend_url,
        "expires_at": int(time.time()) + CHECKOUT_SECONDS,
        "label": "qr_hd_" + "".join(secrets.choice(string.ascii_lowercase) for _ in range(8)),
    }


def _params(attempt, image_id):
    page = f"{attempt['origin']}/images/{image_id}"
    return {
        "line_items": [{"price": attempt["price"], "quantity": 1}],
        "mode": "payment", "expires_at": attempt["expires_at"],
        "integration_identifier": attempt["label"],
        "success_url": page + "?stripe_session_id={CHECKOUT_SESSION_ID}",
        "cancel_url": page + "?canceled=true",
        "client_reference_id": attempt["owner"],
        "metadata": {"image_id": image_id, "attempt_id": attempt["id"]},
    }


async def create_session(images, image, guard):
    previous = image.get("checkout")
    attempt = previous or _attempt(image["user_id"])
    now = time.time()
    lease = str(uuid4())
    if previous:
        condition = {"checkout.id": attempt["id"], "checkout.session_id": None,
                     "checkout.lease_until": {"$lte": now}}
    else:
        condition = {"checkout": {"$exists": False}}
    reserved = await images.update_one(
        {**guard, **condition},
        {"$set": {"checkout": {**attempt, "lease": lease, "lease_until": now + CREATE_LEASE_SECONDS}}},
    )
    if not reserved.matched_count:
        raise HTTPException(409, "CheckoutInProgress")

    claim = {"_id": image["_id"], "checkout.id": attempt["id"], "checkout.lease": lease}
    try:
        response = await asyncio.to_thread(
            sessions.create, _params(attempt, str(image["_id"])),
            options={"idempotency_key": attempt["id"]},
        )
    except Exception:
        # A timeout is ambiguous. Leave the key in place for the next request.
        await images.update_one(claim, {"$set": {"checkout.lease_until": 0}})
        raise HTTPException(502, "Checkout unavailable") from None

    stored = await images.update_one(
        claim, {"$set": {"checkout.session_id": response.id},
                "$unset": {"checkout.lease": "", "checkout.lease_until": ""}},
    )
    if not stored.matched_count:
        raise HTTPException(409, "CheckoutInProgress")
    return {**attempt, "session_id": response.id}


async def refresh_checkout(images, image):
    """Return an open session or None after a confirmed release. Never trust a cancel URL."""
    attempt = image["checkout"]
    session_id = attempt.get("session_id")
    if not session_id:
        # No URL can leave our server until the ID is stored. Stripe's fixed
        # expiry also bounds an unacknowledged create, even after a crash.
        if time.time() >= attempt["expires_at"]:
            await images.update_one(
                {"_id": image["_id"], "checkout.id": attempt["id"], "checkout.session_id": None},
                {"$unset": {"checkout": ""}},
            )
            return None
        raise HTTPException(409, "CheckoutInProgress")

    session = await retrieve_session(session_id)
    if session.get("payment_status") == "paid":
        if await record_payment(images, session) == "review":
            raise HTTPException(409, "PaymentReview")
        raise HTTPException(409, "PaymentRecorded")
    if session.get("status") == "expired":
        await update_unpaid_session(images, session, terminal=True)
        return None
    if session.get("status") == "complete" or attempt.get("settling"):
        raise HTTPException(409, "PaymentProcessing")
    if session.get("status") != "open" or not session.get("url"):
        raise HTTPException(502, "Checkout unavailable")
    return session
