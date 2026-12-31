# Libraries Imports
from fastapi import HTTPException
from dotenv import load_dotenv
import requests as requests
import os
import logging
import asyncio
from bson import ObjectId
import aioboto3
from pymongo import DESCENDING, ASCENDING
import motor.motor_asyncio as motor
from typing import Optional
from io import BytesIO
import certifi
from datetime import datetime, timedelta



# App imports
from api.utils.utils import createImagesFilterQuery, prepare_doc
from api.utils.image_storage import hd_object_key, image_buckets
from api.controllers.checkout_sessions import refresh_checkout
from api.controllers.unlock_orders import mark_fulfilled


load_dotenv()

logger = logging.getLogger(__name__)

# ---------------------------- INITIALIZE CLIENTS ---------------------------- #

# MongoDB
mongo_url = os.environ["MONGO_URL"]
_tls = {"tlsCAFile": certifi.where()} if "localhost" not in mongo_url else {}
client = motor.AsyncIOMotorClient(mongo_url, **_tls)
db = client.get_database("QART")
users = db.get_collection("users")
images = db.get_collection("images")

# S3
s3_bucket_name, s3_bucket_watermarked_name = image_buckets(os.environ)
s3_session = aioboto3.Session()

# Tried caching a single long-lived client here to skip the per-call
# TCP+TLS handshake, but reverted: aiobotocore's connector defaults to a
# 12s keepalive, and real generate requests land minutes apart, so the
# pooled connection is always already dead by the next call — the client
# then pays a failed-reuse-and-retry penalty on top of a fresh handshake,
# which measured *slower* than just opening a new client every time.


