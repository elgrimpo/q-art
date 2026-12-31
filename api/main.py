# Libraries Import
from fastapi import Body, FastAPI, Response, Header, Depends, Query, HTTPException
from fastapi.middleware.cors import CORSMiddleware
import requests as requests
from dotenv import load_dotenv
from pymongo import DESCENDING, ASCENDING
from pydantic import ValidationError
from typing import Annotated, Optional, Literal
from starlette.middleware.sessions import SessionMiddleware
from starlette.requests import Request
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
import logging
import os
import uuid
import secrets
from urllib.parse import urlsplit
from api.controllers.runware_render import plan_runware
from api.controllers import creator_analytics, runware_jobs

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)

# App imports
from api.controllers.images_controller import get_images, get_image, owner_image, set_sharing, toggle_like, delete_image, toggle_featured, toggle_hero
from api.controllers.styles_controller import get_style
from api.controllers.users_controller import get_user_info, authenticate_user
from api.controllers.login_code_controller import request_login_code, verify_login_code
from api.controllers.payment_controller import create_unlock_checkout_session, stripe_webhook
from api.controllers.unlock_controller import unlock_image
from api.controllers.admin_controller import admin_download_image, admin_get_image_info, download_unlocked_image, download_preview
from api.schemas.schemas import GenerateInput, User, UserAuth, LoginCodeRequest, LoginCodeVerify
from api.utils.auth import get_current_user, optional_user, require_service_token, require_admin


class RedactGenerationQuery(logging.Filter):
    def filter(self, record):
        args = record.args
        if isinstance(args, tuple) and len(args) == 5:
            client, method, target, version, status = args
            if isinstance(target, str) and target.partition("?")[0] == "/api/generate/start":
                record.args = (client, method, "/api/generate/start", version, status)
        return True


logging.getLogger("uvicorn.access").addFilter(RedactGenerationQuery())


def _get_real_ip(request: Request) -> str:
    # Heroku (and most proxies) forward the real client IP in X-Forwarded-For.
    # Take the leftmost entry (the originating client).
    forwarded_for = request.headers.get("X-Forwarded-For")
    if forwarded_for:
        return forwarded_for.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


limiter = Limiter(key_func=_get_real_ip)

# ---------------------------------------------------------------------------- #
#                                INITIALIZE APP                                #
# ---------------------------------------------------------------------------- #
load_dotenv()

app = FastAPI(lifespan=runware_jobs.lifespan)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(SlowAPIMiddleware)


