import base64
from io import BytesIO
import json
from unittest.mock import AsyncMock
import uuid

import httpx
from PIL import Image

from api.controllers.runware_hd import RunwareHD


def make_png(size):
    output = BytesIO()
    Image.new("RGB", size, "black").save(output, "PNG")
    return output.getvalue()


async def test_hd_submission_conflict_polls_the_original_uuid():
    calls = []
    task_id = str(uuid.uuid4())
    restored = make_png((3072, 3072))
    accepted = AsyncMock()

    def respond(request):
        task, = json.loads(request.content)
        calls.append(task)
        if task["taskType"] == "upscale":
            return httpx.Response(409, json={"errors": [{
                "taskUUID": task_id, "code": "conflictTaskUUID",
            }]})
        return httpx.Response(200, json={"data": [{
            "taskUUID": task_id, "taskType": "upscale", "cost": 0.0006,
            "imageBase64Data": base64.b64encode(restored).decode("ascii"),
        }]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        png, cost = await RunwareHD(client=client).upscale(task_id, make_png((512, 512)), accepted)
    assert [task["taskType"] for task in calls] == ["upscale", "getResponse"]
    assert all(task["taskUUID"] == task_id for task in calls)
    assert calls[0]["deliveryMethod"] == "async"
    assert calls[0]["model"] == "runware:504@1"
    assert calls[0]["upscaleFactor"] == 4
    source = base64.b64decode(calls[0]["inputs"]["image"].split(",", 1)[1])
    with Image.open(BytesIO(source)) as image:
        assert image.size == (768, 768)
    with Image.open(BytesIO(png)) as image:
        assert image.format == "PNG"
        assert image.size == (2048, 2048)
    assert cost == 0.0006
    accepted.assert_awaited_once()
