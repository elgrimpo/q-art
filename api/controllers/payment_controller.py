import os
import time

import stripe
from bson import ObjectId
from fastapi import HTTPException
from pymongo.errors import PyMongoError

from api.controllers.images_controller import (
    images as _images, require_checkout_original, require_saved_variants,
)
from api.controllers.runware_render import runware_api_key
from api.controllers.checkout_sessions import create_session, refresh_checkout, stripe_client
from api.controllers.unlock_orders import record_payment, update_unpaid_session


async def create_unlock_checkout_session(image_id: str, user_id: str):
    if not ObjectId.is_valid(image_id):
        raise HTTPException(404, "Image not found")
    object_id = ObjectId(image_id)
    guard = {"_id": object_id, "user_id": user_id, "deleting": {"$ne": True},
             "unlocked": {"$ne": True}, "unlock_pending": {"$ne": True}, "paid_session_id": None}
    image = await _images.find_one(
        {"_id": object_id, "deleting": {"$ne": True}},
        {"user_id": 1, "unlocked": 1, "unlock_pending": 1, "paid_session_id": 1,
         "image_url": 1, "watermarked_image_url": 1, "checkout": 1},
    )
    if image is None:
        raise HTTPException(404, "Image not found")
    if image["user_id"] != user_id:
        raise HTTPException(403, "Not authorized")
    if image.get("unlocked") or image.get("unlock_pending") or image.get("paid_session_id"):
        raise HTTPException(409, "PaymentRecorded")
    require_saved_variants(image)
    provider = os.getenv("QART_HD_PROVIDER", "fal")
    if not {"fal": os.getenv("FAL_KEY"), "runware": runware_api_key()}.get(provider):
        raise HTTPException(503, "HD checkout is temporarily unavailable")
    await require_checkout_original(str(object_id))

    attempt = image.get("checkout")
    session = None
    if attempt and (attempt.get("session_id") or time.time() >= attempt["expires_at"]):
        session = await refresh_checkout(_images, image)
        if not session:
            image.pop("checkout")
    if not session:
        image["checkout"] = await create_session(_images, image, guard)
        # A replayed create can return the original, now stale, open response.
        session = await refresh_checkout(_images, image)
    if not session or not await _images.find_one(
        {**guard, "checkout.session_id": session["id"], "checkout.settling": {"$ne": True}},
        {"_id": 1},
    ):
        raise HTTPException(409, "CheckoutInProgress")
    return {"session_url": session["url"]}


async def stripe_webhook(request, stripe_signature):
    try:
        event = stripe_client.construct_event(
            payload=await request.body(), sig_header=stripe_signature,
            secret=os.environ["STRIPE_ENDPOINT_SECRET"],
        ).to_dict()
    except (stripe.SignatureVerificationError, ValueError):
        raise HTTPException(400, "Invalid webhook") from None

    kind = event["type"]
    paid_events = {"checkout.session.completed", "checkout.session.async_payment_succeeded"}
    terminal_events = {"checkout.session.expired", "checkout.session.async_payment_failed"}
    if kind in paid_events | terminal_events:
        session = event["data"]["object"]
        if session.get("mode") != "payment":
            return {"status": "ok"}
        try:
            if session.get("payment_status") == "paid":
                await record_payment(_images, session, event.get("id"))
            elif kind != "checkout.session.async_payment_succeeded":
                await update_unpaid_session(_images, session, terminal=kind in terminal_events)
        except PyMongoError:
            raise HTTPException(503, "Payment recording temporarily unavailable") from None
    return {"status": "ok"}
