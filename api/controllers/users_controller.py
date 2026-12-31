# Libraries Import
from fastapi import HTTPException
from bson import ObjectId
import logging
import os
from datetime import datetime
from fastapi.responses import JSONResponse
import certifi
import motor.motor_asyncio as motor

# App imports
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError
from api.schemas.schemas import User, UserAuth
from api.utils.identity import email_key, ensure_email_index

logger = logging.getLogger(__name__)

# ---------------------------- INITIALIAZE CLIENT ---------------------------- #
mongo_url = os.environ["MONGO_URL"]
_tls = {"tlsCAFile": certifi.where()} if "localhost" not in mongo_url else {}
client = motor.AsyncIOMotorClient(mongo_url, **_tls)
db = client.get_database("QART")
users = db.get_collection("users")
images = db.get_collection("images")

# ---------------------------------------------------------------------------- #
#                                 GET USER INFO                                #
# ---------------------------------------------------------------------------- #

async def get_user_info(email):
    try:
        logged_in_user = await users.find_one({"email_key": email_key(email)})
        if logged_in_user:
            user_instance = User(**logged_in_user)
            return user_instance
        else:
            raise HTTPException(status_code=404, detail="User not found")
    except HTTPException:
        raise
    except Exception:
        logger.error("Could not load account")
        raise HTTPException(status_code=500, detail="Internal server error")

# ---------------------------------------------------------------------------- #
#                               AUTHENTICATE USER                              #
# ---------------------------------------------------------------------------- #

async def authenticate_user(user_auth: UserAuth):
    try:
        key = email_key(user_auth.email)
        if not key or "@" not in key or len(user_auth.auth_providers) != 1:
            raise HTTPException(400, "Invalid account")
        provider = user_auth.auth_providers[0].model_dump()
        if provider["provider"] == "email":
            provider["providerId"] = key

        await ensure_email_index(users)
        identity = {"email_key": key}
        try:
            account = await users.find_one_and_update(
                identity,
                {"$setOnInsert": {
                    "name": user_auth.name, "email": key, "picture": user_auth.picture,
                    "auth_providers": [provider], "image_counts": {},
                }},
                upsert=True, return_document=ReturnDocument.AFTER,
            )
        except DuplicateKeyError:
            # Another callback may have won the first insert.
            account = await users.find_one(identity)
            if not account:
                raise

        if email_key(account["email"]) != key:
            raise HTTPException(409, "Account email conflict")
        user_id = account["_id"]
        if not any(p["provider"] == provider["provider"] for p in account["auth_providers"]):
            await users.update_one(
                {"_id": user_id, "auth_providers.provider": {"$ne": provider["provider"]}},
                {"$push": {"auth_providers": provider}},
            )
        # A different identity at an already linked provider needs review.
        if provider["provider"] != "email" and not await users.find_one(
            {"_id": user_id, "auth_providers": {"$elemMatch": provider}}, {"_id": 1},
        ):
            raise HTTPException(409, "Provider conflict")

        if user_auth.guest_id and user_auth.guest_id.startswith("guest_"):
            from api.controllers.runware_jobs import transfer_guest_jobs

            await transfer_guest_jobs(user_auth.guest_id, str(user_id))
            await images.update_many(
                {"user_id": user_auth.guest_id},
                {"$set": {"user_id": str(user_id)}},
            )

        return JSONResponse(content={"message": "User authenticated successfully"})
    except HTTPException:
        raise
    except Exception:
        logger.error("Account bootstrap failed")
        raise HTTPException(status_code=500, detail="Internal server error")

# ---------------------------------------------------------------------------- #
#                             INCREMENT USER COUNT                             #
# ---------------------------------------------------------------------------- #

async def increment_user_count(user_id, service_config):
    try:
        # Skip database operations for guest users
        if str(user_id).startswith('guest_'):
            return

        current_year = datetime.utcnow().year
        current_month = datetime.utcnow().month

        # Get values from service_config
        upscale_resize = service_config.get("upscale_resize")
        download = service_config.get("download")

        # ------------------------ INCREMENT IMAGE GENERATIOM ------------------------ #
        generate = service_config.get("generate")
        if generate:
            await db["users"].update_one(
                {"_id": ObjectId(user_id)},
                {
                    "$inc": {
                        f"image_counts.{current_year}.{current_month}.generate": 1,
                    },
                    "$set": {"last_image_created_at": datetime.utcnow()},
                },
            )

        # ----------------------------- INCREMENT UPSCALE ---------------------------- #
        if upscale_resize and upscale_resize != 0:
            await db["users"].update_one(
                {"_id": ObjectId(user_id)},
                {
                    "$inc": {
                        f"image_counts.{current_year}.{current_month}.upscale": 1,
                    }
                },
            )

        # ---------------------------- INCREMENT DOWNLOAD ---------------------------- #
        if download:
            await db["users"].update_one(
                {"_id": ObjectId(user_id)},
                {
                    "$inc": {
                        f"image_counts.{current_year}.{current_month}.download": 1,
                    }
                },
            )

        logger.debug("User count incremented successfully for %s", user_id)

    except Exception:
        logger.error("Error in increment_user_count for %s", user_id, exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")


