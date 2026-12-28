"""Runware preview recipes and a single-submission Models API adapter."""
import asyncio
import base64
import hashlib
from io import BytesIO
import json
import math
import os
from pathlib import Path
import re
import uuid

import httpx
from fastapi import HTTPException
from PIL import Image

API_URL = "https://api.runware.ai/v1"
MAX_PNG_BYTES = 4 * 1024 * 1024
MAX_RESULT_BYTES = (MAX_PNG_BYTES + 2) // 3 * 4 + 8192
MAX_RECIPE_BYTES = 128 * 1024
AIR = re.compile(r"(?:runware|civitai):[0-9]+@[0-9]+")
CONTROL_NAMES = (
    "control_v1p_sd15_brightness",
    "control_v1p_sd15_qrcode_monster_v2",
)


class RunwareError(RuntimeError):
    """A provider error safe to log without its raw text or request."""


def _read_recipe(style, *, is_admin):
    configured_path = os.getenv("QART_RUNWARE_RECIPES")
    if configured_path:
        path = Path(configured_path)
    elif os.getenv("QART_PROVIDER") == "runware-internal":
        path = Path(__file__).resolve().parents[1] / "config" / "runware-internal.json"
    else:
        raise ValueError("Recipe file is not configured")
    with path.open("rb") as source:
        raw = source.read(MAX_RECIPE_BYTES + 1)
    if len(raw) > MAX_RECIPE_BYTES:
        raise ValueError("Recipe file too large")
    manifest = json.loads(raw)
    if manifest.get("audience") == "internal" and not is_admin:
        raise HTTPException(403, "This recipe is limited to internal testing")
    recipe = manifest["styles"].get(style.style_key)
    if not recipe or recipe["style_version"] != style.version or not style.is_active:
        return None, None
    if recipe["source_model"] != style.sd_model:
        return None, None
    expected = [(item.model_name, float(item.strength)) for item in style.loras]
    mapped = [(item["source"], item["weight"]) for item in recipe["loras"]]
    if expected != mapped:
        return None, None
    controls = recipe["controls"]
    if set(controls) != set(CONTROL_NAMES):
        raise ValueError("Invalid ControlNet mapping")
    airs = [recipe["model"], *controls.values(), *(item["model"] for item in recipe["loras"])]
    if not all(AIR.fullmatch(air) for air in airs):
        raise ValueError("Invalid Runware AIR")
    if type(recipe["steps"]) is not int or not 1 <= recipe["steps"] <= 100:
        raise ValueError("Invalid Runware steps")
    if recipe["scheduler"] != "DPM++ 2M SDE Karras":
        raise ValueError("Unsupported Runware scheduler")
    if not isinstance(recipe["release_approval"], str) or not recipe["release_approval"].strip():
        raise ValueError("Runware release approval missing")
    return recipe, hashlib.sha256(raw).hexdigest()


def plan_runware(style, *, is_admin=False):
    key = os.getenv("RUNWARE_API_KEY", "").strip()
    if not key:
        raise HTTPException(503, "Generation provider unavailable")
    try:
        recipe, release = _read_recipe(style, is_admin=is_admin)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        raise HTTPException(503, "Generation provider unavailable") from None
    if recipe is None:
        raise HTTPException(422, "This style is unavailable on Runware. Choose a different style.")
    return {"runware_recipe": recipe, "release": release}


def apply_runware_recipe(request, recipe):
    request["model_name"] = recipe["model"]
    request["steps"] = recipe["steps"]
    request["sampler_name"] = recipe["scheduler"]
    request["loras"] = [
        {"model_name": item["model"], "strength": item["weight"]}
        for item in recipe["loras"]
    ]
    # Translate the legacy slider around the pilot anchor (1.45 -> 1.0).
    # This is a candidate curve for QRCOD-40 validation.
    qr_guide = request["controlnet_units"][1]
    qr_guide["strength"] = round(min(1, max(0, qr_guide["strength"] - 0.45)), 2)
    for guide in request["controlnet_units"]:
        guide["model_name"] = recipe["controls"][guide["model_name"]]


