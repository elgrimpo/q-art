import asyncio
import base64
from datetime import datetime, timedelta
import hashlib
import io
import logging
import os
import uuid

import aioboto3
import certifi
import httpx
import motor.motor_asyncio as motor
from bson import ObjectId
from bson.errors import InvalidId
from botocore.exceptions import ClientError
from dotenv import load_dotenv
from fastapi import HTTPException
from PIL import Image

from api.controllers.images_controller import s3_bucket_name as S3_BUCKET
from api.controllers.images_controller import owner_image, require_saved_variants, update_image
from api.controllers.runware_hd import HD_SIZE, MODEL, RunwareHD
from api.controllers.runware_render import runware_api_key
from api.controllers.checkout_sessions import retrieve_session
from api.controllers.unlock_orders import mark_fulfilled, record_payment
from api.utils.image_storage import hd_object_key

load_dotenv()

logger = logging.getLogger(__name__)

mongo_url = os.environ["MONGO_URL"]
_tls = {"tlsCAFile": certifi.where()} if "localhost" not in mongo_url else {}
_motor_client = motor.AsyncIOMotorClient(mongo_url, **_tls)
_db = _motor_client.get_database("QART")
images = _db.get_collection("images")

s3_session = aioboto3.Session()

# Images are generated at 768px (see api/utils/utils.py). On unlock we upscale
# to ~2048px via fal.ai's ESRGAN endpoint. The scale is approximately 2.667.
# RealESRGAN_x4plus is the general-purpose (non-anime) model.
UPSCALE_ENDPOINT = "fal-ai/esrgan"
GENERATION_SIZE = 768
UPSCALE_SIZE = 2048
UPSCALE_MODEL = "RealESRGAN_x4plus"
UPSCALE_SCALE_FACTOR = round(UPSCALE_SIZE / GENERATION_SIZE, 4)
UPSCALE_TIMEOUT_SECONDS = 120
UPSCALE_DOWNLOAD_TIMEOUT = httpx.Timeout(60.0, connect=10.0)


async def _upscale(image_bytes: bytes) -> bytes:
    """Upscale a PNG via fal.ai ESRGAN and return the result's bytes."""
    key = os.environ.get("FAL_KEY")
    if not key:
        raise RuntimeError("fal rollback credentials unavailable")
    from fal_client import AsyncClient

    fal = AsyncClient(key=key)
    # fal can't read inline data URLs.
    image_url = await fal.upload(image_bytes, "image/png")
    result = await fal.subscribe(
        UPSCALE_ENDPOINT,
        arguments={
            "image_url": image_url,
            "scale": UPSCALE_SCALE_FACTOR,
            "model": UPSCALE_MODEL,
            "output_format": "png",
        },
        client_timeout=UPSCALE_TIMEOUT_SECONDS,
    )
    image_url = (result or {}).get("image", {}).get("url")
    if not image_url:
        raise RuntimeError("fal upscale returned no image")

    async with httpx.AsyncClient(timeout=UPSCALE_DOWNLOAD_TIMEOUT) as http_client:
        response = await http_client.get(image_url)
        response.raise_for_status()
        return response.content


