import qrcode
from types import SimpleNamespace
# Libraries Import
import requests as requests
import datetime
import re
import base64
from io import BytesIO
from datetime import datetime, timedelta
from typing import Optional, List
from PIL import Image
from novita_client import *


# App imports
from api.schemas.schemas import ImageDoc, ControlNet

# ---------------------------------------------------------------------------- #
#                        SHORT PROMPT QUALITY SUFFIX                           #
# ---------------------------------------------------------------------------- #

SHORT_PROMPT_THRESHOLD = 7
QUALITY_SUFFIX = "highly detailed, dramatic lighting, rich atmosphere, intricate composition, vibrant colors"

# ---------------------------------------------------------------------------- #
#                            NORMALIZE QR URL                                  #
# ---------------------------------------------------------------------------- #


def normalize_qr_url(url: str) -> str:
    """Strip protocol, www., and root trailing slash to reduce QR complexity."""
    url = re.sub(r'^https?://', '', url)
    url = re.sub(r'^www\.', '', url)
    # Strip trailing slash only for root URLs (no path beyond /)
    if url.endswith('/') and url.count('/') == 1:
        url = url.rstrip('/')
    return url


# ---------------------------------------------------------------------------- #
#                                  PARSE SEED                                  #
# ---------------------------------------------------------------------------- #


def parse_seed(metadata):
    # Use regular expression to find the value associated with 'Seed'
    match = re.search(r"Seed: (\d+)", metadata)

    # Check if the 'Seed' key is found
    if match:
        seed_value = match.group(1)
        return int(seed_value)
    else:
        return None

# ---------------------------------------------------------------------------- #
#                        FIT QR TO OUTPUT ASPECT RATIO                         #
# ---------------------------------------------------------------------------- #


