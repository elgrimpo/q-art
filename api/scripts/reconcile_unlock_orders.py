"""Report payment queue counts. --apply repairs interrupted Mongo writes only."""
import argparse
import asyncio
from collections import Counter
import os
import sys

from bson import ObjectId
from motor.motor_asyncio import AsyncIOMotorClient

from api.controllers.unlock_orders import mark_fulfilled, reconcile_order


async def inspect_orders(db, apply=False):
    counts = Counter()
    async for order in db.unlock_orders.find({"status": {"$in": ["reconcile", "pending_hd", "review"]}}):
        status = order["status"]
        if apply and status == "reconcile":
            status = await reconcile_order(db.images, order)
        elif apply and status == "pending_hd":
            image = await db.images.find_one(
                {"_id": ObjectId(order["image_id"]), "paid_session_id": order["_id"]},
                {"unlocked": 1, "deleting": 1},
            )
            if image and image.get("unlocked"):
                await mark_fulfilled(db.images, order["image_id"], order["_id"])
                status = "fulfilled"
            elif not image or image.get("deleting"):
                await db.unlock_orders.update_one(
                    {"_id": order["_id"], "status": "pending_hd"},
                    {"$set": {"status": "review", "reason": "image_unavailable"}},
                )
                status = "review"
        counts[status] += 1
    return counts


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    client = AsyncIOMotorClient(os.environ["MONGO_URL"])
    try:
        counts = await inspect_orders(client.QART, args.apply)
        for state in ("reconcile", "pending_hd", "review", "fulfilled"):
            print(f"{state} {counts[state]}")
    finally:
        client.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as exc:
        print(f"Reconciliation stopped ({type(exc).__name__})", file=sys.stderr)
        sys.exit(1)
