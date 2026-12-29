"""Persist Runware submission identity and recover through the same task UUID."""
import asyncio
from bson.binary import Binary
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timedelta, timezone
from io import BytesIO
import json
import logging
from time import perf_counter, time
from uuid import uuid4

from bson import ObjectId
from fastapi import HTTPException
from PIL import Image
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from api.controllers import creator_analytics
from api.controllers.images_controller import (
    db,
    s3_bucket_name,
    s3_bucket_watermarked_name,
    upload_image_to_s3,
)
from api.controllers.runware_render import MAX_PNG_BYTES, RunwareError, RunwareRender, apply_runware_recipe, build_task
from api.controllers.users_controller import increment_user_count
from api.utils.structural_score import structural_score
from api.utils.utils import (
    create_watermark, normalize_qr_url, prepare_doc, prepare_img2img_request, prepare_qr_guide,
)

logger = logging.getLogger(__name__)
jobs = db.get_collection("generation_jobs")
images = db.get_collection("images")
JOB_TIMEOUT = 270
LEASE_SECONDS = 330
MAX_ATTEMPTS = 3
ACTIVE = ["queued", "processing"]
PUBLIC_FIELDS = {"user_id": 1, "provider": 1, "status": 1, "stage": 1, "percent": 1, "eta": 1,
                 "result": 1, "error": 1, "recovery_action": 1, "preview_ready": 1, "preview_score": 1}


def now():
    return datetime.now(timezone.utc)


async def get_job(job_id):
    job = await jobs.find_one({"_id": job_id}, projection=PUBLIC_FIELDS)
    if job and job.get("result"):
        job["result"]["user_id"] = job["user_id"]
    return job


async def get_preview(job_id, owner):
    return await jobs.find_one(
        {"_id": job_id, "user_id": owner, "preview_ready": True, "$or": [
            {"status": {"$in": ACTIVE}},
            {"status": "failed", "recovery_action": "retry_save", "retry_save_until": {"$gt": now()}},
        ]},
        projection={"_id": 0, "staged_preview": 1},
    )


async def retry_save(job_id, owner):
    instant = now()
    query = {
        "_id": job_id, "user_id": owner, "provider": "runware", "status": "failed",
        "recovery_action": "retry_save", "retry_save_until": {"$gt": instant},
        "png": {"$exists": True}, "image_doc": {"$exists": True},
    }
    existing_job = await jobs.find_one(query, projection={
        "funnel_identity": 1, "updated_at": 1, "provider": 1, "style_key": 1, "image_id": 1,
    })
    row = None
    if existing_job:
        update = {
            "$set": {"status": "queued", "stage": "upload", "attempts": 0, "updated_at": instant},
            "$unset": {"lease_id": "", "lease_until": "", "expires_at": "",
                       "error": "", "recovery_action": ""},
        }
        if existing_job.get("funnel_identity"):
            update["$push"] = {"funnel_events": creator_analytics.event(
                existing_job, "QR Generation Retried", f"save-{uuid4()}", instant, retry_kind="save",
            )}
        row = await jobs.find_one_and_update(
            {**query, "updated_at": existing_job["updated_at"]}, update,
            projection={"status": 1}, return_document=ReturnDocument.AFTER,
        )
    if row:
        return row["status"]
    existing = await jobs.find_one(
        {"_id": job_id, "user_id": owner, "provider": "runware"},
        projection={"status": 1, "retry_save_until": 1},
    )
    if not existing:
        raise HTTPException(404, "Generation job unavailable")
    if existing["status"] in (*ACTIVE, "succeeded"):
        return existing["status"]
    raise HTTPException(410, "The image is no longer available to save")


async def find_replay(owner, request_key):
    if request_key:
        return await jobs.find_one({"user_id": owner, "request_key": request_key}, projection={"_id": 1})
    return None


async def transfer_guest_jobs(guest_id, user_id):
    await jobs.update_many({"user_id": guest_id}, {"$set": {"user_id": user_id}})