async def _run_upscale(image_id: str) -> tuple[bytes, int, int]:
    """Download original from S3, upscale via fal, return (bytes, width, height)."""
    async with s3_session.client(
        "s3",
        aws_access_key_id=os.environ["AWS_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["AWS_SECRET_ACCESS_KEY"],
    ) as s3_client:
        response = await s3_client.get_object(Bucket=S3_BUCKET, Key=f"{image_id}.png")
        image_bytes = await response["Body"].read()

    upscaled_bytes = await _upscale(image_bytes)

    with Image.open(io.BytesIO(upscaled_bytes)) as img:
        width, height = img.size
    return upscaled_bytes, width, height


async def _upload_upscaled(image_id: str, image_bytes: bytes):
    async with s3_session.client(
        "s3",
        aws_access_key_id=os.environ["AWS_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["AWS_SECRET_ACCESS_KEY"],
    ) as s3_client:
        await s3_client.put_object(
            Bucket=S3_BUCKET, Key=f"{image_id}.png", Body=image_bytes
        )


HD_REQUEST_SECONDS = 24
HD_LEASE_SECONDS = 35
FAL_LEASE_SECONDS = 210
HD_SUBMISSION_RECOVERY = timedelta(minutes=1)
HD_RETRY = "Payment recorded. HD image preparation is pending. Please try again."


async def _fulfill_runware(image_id, claim, image):
    async with s3_session.client(
        "s3",
        aws_access_key_id=os.environ["AWS_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["AWS_SECRET_ACCESS_KEY"],
    ) as storage:
        task_id = image.get("hd_task_id")
        # A completed write can be recovered even if MongoDB was down or Runware's result expired.
        stored = None
        if task_id:
            try:
                stored = await storage.head_object(Bucket=S3_BUCKET, Key=hd_object_key(image_id, task_id))
            except ClientError as error:
                # S3 can report 403 for an absent key if the role lacks ListBucket.
                # An existing result still needs a successful HEAD before publication.
                if error.response["Error"]["Code"] not in {"403", "AccessDenied", "404", "NoSuchKey", "NotFound"}:
                    raise

        metadata = (stored or {}).get("Metadata", {})
        if (task_id and metadata.get("task-id") == task_id and metadata.get("sha256")
                and metadata.get("size") == str(stored["ContentLength"]) and stored["ContentLength"] > 0):
            cost = float(metadata["cost"])
        else:
            if not runware_api_key():
                raise HTTPException(503, HD_RETRY)
            source = None
            if not image.get("hd_submitted"):
                started_at = image.get("hd_started_at")
                now = datetime.utcnow()
                if started_at and now - started_at > HD_SUBMISSION_RECOVERY:
                    # The provider's UUID deduplication window must cover a replay.
                    # Beyond the recovery window, only reconcile the original UUID.
                    logger.warning("HD submission needs reconciliation for image %s", image_id)
                else:
                    original = await storage.get_object(Bucket=S3_BUCKET, Key=f"{image_id}.png")
                    async with original["Body"] as body:
                        source = await body.read()
            if not task_id:
                task_id = str(uuid.uuid4())
                recorded = await images.update_one(claim, {"$set": {
                    "hd_task_id": task_id, "hd_started_at": datetime.utcnow(),
                }})
                if not recorded.matched_count:
                    raise RuntimeError("HD claim expired before submission")

            async def accepted():
                await images.update_one(claim, {"$set": {"hd_submitted": True}})

            adapter = RunwareHD()
            try:
                png, cost = await adapter.upscale(task_id, source, accepted)
            finally:
                await adapter.close()
            key = hd_object_key(image_id, task_id)
            digest = base64.b64encode(hashlib.sha256(png).digest()).decode("ascii")
            await storage.put_object(
                Bucket=S3_BUCKET, Key=key, Body=png, ContentType="image/png", ChecksumSHA256=digest,
                Metadata={"task-id": task_id, "sha256": digest, "cost": str(cost), "size": str(len(png))},
            )
            stored = await storage.head_object(Bucket=S3_BUCKET, Key=key)
            if stored["ContentLength"] != len(png) or stored["Metadata"].get("sha256") != digest:
                raise RuntimeError("Stored HD image failed verification")

        updated = await images.find_one_and_update(claim, {"$set": {
            "unlocked": True, "unlock_pending": False, "width": HD_SIZE, "height": HD_SIZE,
            "image_url": f"https://{S3_BUCKET}.s3.us-west-1.amazonaws.com/{hd_object_key(image_id, task_id)}",
            "hd_version": 1, "hd_provider": "runware", "hd_model": MODEL, "hd_cost": cost,
        }}, return_document=True)
        if not updated:
            raise RuntimeError("HD claim expired before publication")
        return owner_image(updated)


async def _fulfill_paid_image(image, image_id, user_id, provider):
    now = datetime.utcnow()
    lock = str(uuid.uuid4())
    runware = provider == "runware" or bool(image.get("hd_task_id"))
    lease_seconds = HD_LEASE_SECONDS if runware else FAL_LEASE_SECONDS
    claim = {
        "_id": image["_id"], "user_id": user_id,
        "unlocked": {"$ne": True}, "deleting": {"$ne": True},
        "unlock_pending": True, "paid_session_id": image.get("paid_session_id"),
    }
    try:
        async with asyncio.timeout(HD_REQUEST_SECONDS if runware else 180):
            current = await images.find_one_and_update(
                {**claim, "$or": [
                    {"hd_lease_until": {"$exists": False}}, {"hd_lease_until": {"$lte": now}},
                ]},
                {"$set": {"hd_lease": lock, "hd_lease_until": now + timedelta(seconds=lease_seconds),
                          "unlock_pending": True}},
                return_document=True,
            )
            if current:
                if provider == "runware" or current.get("hd_task_id"):
                    async with asyncio.timeout(HD_REQUEST_SECONDS):
                        return await _fulfill_runware(image_id, {**claim, "hd_lease": lock}, current)
                return await _fulfill_fal(image_id)
            current = await images.find_one({"_id": image["_id"], "user_id": user_id})
            if current and current.get("unlocked"):
                return owner_image(current)
            raise HTTPException(503, HD_RETRY, headers={"Retry-After": "3"})
    except HTTPException:
        raise
    except Exception as error:
        logger.warning("HD preparation pending for image %s (%s)", image_id, type(error).__name__)
        raise HTTPException(503, HD_RETRY, headers={"Retry-After": "3"}) from None
    finally:
        try:
            async with asyncio.timeout(2):
                await images.update_one({"_id": image["_id"], "hd_lease": lock}, {
                    "$unset": {"hd_lease": "", "hd_lease_until": ""},
                })
        except Exception:
            logger.warning("HD lease will expire for image %s", image_id)


async def unlock_image(image_id: str, stripe_session_id: str | None, user_id: str) -> dict:
    try:
        object_id = ObjectId(image_id)
    except (InvalidId, TypeError):
        raise HTTPException(status_code=404, detail="Image not found")

    image = await images.find_one({"_id": object_id})
    if not image:
        raise HTTPException(status_code=404, detail="Image not found")
    if image.get("user_id") != user_id:
        raise HTTPException(status_code=403, detail="Not authorized")

    image_id = str(object_id)
    if image.get("unlocked"):
        await mark_fulfilled(images, image_id, image.get("paid_session_id"))
        return owner_image(image)

    if stripe_session_id and stripe_session_id != image.get("paid_session_id"):
        session = await retrieve_session(stripe_session_id)
        if (session.get("metadata") or {}).get("image_id") != image_id:
            raise HTTPException(400, "Session image mismatch")
        if session.get("status") != "complete" or session.get("payment_status") != "paid":
            if (session.get("status") == "complete" and session.get("payment_status") == "unpaid"
                    and (image.get("checkout") or {}).get("session_id") == stripe_session_id):
                raise HTTPException(409, "PaymentProcessing")
            raise HTTPException(402, "Payment not completed")
        outcome = await record_payment(images, session)
        if outcome == "review":
            raise HTTPException(409, "PaymentReview")
        image = await images.find_one({"_id": object_id, "user_id": user_id})
        if not image or image.get("paid_session_id") != session["id"]:
            raise HTTPException(409, "PaymentReview")
        if image.get("unlocked"):
            await mark_fulfilled(images, image_id, image["paid_session_id"])
            return owner_image(image)
    if not image.get("unlock_pending"):
        raise HTTPException(402, "Payment not confirmed")

    require_saved_variants(image)
    provider = os.getenv("QART_HD_PROVIDER", "fal")
    if provider not in {"fal", "runware"}:
        raise HTTPException(503, HD_RETRY)
    result = await _fulfill_paid_image(image, image_id, user_id, provider)
    await mark_fulfilled(images, image_id, image.get("paid_session_id"))
    return result


async def _fulfill_fal(image_id):
    # Preserve the prior in-place output when the rollback route is selected.
    try:
        upscaled_bytes, width, height = await _run_upscale(image_id)
    except Exception as error:
        logger.error("Upscale failed for image %s (%s)", image_id, type(error).__name__)
        raise HTTPException(status_code=500, detail="Image preparation failed — please try again")

    # Upload back to S3 (overwrites the 768px original with the upscaled version)
    try:
        await _upload_upscaled(image_id, upscaled_bytes)
    except Exception:
        logger.error("S3 upload failed for image %s", image_id, exc_info=True)
        raise HTTPException(status_code=500, detail="Image preparation failed — please try again")

    # Mark unlocked in DB
    update_data = {
        "unlocked": True,
        "unlock_pending": False,
        "width": width,
        "height": height,
    }
    updated = await update_image(image_id, update_data)
    if not updated or "message" in updated:
        logger.error("update_image returned an error for image %s after successful upscale", image_id)
        raise HTTPException(status_code=500, detail="Image preparation failed — please try again")
    return owner_image(updated)
