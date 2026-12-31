import io
import logging
import os

import aioboto3
import certifi
import motor.motor_asyncio as motor
from bson import ObjectId
from bson.errors import InvalidId
from fastapi import HTTPException
from fastapi.responses import StreamingResponse

from api.utils.image_storage import hd_object_key
from api.controllers.images_controller import s3_bucket_name as S3_BUCKET
from api.controllers.images_controller import admin_image, preview_object_key, s3_bucket_watermarked_name

logger = logging.getLogger(__name__)

mongo_url = os.environ["MONGO_URL"]
_tls = {"tlsCAFile": certifi.where()} if "localhost" not in mongo_url else {}
_client = motor.AsyncIOMotorClient(mongo_url, **_tls)
_db = _client.get_database("QART")
images = _db.get_collection("images")

s3_session = aioboto3.Session()


async def _download_from_s3(object_key: str, bucket=S3_BUCKET) -> bytes:
    async with s3_session.client(
        "s3",
        aws_access_key_id=os.environ["AWS_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["AWS_SECRET_ACCESS_KEY"],
    ) as s3_client:
        response = await s3_client.get_object(Bucket=bucket, Key=object_key)
        return await response["Body"].read()


async def download_preview(image_id, viewer):
    key = await preview_object_key(image_id, viewer)
    try:
        data = await _download_from_s3(key, s3_bucket_watermarked_name)
    except Exception:
        raise HTTPException(502, "Preview unavailable") from None
    return StreamingResponse(io.BytesIO(data), media_type="image/png", headers={
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
    })


async def admin_download_image(image_id: str) -> StreamingResponse:
    try:
        object_id = ObjectId(image_id)
    except (InvalidId, TypeError):
        raise HTTPException(status_code=404, detail="Image not found")

    image = await images.find_one({"_id": object_id})
    if not image:
        raise HTTPException(status_code=404, detail="Image not found")

    return await _original_download(str(object_id), image)


async def download_unlocked_image(image_id: str, user_id: str) -> StreamingResponse:
    try:
        object_id = ObjectId(image_id)
    except (InvalidId, TypeError):
        raise HTTPException(status_code=404, detail="Image not found") from None
    image = await images.find_one(
        {"_id": object_id, "user_id": user_id, "unlocked": True}, projection={"_id": 1, "hd_version": 1, "hd_task_id": 1},
    )
    if not image:
        raise HTTPException(status_code=404, detail="Unlocked image not found")
    return await _original_download(str(object_id), image)


async def _original_download(image_id: str, image: dict) -> StreamingResponse:
    object_key = f"{image_id}.png"
    if image.get("hd_version") == 1:
        object_key = hd_object_key(image_id, image["hd_task_id"])
    try:
        image_bytes = await _download_from_s3(object_key)
    except Exception:
        logger.error("Original download failed for image %s", image_id, exc_info=True)
        raise HTTPException(status_code=500, detail="Image download failed — please try again")

    return StreamingResponse(
        io.BytesIO(image_bytes),
        media_type="image/png",
        headers={"Cache-Control": "private, no-store", "Content-Disposition": f'attachment; filename="QR-art-{image_id}.png"'},
    )


async def admin_get_image_info(image_id: str) -> dict:
    try:
        object_id = ObjectId(image_id)
    except (InvalidId, TypeError):
        raise HTTPException(status_code=404, detail="Image not found")

    doc = await images.find_one({"_id": object_id})
    if not doc:
        raise HTTPException(status_code=404, detail="Image not found")

    return {"doc": admin_image(doc)}
