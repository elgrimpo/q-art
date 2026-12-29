import io
import logging
import os

import aioboto3
import certifi
import fal_client
import httpx
import motor.motor_asyncio as motor
import stripe
from bson import ObjectId
from bson.errors import InvalidId
from dotenv import load_dotenv
from fastapi import HTTPException
from PIL import Image

from api.controllers.images_controller import require_saved_variants, update_image

load_dotenv()

logger = logging.getLogger(__name__)

stripe.api_key = os.environ["STRIPE_API_KEY"]

mongo_url = os.environ["MONGO_URL"]
_tls = {"tlsCAFile": certifi.where()} if "localhost" not in mongo_url else {}
_motor_client = motor.AsyncIOMotorClient(mongo_url, **_tls)
_db = _motor_client.get_database("QART")
images = _db.get_collection("images")

fal = fal_client.AsyncClient(key=os.environ.get("FAL_KEY"))
s3_session = aioboto3.Session()
S3_BUCKET = "qrartimages"

# Images are generated at 768px (see api/utils/utils.py). On unlock we upscale
# to ~2048px via fal.ai's ESRGAN endpoint (Novita retired its upscale API on
# Jul 22, 2026). `scale` accepts any float in [1, 8]; 2048/768 ≈ 2.667.
# RealESRGAN_x4plus is the general-purpose (non-anime) model.
UPSCALE_ENDPOINT = "fal-ai/esrgan"
GENERATION_SIZE = 768
UPSCALE_SIZE = 2048
UPSCALE_MODEL = "RealESRGAN_x4plus"
UPSCALE_SCALE_FACTOR = round(UPSCALE_SIZE / GENERATION_SIZE, 4)
UPSCALE_TIMEOUT_SECONDS = 120
UPSCALE_DOWNLOAD_TIMEOUT = httpx.Timeout(60.0, connect=10.0)


def _verify_stripe_session(stripe_session_id: str, image_id: str):
    try:
        session = stripe.checkout.Session.retrieve(stripe_session_id)
    except stripe.error.InvalidRequestError:
        raise HTTPException(status_code=402, detail="Payment session not found")
    except Exception:
        logger.error("Stripe session retrieve failed for %s", stripe_session_id, exc_info=True)
        raise HTTPException(status_code=502, detail="Payment verification unavailable — please try again")
    if session.status != "complete" or session.payment_status != "paid":
        raise HTTPException(status_code=402, detail="Payment not completed")
    if session.metadata.get("image_id") != image_id:
        raise HTTPException(status_code=400, detail="Session image mismatch")


async def _upscale(image_bytes: bytes) -> bytes:
    """Upscale a PNG via fal.ai ESRGAN and return the result's bytes."""
    # fal can't read inline data: URLs — upload to fal storage first.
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
        raise RuntimeError(f"fal upscale returned no image: {result}")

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

    # Idempotent — already done
    if image.get("unlocked"):
        image["_id"] = str(image["_id"])
        return image

    require_saved_variants(image)

    # Verify payment authority
    if stripe_session_id:
        _verify_stripe_session(stripe_session_id, image_id)
    elif not image.get("unlock_pending"):
        raise HTTPException(status_code=402, detail="Payment not confirmed")

    # Upscale
    try:
        upscaled_bytes, width, height = await _run_upscale(image_id)
    except Exception:
        logger.error("Upscale failed for image %s", image_id, exc_info=True)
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
    return updated