async def enqueue(job_id, owner, key, plan, style, *, seed, website, prompt, negative_prompt,
                  qr_weight, funnel_identity=None):
    guide, modules = prepare_qr_guide(website)
    request = prepare_img2img_request(
        prompt, negative_prompt, style.sd_model, seed, guide, qr_weight, style.prompt,
        loras=style.loras, style_modifier=style.style_modifier,
    )
    apply_runware_recipe(request, plan["runware_recipe"])
    if negative_prompt.strip():
        request["negative_prompt"] += ", " + negative_prompt.strip()
    task_id = str(uuid4())
    doc = prepare_doc(
        request, seed, website, qr_weight, owner, prompt, style.prompt, style.title, str(style.id),
    ).model_dump(exclude={"id"})
    doc["controlnet1"] = {
        "model": request["controlnet_units"][1]["model_name"],
        "weight": request["controlnet_units"][1]["strength"],
        "guidance_start": request["controlnet_units"][1]["guidance_start"],
        "guidance_end": request["controlnet_units"][1]["guidance_end"],
    }
    created = now()
    row = {
        "_id": job_id, "user_id": owner, "request_owner": owner, "request_key": key or job_id,
        "provider": "runware", "release": plan["release"], "provider_id": task_id,
        "early_preview": True,
        "style_key": style.style_key, "style_version": style.version, "image_id": ObjectId(),
        "status": "queued", "stage": "prep", "percent": 0, "eta": None,
        "created_at": created, "updated_at": created, "attempts": 0,
        "task": build_task(request, task_id), "image_doc": doc, "qr_modules": modules,
    }
    if funnel_identity and creator_analytics.ingestion_key():
        row["funnel_identity"] = funnel_identity
        row["funnel_events"] = [creator_analytics.event(row, "QR Generation Started", "start", created)]
        if "retry_of_job_id" in funnel_identity["properties"]:
            row["funnel_events"].append(creator_analytics.event(
                row, "QR Generation Retried", "regenerate", created, retry_kind="regenerate",
            ))
    try:
        await jobs.insert_one(row)
    except DuplicateKeyError:
        if await get_job(job_id) is None:
            raise


async def claim(job_id=None):
    instant = now()
    query = {
        "provider": "runware",
        "$or": [
            {"status": {"$in": ACTIVE}, "$or": [
                {"lease_until": {"$exists": False}}, {"lease_until": {"$lte": instant}},
            ]},
            {"status": "failed", "recovery_action": "retry_save", "retry_save_until": {"$lte": instant}},
        ],
    }
    if job_id is not None:
        query["_id"] = job_id
    return await jobs.find_one_and_update(query, {
        "$set": {"lease_id": str(uuid4()), "lease_until": instant + timedelta(seconds=LEASE_SECONDS),
                 "status": "processing", "updated_at": instant},
        "$inc": {"attempts": 1},
    }, sort=[("created_at", 1)], return_document=ReturnDocument.AFTER)


class LeaseLost(RuntimeError):
    pass


def lease_query(row):
    return {"_id": row["_id"], "status": "processing", "lease_id": row["lease_id"],
            "lease_until": {"$gt": now()}}


async def save(row, fields, *, unset=(), event=None):
    update = {"$set": {**fields, "updated_at": now()}}
    if unset:
        update["$unset"] = dict.fromkeys(unset, "")
    if event:
        update["$push"] = {"funnel_events": event}
    result = await jobs.update_one(lease_query(row), update)
    if result.matched_count != 1:
        raise LeaseLost()


def elapsed_ms(start):
    return round((perf_counter() - start) * 1000)


async def finish(row, status, **fields):
    result = fields.get("result") or {}
    if status == "succeeded":
        fields["recovery_action"] = None
    instant = now()
    score = result.get("scannability_score", row.get("preview_score"))
    event = None
    if row.get("funnel_identity"):
        event = creator_analytics.terminal_event(row, status, instant, score, fields.get("recovery_action"))
    await save(row, {
        "status": status, "expires_at": instant + timedelta(hours=24),
        "preview_score": score, **fields,
    }, unset=("task", "image_doc", "png", "staged_preview", "preview_ready", "lease_id",
              "lease_until", "retry_save_until", "saved_objects"), event=event)
    # A metrics read failure must not change the terminal job or trigger a retry.
    try:
        projection = dict.fromkeys((
            "provider_id", "release", "rollout_revision", "style_key", "style_version",
            "status", "attempts", "provider_cost", "preview_score", "timings", "recovery_action",
        ), 1)
        event = await jobs.find_one({"_id": row["_id"]}, projection=projection)
        if event:
            logger.info("runware_preview_terminal %s", json.dumps(event, separators=(",", ":")))
    except Exception:
        logger.warning("Runware terminal metrics unavailable for job %s", row["_id"])


