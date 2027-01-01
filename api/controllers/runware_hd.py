"""Paid Runware upscaling. A retry uses the same asynchronous task UUID."""
import base64
from io import BytesIO
import math
import os

from PIL import Image, ImageOps

from api.controllers.runware_render import RunwareError, RunwareRender

MODEL = "runware:504@1"
UPSCALE_FACTOR = 4
HD_SIZE = 2048
SOURCE_SIZE = 768
MAX_PNG_BYTES = 32 * 1024 * 1024


def hd_paused():
    return os.getenv("QART_HD_PAUSED") == "1"


def normalize_source(png):
    # Older originals can have a different canvas size. Retain the whole image
    # and its aspect ratio so the QR pattern keeps its geometry.
    with Image.open(BytesIO(png), formats=["PNG"]) as image:
        if image.size == (SOURCE_SIZE, SOURCE_SIZE):
            image.verify()
            return png
        output = BytesIO()
        ImageOps.pad(
            image.convert("RGB"), (SOURCE_SIZE, SOURCE_SIZE),
            method=Image.Resampling.LANCZOS, color="white",
        ).save(output, format="PNG")
        return output.getvalue()


def parse_result(row, _task):
    data = row.get("imageBase64Data")
    cost = row.get("cost")
    if (
        row.get("taskType") != "upscale"
        or not isinstance(data, str)
        or len(data) > (MAX_PNG_BYTES + 2) // 3 * 4
        or type(cost) not in (int, float)
        or not 0 <= cost < math.inf
    ):
        raise RunwareError("Runware returned invalid HD metadata")

    try:
        png = base64.b64decode(data, validate=True)
        with Image.open(BytesIO(png), formats=["PNG"]) as image:
            side = SOURCE_SIZE * UPSCALE_FACTOR
            if image.size != (side, side):
                raise ValueError("Unexpected HD dimensions")
            image.verify()
        with Image.open(BytesIO(png), formats=["PNG"]) as image:
            image.load()
            output = BytesIO()
            image.resize((HD_SIZE, HD_SIZE), Image.Resampling.LANCZOS).save(output, format="PNG")
    except (ValueError, OSError, SyntaxError, Image.DecompressionBombError):
        raise RunwareError("Runware returned an invalid HD PNG") from None
    return output.getvalue(), cost


class RunwareHD(RunwareRender):
    max_result_bytes = (MAX_PNG_BYTES + 2) // 3 * 4 + 8192
    parse_result = staticmethod(parse_result)

    async def upscale(self, task_id, source, on_accepted):
        self.resume({"taskUUID": task_id})
        if source is not None:
            normalized = normalize_source(source)
            task = {
                "taskType": "upscale",
                "taskUUID": task_id,
                "model": MODEL,
                "inputs": {"image": "data:image/png;base64," + base64.b64encode(normalized).decode("ascii")},
                "upscaleFactor": UPSCALE_FACTOR,
                "deliveryMethod": "async",
                "outputType": "base64Data",
                "outputFormat": "PNG",
                "includeCost": True,
            }
            row = await self._send(task, acknowledge=True)
            if row is not None:
                await on_accepted()
                if "imageBase64Data" in row:
                    self.result = row
        return await self.retrieve()
