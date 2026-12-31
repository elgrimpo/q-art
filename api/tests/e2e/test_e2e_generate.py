"""Opt-in billed Runware render with a disposable database and in-memory object storage."""
import os
from unittest.mock import AsyncMock, Mock
import time
import asyncio
import httpx
import pytest
from api.controllers import images_controller, runware_jobs
from api.main import app
from api.tests.e2e.conftest import mint_guest_jwt

BASE = "http://test"

GENERATE_PARAMS_BASE = {
    "prompt": "a simple red geometric shape",
    "website": "https://qr-ai.co",
    "negative_prompt": "ugly blurry text",
    "seed": "42",
    "qr_weight": "1",
}


def _client():
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url=BASE,
    )


async def _await_generation(client, job_id, headers, timeout_seconds=180.0):
    """Poll /api/generate/progress/:id until the job reaches a terminal state."""
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        resp = await client.get(f"/api/generate/progress/{job_id}", headers=headers, timeout=30.0)
        assert resp.status_code == 200, f"Progress endpoint returned {resp.status_code}: {resp.text[:500]}"
        progress = resp.json()
        if progress["status"] == "succeeded":
            return progress["result"]
        if progress["status"] == "failed":
            raise AssertionError(f"Generation job failed: {progress.get('error')}")
        await asyncio.sleep(1.5)
    raise AssertionError(f"Generation job {job_id} did not complete within {timeout_seconds}s")


@pytest.mark.e2e
@pytest.mark.runware
async def test_generate_produces_scannable_image(mongo_db, monkeypatch, request):
    if not request.config.getoption("--run-paid-generation") or os.getenv("CI"):
        pytest.fail("Paid generation was not authorized")
    monkeypatch.setenv("RUNWARE_KEY", os.environ["QART_TEST_RUNWARE_KEY"])
    storage = AsyncMock()
    storage.__aenter__.return_value = storage
    monkeypatch.setattr(images_controller, "s3_session", Mock(client=Mock(return_value=storage)))
    await mongo_db.styles.insert_one({
        "style_key": "Papercut", "title": "Papercut", "prompt": "layered paper",
        "is_active": True, "version": 1, "sd_model": "colorful_v31_62333.safetensors",
        "loras": [{"model_name": "Paper_quilling_88102", "strength": 0.6}],
    })
    guest_id = f"guest_e2e_{int(time.time() * 1000)}"
    headers = {"Authorization": f"Bearer {mint_guest_jwt(guest_id)}"}
    image_id = None

    style = await mongo_db["styles"].find_one({"style_key": "Papercut", "is_active": True})
    assert style is not None, "The Runware smoke test requires the active Papercut style"
    style_id = str(style["_id"])
    job_id = None

    try:
        async with _client() as client:
            start_resp = await client.post(
                "/api/generate/start",
                json={**GENERATE_PARAMS_BASE, "style_id": style_id},
                headers=headers,
                timeout=30.0,
            )
            assert start_resp.status_code == 200, (
                f"Generate start endpoint returned {start_resp.status_code}: {start_resp.text[:500]}"
            )
            job_id = start_resp.json()["job_id"]

            assert await runware_jobs.run_one(job_id)
            data = await _await_generation(client, job_id, headers)

        assert "image_url" not in data, "Locked response exposes its original"
        assert "watermarked_image_url" in data, "Response missing watermarked_image_url"
        assert data["watermarked_image_url"] == f"/api/images/preview/{data['_id']}"

        image_id = data.get("_id")
        assert image_id, "Response missing _id"

        from bson import ObjectId
        db_doc = await mongo_db["images"].find_one({"_id": ObjectId(image_id)})
        assert db_doc is not None, f"Image {image_id} not found in QART.images"
        assert db_doc["user_id"] == guest_id
        assert db_doc["image_url"].startswith("https://")
        assert db_doc["style_id"] == style_id
        assert {call.args[1] for call in storage.upload_fileobj.await_args_list} == {
            "test-originals", "test-previews",
        }

    finally:
        if image_id:
            async with _client() as client:
                del_resp = await client.delete(
                    f"/api/images/delete/{image_id}",
                    headers=headers,
                    timeout=30.0,
                )
            assert del_resp.status_code in (200, 404), \
                f"Cleanup delete returned {del_resp.status_code}"
        if job_id:
            await mongo_db["generation_jobs"].delete_one({"_id": job_id})