async def render(row):
    if "png" in row:
        return row["png"]
    provider = RunwareRender()
    try:
        if row.get("dispatch_started"):
            provider.resume(row["task"])
        else:
            # An interrupted database acknowledgement can skip the initial
            # submission. A recovered job never submits when dispatch is ambiguous.
            dispatch_epoch = time()
            created = row["created_at"].replace(tzinfo=timezone.utc).timestamp()
            await save(row, {"dispatch_started": True, "dispatch_epoch": dispatch_epoch,
                             "timings.queue_ms": max(0, round((dispatch_epoch - created) * 1000)),
                             "stage": "generate", "percent": 3})
            started = perf_counter()
            await provider.submit_task(row["task"])
            await save(row, {"timings.submission_ms": elapsed_ms(started)})
        started = perf_counter()
        output = await provider.retrieve()
        dispatch_epoch = row.get("dispatch_epoch") if row.get("dispatch_started") else dispatch_epoch
        timing = {"timings.last_result_wait_ms": elapsed_ms(started)}
        if dispatch_epoch is not None:
            timing["timings.dispatch_to_validated_png_ms"] = max(0, round((time() - dispatch_epoch) * 1000))
        await save(row, {"png": output["png"], "provider_cost": output["cost"],
                         "stage": "processing", "percent": 62, **timing})
        return output["png"]
    finally:
        await provider.close()


def encode_preview(image):
    with BytesIO() as buffer:
        image.save(buffer, format="PNG")
        if buffer.tell() > MAX_PNG_BYTES:
            return None
        return buffer.getvalue()


async def publish(row, png):
    existing = await images.find_one({"_id": row["image_id"]})
    if existing:
        return existing
    doc = row["image_doc"]
    started = perf_counter()
    original = Image.open(BytesIO(png))
    original.load()
    decode_ms = elapsed_ms(started)
    started = perf_counter()
    scannability = None
    try:
        score = await asyncio.to_thread(structural_score, original, normalize_qr_url(doc["content"]))
        scannability = score.score
    except Exception:
        logger.warning("Runware scoring failed for job %s", row["_id"])
    scoring_ms = elapsed_ms(started)
    started = perf_counter()
    watermarked = await asyncio.to_thread(create_watermark, original, row["qr_modules"])
    if watermarked is None:
        raise RuntimeError("Failed to create the watermarked preview")
    fields = {"stage": "upload", "percent": 70, "timings.decode_ms": decode_ms,
              "timings.scoring_ms": scoring_ms, "timings.watermark_ms": elapsed_ms(started)}
    if row.get("early_preview"):
        encoded = await asyncio.to_thread(encode_preview, watermarked)
        if encoded is not None:
            fields.update(staged_preview=Binary(encoded), preview_ready=True, preview_score=scannability)
    await save(row, fields)
    started = perf_counter()
    name = f'{row["image_id"]}.png'
    saved_objects = row.get("saved_objects", {})

    async def store_variant(variant, image, bucket):
        if variant in saved_objects:
            return saved_objects[variant]
        url = await upload_image_to_s3(image, name, bucket)
        await save(row, {"saved_objects." + variant: url})
        return url

    # Record each successful upload even if its sibling fails.
    original_url, preview_url = await asyncio.gather(
        store_variant("original", original, s3_bucket_name),
        store_variant("watermarked", watermarked, s3_bucket_watermarked_name),
        return_exceptions=True,
    )
    for output in (original_url, preview_url):
        if isinstance(output, BaseException):
            raise output
    await save(row, {"stage": "finishing", "percent": 96, "timings.upload_ms": elapsed_ms(started)})
    current = await jobs.find_one(lease_query(row), projection={"user_id": 1})
    if current is None:
        raise LeaseLost()
    started = perf_counter()
    attribution = (row.get("funnel_identity") or {}).get("properties", {})
    result = await images.insert_one({
        "_id": row["image_id"], **doc, "user_id": current["user_id"], "image_url": original_url,
        "watermarked_image_url": preview_url, "scannability_score": scannability,
        "generation_job_id": row["_id"],
        **({"generation_entry_page": attribution["entry_page"]} if attribution.get("use_case") else {}),
    })
    await save(row, {"timings.image_save_ms": elapsed_ms(started)})
    if current["user_id"].startswith("guest_"):
        return await images.find_one({"_id": result.inserted_id})
    try:
        await increment_user_count(current["user_id"], {"generate": "1"})
    except HTTPException:
        logger.warning("Runware image counter update failed for job %s", row["_id"])
    return await images.find_one({"_id": result.inserted_id})


