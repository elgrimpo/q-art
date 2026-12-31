"""Stripe settlement shared by checkout, signed webhooks and owner HD retries.

Only the image decides who may reserve checkout, fulfill or delete. The order
survives the image. Its initial state is itself a durable reconciliation queue,
so replay can finish after any single-document write without transactions.
"""
from datetime import datetime

from bson import ObjectId
from fastapi import HTTPException
from pymongo import ReturnDocument


def attempt_filter(attempt_id, reference, session_id):
    # A webhook can arrive before the creating request saves the session ID.
    # Keep the original payer reference across a guest-to-member transfer.
    return {
        "checkout.id": attempt_id,
        "checkout.owner": reference,
        "checkout.session_id": {"$in": [None, session_id]},
    }


async def record_payment(images, session, event_id=None):
    """Record a Stripe-confirmed payment before touching the image or doing HD work."""
    session_id = session.get("id")
    if not session_id or session.get("mode") != "payment" or session.get("payment_status") != "paid":
        raise HTTPException(400, "Invalid paid session")
    metadata = session.get("metadata") or {}
    image_id = metadata.get("image_id")
    orders = images.database.unlock_orders
    order = await orders.find_one_and_update(
        {"_id": session_id},
        {"$setOnInsert": {
            "image_id": str(ObjectId(image_id)) if ObjectId.is_valid(image_id) else None,
            "payer": session.get("client_reference_id"),
            "attempt_id": metadata.get("attempt_id"),
            "payment_intent": session.get("payment_intent") if isinstance(session.get("payment_intent"), str) else None,
            "amount_total": session.get("amount_total"), "currency": session.get("currency"),
            "event_id": event_id, "received_at": datetime.utcnow(), "status": "reconcile",
        }},
        upsert=True, return_document=ReturnDocument.AFTER,
    )
    if order["status"] == "reconcile":
        return await reconcile_order(images, order)
    return order["status"]


async def reconcile_order(images, order):
    """Bind a paid session once. An unmatched payment needs operator review."""
    session_id, image_id = order["_id"], order["image_id"]
    reference, attempt_id = order["payer"], order["attempt_id"]
    reason = "invalid_reference"
    if image_id and reference:
        # Older checkouts only supplied the owner and image. Never let one
        # displace another reservation or overwrite a different paid session.
        if attempt_id:
            match = attempt_filter(attempt_id, reference, session_id)
        else:
            match = {"$or": [
                {"user_id": reference, "checkout": {"$exists": False}},
                attempt_filter("legacy", reference, session_id),
            ]}
        image = await images.find_one_and_update(
            {"_id": ObjectId(image_id), "deleting": {"$ne": True},
             "unlocked": {"$ne": True}, "paid_session_id": None, **match},
            {"$set": {"unlock_pending": True, "paid_session_id": session_id},
             "$unset": {"checkout": ""}},
            projection={"_id": 1},
        )
        if image:
            reason = None
        else:
            current = await images.find_one(
                {"_id": ObjectId(image_id)},
                {"paid_session_id": 1, "deleting": 1, "unlocked": 1},
            )
            if not current or current.get("deleting"):
                reason = "image_unavailable"
            elif current.get("paid_session_id") == session_id:
                reason = None  # concurrent delivery or retry after an interrupted write
                if current.get("unlocked"):
                    await mark_fulfilled(images, image_id, session_id)
                    return "fulfilled"
            elif current.get("paid_session_id") or current.get("unlocked"):
                reason = "other_purchase"
            else:
                reason = "checkout_mismatch"

    outcome = {"status": "review", "reason": reason} if reason else {"status": "pending_hd"}
    await images.database.unlock_orders.update_one(
        {"_id": session_id, "status": "reconcile"}, {"$set": outcome},
    )
    return outcome["status"]


async def mark_fulfilled(images, image_id, session_id):
    if not session_id:  # Legacy purchase without a Stripe reference.
        return
    result = await images.database.unlock_orders.update_one(
        {"_id": session_id, "image_id": image_id, "status": {"$in": ["reconcile", "pending_hd"]}},
        {"$set": {"status": "fulfilled", "fulfilled_at": datetime.utcnow()}},
    )
    if not result.matched_count and not await images.database.unlock_orders.find_one(
        {"_id": session_id, "image_id": image_id, "status": "fulfilled"}, {"_id": 1},
    ):
        raise HTTPException(503, "Purchase reconciliation pending")


async def update_unpaid_session(images, session, *, terminal):
    """Only a matching expiry or async failure can release a published checkout."""
    metadata = session.get("metadata") or {}
    image_id, attempt_id = metadata.get("image_id"), metadata.get("attempt_id")
    reference, session_id = session.get("client_reference_id"), session.get("id")
    if not (ObjectId.is_valid(image_id) and reference and session_id):
        return
    if not attempt_id:
        # Pre-cutover sessions have no reservation. A signed unpaid completion
        # must still block checkout/deletion until settlement. Remember failure
        # so out-of-order completion cannot reopen the hold.
        available = {"user_id": reference, "checkout": {"$exists": False}}
        query = {"_id": ObjectId(image_id), "deleting": {"$ne": True},
                 "unlocked": {"$ne": True}, "unlock_pending": {"$ne": True}}
        if terminal:
            await images.update_one(
                {**query, "$or": [available, attempt_filter("legacy", reference, session_id)]},
                {"$unset": {"checkout": ""}, "$addToSet": {"closed_legacy_sessions": session_id}},
            )
        else:
            await images.update_one(
                {**query, **available, "closed_legacy_sessions": {"$ne": session_id}},
                {"$set": {"checkout": {
                    "id": "legacy", "owner": reference, "session_id": session_id, "settling": True,
                }}},
            )
        return
    query = {"_id": ObjectId(image_id), **attempt_filter(attempt_id, reference, session_id)}
    if terminal:
        await images.update_one(query, {"$unset": {"checkout": ""}})
    else:
        await images.update_one(query, {"$set": {
            "checkout.settling": True, "checkout.session_id": session_id,
        }})