@app.middleware("http")
async def private_responses(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith(("/api/checkout/", "/api/images/", "/api/admin/", "/api/generate/", "/api/unlock/", "/api/user/")):
        response.headers["Cache-Control"] = "private, no-store"
    return response


# Session middleware
app.add_middleware(
    SessionMiddleware,
    secret_key=os.environ["SESSION_SECRET_KEY"],
)

# CORS middleware
origins = ["http://192.168.1.116", "https://checkout.stripe.com", "http://localhost:3000", "http://192.168.1.116.nip.io:3000", "https://dev.qr-ai.co", "https://www.qr-ai.co"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------------------- #
#                                  API ROUTES                                  #
# ---------------------------------------------------------------------------- #

# -------------------------------- USER ROUTES ------------------------------- #

# GET USER INFO
@app.get("/api/user/info")
async def get_user_info_endpoint(current_user: dict = Depends(get_current_user)):
    user = await get_user_info(current_user["email"])
    user_dict = user.dict(by_alias=True) if hasattr(user, "dict") else user
    user_dict["is_admin"] = current_user["is_admin"]
    return user_dict

# AUTHENTICATE USER (sign-in bootstrap; service-token protected)
@app.post("/api/user/auth")
async def authenticate_user_endpoint(user_auth: UserAuth, _: None = Depends(require_service_token)):
    return await authenticate_user(user_auth)

# REQUEST EMAIL LOGIN CODE (service-token protected)
@app.post("/api/user/request-code")
async def request_code_endpoint(body: LoginCodeRequest, _: None = Depends(require_service_token)):
    return await request_login_code(body.email)

# VERIFY EMAIL LOGIN CODE (service-token protected)
@app.post("/api/user/verify-code")
async def verify_code_endpoint(body: LoginCodeVerify, _: None = Depends(require_service_token)):
    return await verify_login_code(body.email, body.code)

# ------------------------------ GENERATE ROUTES ----------------------------- #

# START GENERATION (enqueues a durable Runware job)
@app.post("/api/generate/start")
@limiter.limit("20/hour")
async def generate_start_endpoint(
    request: Request,
    payload: Annotated[GenerateInput | None, Body()] = None,
    website: Annotated[str | None, Query()] = None,
    style_id: Annotated[str | None, Query()] = None,
    prompt: Annotated[str, Query()] = "",
    negative_prompt: Annotated[str, Query()] = "",
    seed: Annotated[int, Query()] = -1,
    qr_weight: Annotated[int, Query()] = 0,
    current_user: dict = Depends(get_current_user),
):
    if payload is None:
        # Keep old clients working while the frontend migrates to JSON bodies.
        try:
            payload = GenerateInput(
                website=website, style_id=style_id, prompt=prompt,
                negative_prompt=negative_prompt, seed=seed, qr_weight=qr_weight,
            )
        except ValidationError:
            raise HTTPException(422, "Invalid generation settings") from None
    website, style_id = payload.website, payload.style_id
    prompt, negative_prompt = payload.prompt, payload.negative_prompt
    seed, qr_weight = payload.seed, payload.qr_weight
    try:
        url = urlsplit(website if "://" in website else "https://" + website)
        if (url.scheme not in ("http", "https") or not url.hostname or url.username is not None
                or any(c.isspace() for c in website) or url.port == 0):
            raise ValueError
    except ValueError:
        raise HTTPException(422, "Invalid website")
    key = request.headers.get("Idempotency-Key")
    if key is not None and not 1 <= len(key) <= 128:
        raise HTTPException(422, "Invalid idempotency key")
    owner = current_user["user_id"]
    job_id = str(uuid.uuid5(uuid.NAMESPACE_URL, repr((owner, key))) if key else uuid.uuid4())
    replay = await runware_jobs.find_replay(owner, key)
    if replay:
        return {"job_id": replay["_id"]}
    if os.getenv("QART_PREVIEWS_PAUSED") == "1":
        raise HTTPException(503, "New previews are temporarily paused")
    style = await get_style(style_id)
    plan = plan_runware(style)
    if seed == -1:
        seed = secrets.randbits(32)
    await runware_jobs.enqueue(
        job_id, owner, key, plan, style, seed=seed, website=website,
        prompt=prompt, negative_prompt=negative_prompt, qr_weight=qr_weight,
        funnel_identity=creator_analytics.identity(payload.analytics, current_user, key),
    )
    return {"job_id": job_id}


# GENERATION PROGRESS
@app.get("/api/generate/progress/{job_id}")
@limiter.limit("120/minute")
async def generate_progress_endpoint(
    request: Request,
    job_id: str,
    current_user: dict = Depends(get_current_user),
):
    job = await runware_jobs.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    if job["user_id"] != current_user["user_id"]:
        raise HTTPException(status_code=403, detail="Not your job")

    response = {
        "status": job["status"],
        "percent": job["percent"],
        "stage": job["stage"],
        "eta": job["eta"],
    }
    if job["status"] == "succeeded":
        result = job["result"]
        response["result"] = owner_image(result) if result and "_id" in result else None
    elif job["status"] == "failed":
        response["error"] = job["error"]
    if job.get("preview_ready"):
        response["preview_available"] = True
        response["preview_score"] = job["preview_score"]
    if job.get("provider"):
        response["provider"] = job["provider"]
    if job.get("recovery_action"):
        response["recovery_action"] = job["recovery_action"]
    return response

@app.post("/api/generate/retry-save/{job_id}")
@limiter.limit("20/minute")
async def retry_generation_save_endpoint(
    request: Request,
    job_id: str,
    current_user: dict = Depends(get_current_user),
):
    status = await runware_jobs.retry_save(job_id, current_user["user_id"])
    return {"job_id": job_id, "status": status}


@app.get("/api/generate/preview/{job_id}")
@limiter.limit("60/minute")
async def generate_preview_endpoint(
    request: Request,
    job_id: str,
    current_user: dict = Depends(get_current_user),
):
    preview = await runware_jobs.get_preview(job_id, current_user["user_id"])
    if not preview or not preview.get("staged_preview"):
        raise HTTPException(404, "Preview unavailable", headers={"Cache-Control": "private, no-store"})
    return Response(
        content=bytes(preview["staged_preview"]), media_type="image/png",
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


# ------------------------------- IMAGE ROUTES ------------------------------- #

# GET IMAGES
@app.get("/api/images/get")
async def images_endpoint(
    page: int = Query(1, ge=1),
    scope: Literal["public", "mine", "admin"] = "public",
    likes: Optional[str] = None,
    time_period: Optional[str] = None,
    image_style: Optional[str] = None,
    images_per_page: int = Query(12, ge=1, le=100),
    sort_by: str = "Newest",
    viewer: dict | None = Depends(optional_user),
):
    return await get_images(
        page=page, scope=scope, likes=likes, time_period=time_period, image_style=image_style,
        images_per_page=images_per_page, sort_by=sort_by, viewer=viewer,
    )


@app.get("/api/images/get/{id}")
async def image_endpoint(id: str, viewer: dict | None = Depends(optional_user)):
    return await get_image(id, viewer)


@app.get("/api/images/preview/{id}")
async def preview_endpoint(id: str, viewer: dict | None = Depends(optional_user)):
    return await download_preview(id, viewer)


@app.put("/api/images/sharing/{id}")
async def sharing_endpoint(
    id: str, is_shared: bool = Body(embed=True, strict=True), current_user: dict = Depends(get_current_user),
):
    if current_user["is_guest"]:
        raise HTTPException(403, "Sign in to manage sharing")
    return await set_sharing(id, current_user["user_id"], is_shared)


# LIKE IMAGE
@app.put("/api/images/like/{id}")
async def toggle_like_endpoint(id: str, current_user: dict = Depends(get_current_user)):
    return await toggle_like(id, current_user["user_id"])

# BOOKMARK / FEATURE IMAGE (admin only)
@app.put("/api/images/bookmark/{id}")
async def toggle_featured_endpoint(id: str, _: dict = Depends(require_admin)):
    return await toggle_featured(id)

# HERO IMAGE (admin only) — requires the image to already be featured
@app.put("/api/images/hero/{id}")
async def toggle_hero_endpoint(id: str, _: dict = Depends(require_admin)):
    return await toggle_hero(id)

# DELETE IMAGE
@app.delete("/api/images/delete/{id}")
async def delete_image_endpoint(id: str, current_user: dict = Depends(get_current_user)):
    return await delete_image(id, current_user["user_id"], is_admin=current_user["is_admin"])

# ------------------------------ PAYMENTS ROUTES ----------------------------- #

@app.post('/api/checkout/unlock')
async def create_unlock_checkout_endpoint(
    image_id: str,
    current_user: dict = Depends(get_current_user),
):
    return await create_unlock_checkout_session(image_id, current_user["user_id"])

@app.post('/api/unlock/{image_id}')
async def unlock_endpoint(
    image_id: str,
    stripe_session_id: Optional[str] = None,
    current_user: dict = Depends(get_current_user),
):
    return await unlock_image(image_id, stripe_session_id, current_user["user_id"])

@app.post("/api/stripe-webhook")
async def stripe_webhook_endpoint(request: Request, stripe_signature: str = Header(None)):
    return await stripe_webhook(request, stripe_signature)

@app.get("/api/images/download/{image_id}")
async def download_image_endpoint(image_id: str, current_user: dict = Depends(get_current_user)):
    return await download_unlocked_image(image_id, current_user["user_id"])


@app.get("/api/admin/watermarked/{image_id}")
async def admin_preview_endpoint(image_id: str, viewer: dict = Depends(require_admin)):
    return await download_preview(image_id, viewer)


# ADMIN DOWNLOAD (full-res, no unlock required, no mutation of the target doc)
@app.get("/api/admin/download/{image_id}")
async def admin_download_endpoint(image_id: str, _: dict = Depends(require_admin)):
    return await admin_download_image(image_id)

# ADMIN IMAGE INFO (diagnostics only)
@app.get("/api/admin/image/{image_id}/info")
async def admin_image_info_endpoint(image_id: str, _: dict = Depends(require_admin)):
    return await admin_get_image_info(image_id)