def fit_qr_to_canvas(qr_base64: str, width: int, height: int) -> str:
    """Place the square QR on a canvas that matches the OUTPUT aspect ratio.

    The generated image is width x height (e.g. 768x1152), but the raw QR is
    square. Feeding a square control image into a non-square generation lets
    the API resize it however it likes — typically a stretch, which turns the
    QR's white quiet-zone border into a blown-up bright frame and is the most
    likely cause of the "edges brighter than the middle" look.

    Instead we build the control image ourselves at exactly width x height:
      * the QR is scaled (never stretched) to the shorter side so it stays
        square and scannable,
      * it's centered, and
      * the padding is filled WHITE — the same tone as the QR's own quiet
        zone — so the whole background reads as one uniform brightness with no
        inside/outside step for the brightness ControlNet to amplify.

    NEAREST resampling keeps the module edges hard (bilinear would soften them
    and hurt scannability — same reason the QR is saved as PNG upstream).
    """
    try:
        qr = Image.open(BytesIO(base64.b64decode(qr_base64))).convert("RGB")
    except Exception:
        # Non-image input (e.g. placeholder strings in unit tests). Nothing to
        # fit, so hand back what we were given.
        return qr_base64

    side = min(width, height)
    qr_square = qr.resize((side, side), Image.NEAREST)

    canvas = Image.new("RGB", (width, height), (255, 255, 255))
    canvas.paste(qr_square, ((width - side) // 2, (height - side) // 2))

    buf = BytesIO()
    canvas.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


# ---------------------------------------------------------------------------- #
#                            PREPARE IMG2IMG REQUEST                           #
# ---------------------------------------------------------------------------- #


def prepare_qr_guide(website):
    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_H,
        box_size=10,
        border=4,
    )
    qr.add_data(normalize_qr_url(website))

    qr_image = qr.make_image(fill_color="black", back_color="white")

    buffer = BytesIO()
    # PNG (lossless) keeps the QR edges crisp — JPEG compression softens the
    # sharp module borders that ControlNet depends on, hurting scannability.
    qr_image.save(buffer, format="PNG")
    buffer.seek(0)
    return base64.b64encode(buffer.getvalue()).decode("ascii"), qr.modules_count


def prepare_img2img_request(
    prompt,
    negative_prompt,
    sd_model,
    seed,
    image_base64_str,
    qr_weight,
    style_prompt,
    loras=None,
    style_modifier: float = 0,
):
    user_prompt = prompt.strip()
    style_prompt = (style_prompt or "").lstrip(", ")
    filler = f", {QUALITY_SUFFIX}" if len(user_prompt.split()) < SHORT_PROMPT_THRESHOLD else ""
    full_prompt = f"{user_prompt}{filler}, {style_prompt}" if style_prompt else f"{user_prompt}{filler}"

    # Output canvas dimensions — the single source of truth for this request.
    # The init image and the QR control image are both built at this exact
    # size so nothing gets stretched by the API's default resize. Change the
    # ratio here and everything downstream follows.
    width = 768
    height = 768

    # Neutral gray init, matched to the OUTPUT aspect ratio (was a fixed
    # 768x768 square that the API then stretched to width x height).
    gray = Image.new("RGB", (width, height), (128, 128, 128))
    _buf = BytesIO()
    gray.save(_buf, format="JPEG")
    gray_init_base64 = base64.b64encode(_buf.getvalue()).decode("ascii")

    # Square QR fitted onto a width x height canvas so the ControlNet input
    # shares the generation's aspect ratio and a single uniform background.
    qr_control_base64 = fit_qr_to_canvas(image_base64_str, width, height)

    req = dict(
        model_name=sd_model,
        input_image=gray_init_base64,
        prompt=full_prompt,
        negative_prompt="blurry, low contrast, washed out, white margin, blank border, empty corners, negative space, vignette, unfinished edges, plain background, solid color frame, letterboxing, pillarboxing",
        sampler_name="DPM++ 2M Karras",
        width=width,
        height=height,
        steps=30,
        guidance_scale=7,
        seed=int(seed),
        image_num=1,
        strength=round(0.925 + (qr_weight + style_modifier) * 0.0125,2),
        loras=loras or [],
        controlnet_units=[
            # Brightness ControlNet — blends the QR's light/dark structure into
            # the art. The QR is fed directly: NO preprocessor.
            # strength = 0.4 (default) + (qr_weight + style_modifier) * 0.025; range 0.15..0.55 for combined -2..2
            Img2ImgV3ControlNetUnit(
                image_base64=qr_control_base64,
                model_name="control_v1p_sd15_brightness",
                strength=round(0.4 + (qr_weight + style_modifier) * 0.025,2),
                preprocessor=None, # this needs to be None, otherwise API breaks
                guidance_start=0.15,
                guidance_end=0.6,
            ),
            # QR Code Monster v2 — enforces the scannable QR pattern.
            Img2ImgV3ControlNetUnit(
                image_base64=qr_control_base64,
                model_name="control_v1p_sd15_qrcode_monster_v2",
                strength=round(1.40 + (qr_weight + style_modifier) * 0.05,2),
                preprocessor=None, # this needs to be None, otherwise API breaks
                guidance_start=round(0.4 - (qr_weight + style_modifier) * 0.025,2),
                guidance_end=round(0.925 + (qr_weight + style_modifier) * 0.0125,2),
            ),
        ],
    )

    return req


def prepare_runware_request(*args, **kwargs):
    request = prepare_img2img_request(*args, **kwargs)
    request["loras"] = [
        {"model_name": item.model_name, "strength": float(item.strength)}
        for item in request["loras"]
    ]
    request["controlnet_units"] = [
        {key: getattr(item, key) for key in (
            "image_base64", "model_name", "strength", "guidance_start", "guidance_end",
        )}
        for item in request["controlnet_units"]
    ]
    return request


# ---------------------------------------------------------------------------- #
#                            CREATE WATERMARKED B64 IMAGE                            #
# ---------------------------------------------------------------------------- #

# QR generation constants — must match generate_controller.py's
# qrcode.QRCode(box_size=10, border=4) exactly, since the geometry below is
# derived from the real QR's module count.
QR_BOX_SIZE = 10
QR_BORDER = 4
QR_FINDER_MODULES = 7  # a QR finder pattern is always a 7x7-module block

# Reference module count used in tests as a stand-in "typical URL" value —
# not used in badge_geometry's math (the badge tracks the QR's literal
# geometry directly, no reference/calibration point needed).
REFERENCE_MODULES = 37


def _finder_square_geometry(side, modules_count):
    """(inset, size) in pixels of the QR's finder-square block, within a
    `side`-pixel-wide square QR image with `modules_count` modules, using
    QR_BOX_SIZE/QR_BORDER — the finder pattern always sits QR_BORDER modules
    in from the corner and is QR_FINDER_MODULES modules square, regardless
    of the QR's overall module count."""
    qr_px = (modules_count + 2 * QR_BORDER) * QR_BOX_SIZE
    scale = side / qr_px
    inset = QR_BORDER * QR_BOX_SIZE * scale
    size = QR_FINDER_MODULES * QR_BOX_SIZE * scale
    return inset, size


def badge_geometry(width, height, modules_count):
    """((center_x, center_y), finder_size) for the watermark badge on a
    width x height canvas, for a QR with `modules_count` modules.

    The QR occupies its own square footprint on the canvas — side =
    min(width, height), letterboxed/centered exactly like fit_qr_to_canvas
    does — so this stays correct regardless of the canvas's overall aspect
    ratio (a plain square 768x768 generation, or a letterboxed 768x1152
    one). Within that square, this is the LITERAL top-right finder-square
    position, computed directly from the QR's real module count (see
    _finder_square_geometry) — no empirical adjustment. Verified against a
    real generation (qr_weight=0.0): the unnudged literal position lines up
    with the AI-rendered structure almost exactly, so an earlier empirical
    "nudge" (calibrated against an unverified single data point) was
    removed — it was moving the badge away from the correct spot, not
    toward it.

    finder_size is the finder square's real pixel size (it's square — a QR
    finder pattern is always QR_FINDER_MODULES x QR_FINDER_MODULES). The
    badge is resized to exactly (finder_size, finder_size) so it always
    overlaps and matches the size of the real top-right finder square,
    rather than being scaled relative to its own native asset size.
    """
    side = min(width, height)
    x_offset = (width - side) // 2
    y_offset = (height - side) // 2

    inset, size = _finder_square_geometry(side, modules_count)
    center = (x_offset + side - inset - size / 2, y_offset + inset + size / 2)

    return center, size


def create_watermark(image, modules_count):
    try:
        watermark_image_path = "api/utils/watermark.png"
        watermark = Image.open(watermark_image_path)

        # Create a copy of the original image
        watermarked_image = image.copy()

        # Place the badge over the QR's real top-right finder-square area,
        # resized to exactly match that finder square's real size.
        center, finder_size = badge_geometry(*watermarked_image.size, modules_count)
        badge_size = (round(finder_size), round(finder_size))
        if badge_size != watermark.size:
            watermark = watermark.resize(badge_size, Image.LANCZOS)

        position = (
            round(center[0] - badge_size[0] / 2),
            round(center[1] - badge_size[1] / 2),
        )

        watermarked_image.paste(watermark, position, watermark)

        # Convert to base64
        buffered = BytesIO()
        watermarked_image.save(buffered, format="PNG")

        return watermarked_image

    except Exception as e:
        print(f"Error creating watermarked base64: {str(e)}")
        return None


# ---------------------------------------------------------------------------- #
#                                  PREPARE IMAGE DOC                           #
# ---------------------------------------------------------------------------- #


def prepare_doc(
    req, seed, website, qr_weight, user_id, prompt, style_prompt, style_title, style_id=None
):
    brightness = req["controlnet_units"][0]
    if isinstance(brightness, dict):
        brightness = SimpleNamespace(**brightness)
    # sampler_name = req["sampler_name"]
    # control_mode_0 = brightness.control_mode.value
    model_0 = brightness.model_name
    # module_0 = brightness.module.value
    # resize_mode_0 = brightness.resize_mode.value

    # control_mode_1 = req["controlnet_units"][1].control_mode.value
    # model_1 = req["controlnet_units"][1].model_name
    # module_1 = req["controlnet_units"][1].module.value
    # resize_mode_1 = req["controlnet_units"][1].resize_mode.value


    doc = ImageDoc(
        user_id=user_id,
        created_at=datetime.utcnow(),
        prompt=prompt,
        negative_prompt=req["negative_prompt"],
        style_title=style_title,
        style_prompt=style_prompt,
        style_id=style_id,
        content=website,
        sd_model=req["model_name"],
        seed=seed,
        qr_weight=qr_weight,
        width=req["width"],
        height=req["height"],
        query_type="txt2img",
        steps=req["steps"],
        # cfg_scale=req["cfg_scale"],
        # sampler_name=sampler_name,
        controlnet0=ControlNet(
            # control_mode=control_mode_0,
            model=model_0,
            # module=module_0,
            weight=brightness.strength,
            guidance_start=brightness.guidance_start,
            guidance_end=brightness.guidance_end,
            # resize_mode=resize_mode_0,
        ),
        # controlnet1=ControlNet(
        #     # control_mode=control_mode_1,
        #     model=model_1,
        #     # module=module_1,
        #     weight=brightness.strength,
        #     guidance_start=brightness.guidance_start,
        #     guidance_end=brightness.guidance_end,
        #     # resize_mode=resize_mode_1,
        # ),
    )
    return doc


# ---------------------------------------------------------------------------- #
#                               CALCULATE CREDITS                              #
# ---------------------------------------------------------------------------- #


def calculate_credits(service):

    price = {
        "generate": {
            "1": 1,
        },
        "download": {False: 0, True: 10},
        "upscale_resize": {0: 0, 512: 10, 1024: 15, 2048: 20, 4096: 25},
    }

    total_credits = 0

    # Calculate credits based on image quality
    generate = service.get("generate", "none")
    total_credits += price["generate"].get(generate, 0)

    # Calculate credits based on download
    download = service.get("download", "none")
    total_credits += price["download"].get(download, False)

    # Calculate credits based on upscale_resize
    upscale_resize = service.get("upscale_resize", "0")
    total_credits += price["upscale_resize"].get(upscale_resize, 0)

    return total_credits


# ---------------------------------------------------------------------------- #
#                              SUFFICIENT CREDITS                              #
# ---------------------------------------------------------------------------- #


def sufficient_credit(user, service):
    user_credits = user.get("credits", 0)
    total_credits = calculate_credits(service)

    return user_credits >= total_credits


# ---------------------------------------------------------------------------- #
#                          CREATE IMAGES FILTER QUERY                          #
# ---------------------------------------------------------------------------- #


def createImagesFilterQuery(
    likes: Optional[str] = None,
    time_period: Optional[str] = None,
    image_style: Optional[str] = None,
    user_id: Optional[str] = None,
    exclude_user_id: Optional[str] = None,
    featured: Optional[bool] = None,
):
    query = {}

    # Include / Exclude user_id
    if user_id:
        query["user_id"] = user_id
    if exclude_user_id:
        query["user_id"] = {"$ne": exclude_user_id}

    # Time period
    if time_period == "Today":
        end_of_day = datetime.now()
        start_of_day = end_of_day - timedelta(days=1)
        query["created_at"] = {"$gte": start_of_day, "$lte": end_of_day}
    elif time_period == "This Week":
        end_of_week = datetime.now()
        start_of_week = end_of_week - timedelta(weeks=1)
        query["created_at"] = {"$gte": start_of_week, "$lte": end_of_week}
    elif time_period == "This Month":
        end_of_month = datetime.now()
        start_of_month = end_of_month - timedelta(days=30)
        query["created_at"] = {"$gte": start_of_month, "$lte": end_of_month}
    elif time_period == "This Year":
        end_of_year = datetime.now()
        start_of_year = end_of_year - timedelta(days=365)
        query["created_at"] = {"$gte": start_of_year, "$lte": end_of_year}

    #  SD Model
    if image_style:
        query["style_title"] = image_style

    # Likes
    if likes == "Liked by me":
        if user_id:
            query["likes.userId"] = user_id

    # Featured
    if featured is not None:
        query["featured"] = featured

    return query