# ---------------------------------------------------------------------------- #
#                                 INSERT IMAGE DOC                             #
# ---------------------------------------------------------------------------- #
async def create_image_doc(req, seed, website, qr_weight, user_id, prompt, style_prompt, style_title, style_id=None):
    try:
        # Prepare the document
        doc = prepare_doc(
            req, seed, website, qr_weight, user_id, prompt, style_prompt, style_title, style_id
        )

        # Insert image document into MongoDB
        result = await db["images"].insert_one(doc.dict())

        # Return the inserted image ID
        return str(result.inserted_id)

    except Exception:
        logger.error("Error in create_image_doc", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal Server Error")



# ---------------------------------------------------------------------------- #
#                                 UPLOAD IMAGE                                 #
# ---------------------------------------------------------------------------- #
    
async def upload_image_to_s3(image, object_name, s3_bucket_name):
    try:
        # Convert the PIL Image to bytes
        buffer = BytesIO()
        image.save(buffer, format="PNG")
        buffer.seek(0)

        # Create an aioboto3 client
        async with s3_session.client(
            "s3",
            aws_access_key_id=os.environ["AWS_ACCESS_KEY_ID"],
            aws_secret_access_key=os.environ["AWS_SECRET_ACCESS_KEY"],
        ) as s3_client:
            # Upload file to S3 asynchronously
            await s3_client.upload_fileobj(buffer, s3_bucket_name, object_name)

            # Create image_url for image doc
            image_url = f"https://{s3_bucket_name}.s3.us-west-1.amazonaws.com/{object_name}"

        return image_url

    except Exception:
        logger.error("S3 upload failed", exc_info=True)
        raise HTTPException(status_code=500, detail="S3 upload failed")

def require_saved_variants(image):
    if not all(
        isinstance(image.get(field), str) and image[field].strip()
        for field in ("image_url", "watermarked_image_url")
    ):
        raise HTTPException(409, "Image is still being saved")


async def require_checkout_original(image_id):
    try:
        async with asyncio.timeout(8):
            async with s3_session.client(
                "s3",
                aws_access_key_id=os.environ["AWS_ACCESS_KEY_ID"],
                aws_secret_access_key=os.environ["AWS_SECRET_ACCESS_KEY"],
            ) as s3_client:
                original = await s3_client.head_object(
                    Bucket=s3_bucket_name, Key=f"{image_id}.png",
                )
    except Exception as exc:
        logger.warning("Checkout original unavailable for image %s (%s)", image_id, type(exc).__name__)
        raise HTTPException(503, "Image is currently unavailable for purchase") from None
    if not original.get("ContentLength", 0):
        raise HTTPException(503, "Image is currently unavailable for purchase")


# ---------------------------------------------------------------------------- #
#                                 UPDATE IMAGE                                 #
# ---------------------------------------------------------------------------- #


async def update_image(document_id, update_data):
    try:
        # Update image with provided data dict
        updated_image = await db["images"].find_one_and_update(
            {"_id": ObjectId(document_id)}, {"$set": update_data}, return_document=True
        )

        if updated_image:
            # Convert ObjectIds to strings
            updated_image["_id"] = str(updated_image["_id"])
            return updated_image

        else:
            return {
                "message": f"Image with id {document_id} not found.",
            }

    except Exception:
        logger.error("Error updating document %s", document_id, exc_info=True)
        return {
            "message": f"Error updating document: {document_id}",
        }


# ---------------------------------------------------------------------------- #
#                                  GET IMAGE BY ID                             #
# ---------------------------------------------------------------------------- #


# Publication is opt-in. Historical documents without is_shared stay private.
PREVIEW = {"watermarked_image_url": {"$type": "string", "$ne": ""}}
SHARED = {"is_shared": True, **PREVIEW}
SAVED = {"$or": [
    PREVIEW,
    {"unlocked": True, "image_url": {"$type": "string", "$ne": ""}},
]}
PUBLIC_FIELDS = ("width", "height", "style_title", "is_hero", "scannability_score")
OWNER_FIELDS = (
    "user_id", "created_at", "prompt", "negative_prompt", "style_id", "content", "seed",
    "qr_weight", "unlocked", "unlock_pending", "generation_job_id", "generation_entry_page",
)
ADMIN_FIELDS = ("featured", "created_at", "style_id", "hd_version", "hd_provider", "hd_model",
                "sd_model", "steps", "query_type")


def _fields(image, names):
    return {key: image[key] for key in names if key in image}


def public_image(image, viewer_id=None):
    image_id = str(image["_id"])
    likes = image.get("likes") or []
    result = {
        "_id": image_id, **_fields(image, PUBLIC_FIELDS),
        "is_shared": image.get("is_shared") is True,
        "likes_count": len(likes),
        "liked_by_me": bool(viewer_id and any(like.get("userId") == viewer_id for like in likes)),
    }
    if image.get("watermarked_image_url"):
        result["watermarked_image_url"] = f"/api/images/preview/{image_id}"
    return result


def owner_image(image, *, is_admin=False):
    result = {**public_image(image, image["user_id"]), **_fields(image, OWNER_FIELDS)}
    if is_admin:
        result.update(_fields(image, ADMIN_FIELDS))
    return result


def admin_image(image, viewer_id=None):
    return {**public_image(image, viewer_id), **_fields(image, ADMIN_FIELDS)}


def _object_id(value):
    if not ObjectId.is_valid(value):
        raise HTTPException(404, "Image not found")
    return ObjectId(value)


def _visible_to(viewer):
    # A prior purchase without a watermark is still downloadable by its owner.
    if viewer and viewer.get("is_admin"):
        return SAVED
    if viewer:
        return {"$or": [SHARED, {"user_id": viewer["user_id"], **SAVED}]}
    return SHARED


async def preview_object_key(id, viewer):
    query = {"_id": _object_id(id), **_visible_to(viewer), **PREVIEW}
    record = await db["images"].find_one(query, projection={"_id": 1})
    if not record:
        raise HTTPException(404, "Preview not found")
    return f'{record["_id"]}.png'


async def get_image(id, viewer=None):
    image = await db["images"].find_one({"_id": _object_id(id), **_visible_to(viewer)})
    if not image:
        raise HTTPException(404, "Image not found")
    if viewer and image.get("user_id") == viewer["user_id"]:
        return owner_image(image, is_admin=viewer.get("is_admin"))
    if viewer and viewer.get("is_admin"):
        return admin_image(image, viewer["user_id"])
    return public_image(image, viewer and viewer["user_id"])


async def set_sharing(id, user_id, shared):
    query = {"_id": _object_id(id), "user_id": user_id}
    changes = {"is_shared": shared, "sharing_updated_at": datetime.utcnow()}
    if shared:
        query.update(PREVIEW)
        query["deleting"] = {"$ne": True}
    else:
        changes.update(featured=False, is_hero=False)
    result = await images.update_one(query, {"$set": changes})
    if not result.matched_count:
        raise HTTPException(404, "Image not found")
    return {"is_shared": shared}


async def get_images(
    page: int = 1,
    likes: Optional[str] = None,
    time_period: Optional[str] = None,
    image_style: Optional[str] = None,
    images_per_page: int = 12,
    sort_by: str = "Newest",
    scope: str = "public",
    viewer=None,
):
    viewer_id = viewer and viewer["user_id"]
    query = createImagesFilterQuery(time_period=time_period, image_style=image_style)
    if scope == "public":
        query.update(SHARED, featured=True)
    elif not viewer_id:
        raise HTTPException(401, "Sign-in required")
    elif scope == "mine":
        query.update(SAVED, user_id=viewer_id)
    elif scope == "admin" and viewer.get("is_admin"):
        query.update(SAVED, user_id={"$ne": viewer_id})
    else:
        raise HTTPException(403, "Access denied")
    if likes == "Liked by me":
        if not viewer_id:
            raise HTTPException(401, "Sign-in required")
        query["likes.userId"] = viewer_id

    offset = (page - 1) * images_per_page
    if sort_by == "Most Liked":
        cursor = db["images"].aggregate([
            {"$match": query},
            {"$addFields": {"likes_count": {"$size": {"$ifNull": ["$likes", []]}}}},
            {"$sort": {"likes_count": DESCENDING, "created_at": DESCENDING}},
            {"$skip": offset},
            {"$limit": images_per_page},
        ])
    else:
        order = ASCENDING if sort_by == "Oldest" else DESCENDING
        cursor = db["images"].find(query).sort([("created_at", order)]).skip(offset).limit(images_per_page)

    rows = await cursor.to_list(length=images_per_page)
    if scope == "mine":
        return [owner_image(row, is_admin=viewer.get("is_admin")) for row in rows]
    serialize = admin_image if scope == "admin" else public_image
    return [serialize(row, viewer_id) for row in rows]


# ---------------------------------------------------------------------------- #
#                                 DELETE IMAGE                                 #
# ---------------------------------------------------------------------------- #


async def delete_image(id: str, user_id: str, is_admin: bool = False):
    try:
        object_id = ObjectId(id)
        object_name = f"{object_id}.png"

        # --------------------------- OWNERSHIP CHECK -------------------------- #
        image = await images.find_one({"_id": object_id})
        if not image:
            raise HTTPException(status_code=404, detail="Image not found")
        if image.get("user_id") != user_id and not is_admin:
            raise HTTPException(status_code=403, detail="Not authorized to delete this image")

        if image.get("checkout") and await refresh_checkout(images, image):
            raise HTTPException(409, "Checkout is still open")
        if image.get("paid_session_id"):
            if not image.get("unlocked"):
                raise HTTPException(409, "HD preparation is pending")
            # Publication may have succeeded just before a ledger outage.
            await mark_fulfilled(images, str(object_id), image["paid_session_id"])

        # Checkout and deletion race on the same document. Recheck payment
        # and lease state here even if the preceding snapshot was clear.
        reserved = await images.find_one_and_update(
            {"_id": object_id, "user_id": image.get("user_id"),
             "checkout": {"$exists": False}, "unlock_pending": {"$ne": True},
             "paid_session_id": image.get("paid_session_id"), "$or": [
                {"hd_lease_until": {"$exists": False}}, {"hd_lease_until": {"$lte": datetime.utcnow()}},
            ]},
            {"$set": {"deleting": True}},
            return_document=True,
        )
        if not reserved:
            raise HTTPException(409, "This image is being prepared. Please try again.")

        # --------------------------- DELETE IMAGE FROM S3 --------------------------- #
        try:
            # Create an aioboto3 client
            async with s3_session.client(
                "s3",
                aws_access_key_id=os.environ["AWS_ACCESS_KEY_ID"],
                aws_secret_access_key=os.environ["AWS_SECRET_ACCESS_KEY"],
            ) as s3_client:
                removals = [
                    s3_client.delete_object(Bucket=s3_bucket_name, Key=object_name),
                    s3_client.delete_object(Bucket=s3_bucket_watermarked_name, Key=object_name),
                ]
                if reserved.get("hd_task_id"):
                    removals.append(s3_client.delete_object(
                        Bucket=s3_bucket_name, Key=hd_object_key(str(object_id), reserved["hd_task_id"]),
                    ))
                await asyncio.gather(*removals)
        except Exception:
            # Handle S3 deletion error
            raise HTTPException(status_code=500, detail="S3 deletion failed")

        # ---------------------- DELETE IMAGE DOC FROM DATABASE ---------------------- #
        try:
            result = await db["images"].delete_one({"_id": object_id})
            if result.deleted_count == 0:
                raise HTTPException(status_code=404, detail="Image not found")
        except HTTPException:
            # Reraise HTTP exceptions for FastAPI to handle
            raise
        except Exception:
            # Handle database deletion error
            raise HTTPException(status_code=500, detail="Database deletion failed")

        return {"message": "Image and document deleted successfully"}

    except HTTPException:
        # Reraise HTTP exceptions for FastAPI to handle
        raise
    except Exception:
        logger.error("Unexpected error in delete_image", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal Server Error")

    # ---------------------------------------------------------------------------- #
    #                               TOOGLE LIKE IMAGE                              #
    # ---------------------------------------------------------------------------- #


async def toggle_like(id, user_id):

    # ----------------------------- QUERY IMAGE IN DB ---------------------------- #
    try:
        query = {"_id": _object_id(id), **_visible_to({"user_id": user_id})}
        image = await images.find_one(query)

        if not image:
            raise HTTPException(status_code=404, detail="Image not found")

        # -------------------------- UPDATE IMAGE DOC IN DB -------------------------- #
        # Update image document in DB
        likes = image.get("likes", [])
        # Check if user_id is in "likes" array
        if user_id in [like["userId"] for like in likes]:
            likes = [like for like in likes if like["userId"] != user_id]
        else:
            likes.append({"userId": user_id, "time": datetime.utcnow()})
        # Update db with updated "likes" array
        await images.update_one(query, {"$set": {"likes": likes}})

        return {"message": "Like toggled successfully"}

    except HTTPException:
        # Reraise HTTP exceptions for FastAPI to handle
        raise
    except Exception:
        logger.error("Unexpected error in toggle_like", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal Server Error")


# ---------------------------------------------------------------------------- #
#                              TOGGLE FEATURED                                  #
# ---------------------------------------------------------------------------- #


async def toggle_featured(id):
    try:
        image = await images.find_one({"_id": ObjectId(id)})
        if not image:
            raise HTTPException(status_code=404, detail="Image not found")

        new_value = not image.get("featured", False)
        update = {"featured": new_value}
        if not new_value:
            # An image can't be a hero without being featured — clear it so a
            # de-featured image never lingers as a stale hero tile.
            update["is_hero"] = False
        query = {"_id": ObjectId(id)}
        if new_value:
            query.update(SHARED)
        result = await images.update_one(query, {"$set": update})
        if not result.matched_count:
            raise HTTPException(409, "Only shared images can be featured")

        return {"message": "Featured toggled successfully", "featured": new_value}

    except HTTPException:
        raise
    except Exception:
        logger.error("Unexpected error in toggle_featured", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal Server Error")


# ---------------------------------------------------------------------------- #
#                                TOGGLE HERO                                    #
# ---------------------------------------------------------------------------- #


async def toggle_hero(id):
    try:
        image = await images.find_one({"_id": ObjectId(id)})
        if not image:
            raise HTTPException(status_code=404, detail="Image not found")

        if not image.get("featured", False):
            raise HTTPException(status_code=400, detail="Image must be featured before it can be a hero")

        new_value = not image.get("is_hero", False)
        query = {"_id": ObjectId(id), "featured": True}
        if new_value:
            query.update(SHARED)
        result = await images.update_one(query, {"$set": {"is_hero": new_value}})
        if not result.matched_count:
            raise HTTPException(409, "Only featured, shared images can be heroes")

        return {"message": "Hero toggled successfully", "is_hero": new_value}

    except HTTPException:
        raise
    except Exception:
        logger.error("Unexpected error in toggle_hero", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal Server Error")