def build_task(request, task_id):
    task = {
        "taskType": "imageInference",
        "taskUUID": task_id,
        "deliveryMethod": "async",
        "model": request["model_name"],
        "positivePrompt": request["prompt"],
        "negativePrompt": request["negative_prompt"],
        "width": request["width"],
        "height": request["height"],
        "steps": request["steps"],
        "CFGScale": request["guidance_scale"],
        "strength": request["strength"],
        "seed": request["seed"],
        "scheduler": request["sampler_name"],
        "inputs": {"seedImage": "data:image/jpeg;base64," + request["input_image"]},
        "controlNet": [
            {
                "model": guide["model_name"],
                "guideImage": "data:image/png;base64," + guide["image_base64"],
                "weight": guide["strength"],
                "startStepPercentage": round(guide["guidance_start"] * 100),
                "endStepPercentage": round(guide["guidance_end"] * 100),
            }
            for guide in request["controlnet_units"]
        ],
        "outputType": "base64Data",
        "outputFormat": "PNG",
        "includeCost": True,
        "numberResults": 1,
    }
    if request["loras"]:
        task["lora"] = [
            {"model": item["model_name"], "weight": item["strength"]}
            for item in request["loras"]
        ]
    return task


def _parse_png(row, task):
    data = row.get("imageBase64Data")
    cost = row.get("cost")
    if (
        type(row.get("seed")) is not int
        or row["seed"] != task["seed"]
        or type(cost) not in (int, float)
        or not 0 <= cost < math.inf
        or not isinstance(data, str)
        or len(data) > (MAX_PNG_BYTES + 2) // 3 * 4
    ):
        raise RunwareError("Runware returned invalid preview metadata")
    try:
        png = base64.b64decode(data, validate=True)
        if len(png) > MAX_PNG_BYTES:
            raise ValueError("PNG too large")
        with Image.open(BytesIO(png), formats=["PNG"]) as image:
            if image.size != (task["width"], task["height"]):
                raise ValueError("Unexpected PNG dimensions")
            image.verify()
        with Image.open(BytesIO(png), formats=["PNG"]) as image:
            image.load()
    except (ValueError, OSError, SyntaxError, Image.DecompressionBombError):
        raise RunwareError("Runware returned an invalid PNG") from None
    return {"png": png, "seed": row["seed"], "cost": cost}


class RunwareRender:
    def __init__(self, client=None):
        self.owns_client = client is None
        self.client = client or httpx.AsyncClient(
            headers={"Authorization": "Bearer " + os.environ["RUNWARE_API_KEY"].strip()},
            timeout=httpx.Timeout(15, connect=5),
            trust_env=False,
        )

    async def _send(self, task, *, poll=False):
        body = json.dumps([task]).encode()
        if len(body) > MAX_RESULT_BYTES:
            raise RunwareError("Runware request too large")
        try:
            async with self.client.stream(
                "POST", API_URL, content=body, headers={"Content-Type": "application/json"},
            ) as response:
                if response.status_code == 429 or response.status_code >= 500:
                    return None
                if response.status_code in (401, 402, 403):
                    raise RunwareError("Runware denied the request")
                result = bytearray()
                async for chunk in response.aiter_bytes(chunk_size=65536):
                    if len(result) + len(chunk) > MAX_RESULT_BYTES:
                        raise RunwareError("Runware response too large")
                    result.extend(chunk)
                status = response.status_code
        except httpx.TransportError:
            return None
        try:
            envelope = json.loads(result)
            rows = envelope.get("data", []) + envelope.get("errors", [])
            if len(rows) != 1 or rows[0]["taskUUID"] != task["taskUUID"]:
                raise ValueError("Unexpected task identity")
            row = rows[0]
        except (AttributeError, ValueError, KeyError, TypeError):
            raise RunwareError("Runware returned an invalid task response") from None
        if poll and row.get("code") in ("taskNotFound", "invalidTaskUUID"):
            return None
        if status >= 400 or row.get("status") == "error" or row.get("code"):
            raise RunwareError("Runware rejected or failed the task")
        if row.get("status") in ("processing", "queued") or (
            not poll and row.get("status") is None and "imageBase64Data" not in row
        ):
            return None
        return row

    async def submit(self, request, job):
        job["provider_id"] = str(uuid.uuid4())
        await self.submit_task(build_task(request, job["provider_id"]))

    def resume(self, task):
        self.task = task
        self.result = None

    async def submit_task(self, task):
        self.resume(task)
        self.result = await self._send(task)

    async def retrieve(self):
        if self.result is not None:
            return _parse_png(self.result, self.task)
        delay = 1
        poll = {"taskType": "getResponse", "taskUUID": self.task["taskUUID"]}
        while True:
            await asyncio.sleep(delay)
            row = await self._send(poll, poll=True)
            if row is not None:
                return _parse_png(row, self.task)
            delay = min(delay * 2, 8)

    async def cancel(self):
        # Retain the task UUID for reconciliation. A local cancellation does
        # not tell us whether Runware accepted or completed the inference.
        pass

    async def close(self):
        if self.owns_client:
            await self.client.aclose()