async def run_one(job_id=None):
    row = await claim(job_id)
    if row is None:
        return False
    try:
        # A process that died after publishing may have exhausted its lease
        # attempts. Check the reserved ID before any decision to give up.
        async with asyncio.timeout(JOB_TIMEOUT):
            if row.get("recovery_action") == "retry_save":
                await finish(row, "failed", error="SaveFailed", recovery_action="contact_support")
                return True
            result = await images.find_one({"_id": row["image_id"]})
            if result is None:
                if row["attempts"] > MAX_ATTEMPTS:
                    instant = now()
                    deadline = row.get("retry_save_until", instant + timedelta(hours=1))
                    deadline = deadline.replace(tzinfo=timezone.utc)
                    if "png" in row and deadline > instant:
                        await save(row, {
                            "status": "failed", "error": "SaveFailed", "recovery_action": "retry_save",
                            "retry_save_until": deadline,
                        }, unset=("task", "lease_id", "lease_until", "expires_at"))
                    else:
                        await finish(row, "failed", error="GenerationFailed", recovery_action="contact_support")
                    return True
                result = await publish(row, await render(row))
            # A sign-in can race the image insertion. The guest transfer
            # updates the job before sweeping images, so refresh both here.
            current = await jobs.find_one(lease_query(row), projection={"user_id": 1})
            if current is None:
                raise LeaseLost()
            if result["user_id"] == row["request_owner"] and result["user_id"] != current["user_id"]:
                await images.update_one(
                    {"_id": row["image_id"], "user_id": row["request_owner"]},
                    {"$set": {"user_id": current["user_id"]}},
                )
                result["user_id"] = current["user_id"]
            result["_id"] = str(result["_id"])
            await finish(row, "succeeded", stage="finishing", percent=100, result=result)
    except RunwareError:
        logger.warning("Runware task rejected or invalid for job %s", row["_id"])
        await finish(row, "failed", error="GenerationFailed", recovery_action="new_variation")
    except LeaseLost:
        logger.warning("Runware lease expired for job %s", row["_id"])
    except (Exception, asyncio.CancelledError) as exc:
        # Another worker may resume polling or publishing once the lease is
        # released. A positive delay avoids a hot loop on storage outages.
        try:
            delay = (1, 5, 20)[min(row["attempts"], 3) - 1]
            instant = now()
            event = None
            if row.get("funnel_identity") and row.get("recovery_action") != "retry_save":
                event = creator_analytics.event(
                    row, "QR Generation Retried", f"reconcile-{row['lease_id']}", instant,
                    retry_kind="reconcile", attempt=row["attempts"],
                )
            fields = {"lease_until": instant + timedelta(seconds=delay)}
            if row.get("recovery_action") != "retry_save":
                fields["recovery_action"] = "reconciling"
            await save(row, fields, event=event)
        except Exception:
            logger.warning("Could not release Runware lease %s", row["_id"])
        if isinstance(exc, asyncio.CancelledError):
            raise
        logger.warning("Runware job will reconcile %s (%s)", row["_id"], type(exc).__name__)
    return True


async def reconcile():
    while True:
        try:
            if await run_one():
                continue
        except Exception:
            logger.exception("Runware job reconciliation failed")
        await asyncio.sleep(1)


@asynccontextmanager
async def lifespan(app):
    await jobs.create_index("expires_at", expireAfterSeconds=0)
    await jobs.create_index([("request_owner", 1), ("request_key", 1)], unique=True)
    await jobs.create_index([("user_id", 1), ("request_key", 1)])
    await jobs.create_index([("status", 1), ("lease_until", 1), ("created_at", 1)])
    api_key = creator_analytics.ingestion_key()
    if api_key:
        await jobs.create_index("funnel_events.insert_id", sparse=True)
    workers = [asyncio.create_task(reconcile())]
    if api_key:
        workers.append(asyncio.create_task(creator_analytics.run_delivery(jobs, api_key)))
    try:
        yield
    finally:
        for worker in workers:
            worker.cancel()
        with suppress(asyncio.CancelledError):
            await asyncio.gather(*workers)
