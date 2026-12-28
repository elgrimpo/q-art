import asyncio
import base64
from io import BytesIO
import json
from types import SimpleNamespace
import uuid
from unittest.mock import AsyncMock

import httpx
from fastapi import HTTPException
from PIL import Image
import pytest

from api.controllers.runware_render import (
    CONTROL_NAMES,
    plan_runware,
    RunwareError,
    RunwareRender,
    apply_runware_recipe,
    build_task,
)
from api.utils.utils import prepare_runware_request


@pytest.fixture
def recipe():
    return {
        "style_version": 1,
        "source_model": "test-model",
        "model": "civitai:15003@198401",
        "controls": dict(zip(CONTROL_NAMES, ("runware:6@2", "civitai:476417@529883"))),
        "loras": [{"source": "test-lora", "model": "civitai:113304@122386", "weight": 0.6}],
        "steps": 16,
        "scheduler": "DPM++ 2M SDE Karras",
        "release_approval": "mock approval for contract testing",
    }


@pytest.fixture
def image_request(recipe):
    buffer = BytesIO()
    Image.new("1", (29, 29)).save(buffer, format="PNG")
    guide = base64.b64encode(buffer.getvalue()).decode("ascii")
    request = prepare_runware_request(
        "a layered paper mountain", "", "test-model", 42715, guide, 1, "paper",
    )
    apply_runware_recipe(request, recipe)
    return request


def test_requires_pinned_recipe_with_exact_style_inputs(monkeypatch, tmp_path, recipe):
    style = SimpleNamespace(
        style_key="Papercut", version=1, is_active=True, sd_model="test-model",
        loras=[SimpleNamespace(model_name="test-lora", strength="0.6")],
    )
    monkeypatch.setenv("QART_PROVIDER", "runware")
    monkeypatch.delenv("RUNWARE_API_KEY", raising=False)
    with pytest.raises(HTTPException) as missing_key:
        plan_runware(style)
    assert missing_key.value.status_code == 503
    monkeypatch.setenv("RUNWARE_API_KEY", "test-key")
    path = tmp_path / "recipes.json"
    path.write_text(json.dumps({"styles": {"Papercut": recipe}}))
    monkeypatch.setenv("QART_RUNWARE_RECIPES", str(path))
    plan = plan_runware(style)
    assert plan["runware_recipe"] == recipe
    assert len(plan["release"]) == 64
    path.write_text(json.dumps({"audience": "internal", "styles": {"Papercut": recipe}}))
    with pytest.raises(HTTPException) as unauthorized:
        plan_runware(style)
    assert unauthorized.value.status_code == 403
    assert plan_runware(style, is_admin=True)["runware_recipe"] == recipe
    style.loras[0].strength = 0.2
    with pytest.raises(HTTPException) as mismatch:
        plan_runware(style, is_admin=True)
    assert mismatch.value.status_code == 422


def test_request_preserves_verified_papercut_guide_settings(image_request):
    task = build_task(image_request, str(uuid.uuid4()))
    assert task["inputs"]["seedImage"].startswith("data:image/jpeg;base64,")
    assert task["model"] == "civitai:15003@198401"
    assert task["lora"] == [{"model": "civitai:113304@122386", "weight": 0.6}]
    assert task["steps"] == 16
    assert task["scheduler"] == "DPM++ 2M SDE Karras"
    assert task["strength"] == 0.94
    assert task["seed"] == 42715
    assert task["outputType"] == "base64Data"
    assert task["includeCost"] is True
    controls = task["controlNet"]
    assert all(item["guideImage"].startswith("data:image/png;base64,") for item in controls)
    assert [
        (item["model"], item["weight"], item["startStepPercentage"], item["endStepPercentage"])
        for item in controls
    ] == [("runware:6@2", 0.43, 15, 60), ("civitai:476417@529883", 1.0, 38, 94)]


def test_request_omits_optional_loras_when_style_has_none(image_request):
    image_request["loras"] = []
    assert "lora" not in build_task(image_request, str(uuid.uuid4()))


@pytest.mark.asyncio
@pytest.mark.parametrize("submission", ["immediate", "accepted", "timeout", "rate_limited"])
async def test_single_submission_and_poll_same_uuid(image_request, submission):
    buffer = BytesIO()
    Image.new("RGB", (768, 768)).save(buffer, format="PNG")
    png = buffer.getvalue()
    calls = []

    def respond(request):
        task, = json.loads(request.content)
        calls.append(task)
        if len(calls) == 1:
            if submission == "accepted":
                return httpx.Response(200, json={"data": [
                    {"taskUUID": task["taskUUID"], "status": "processing"},
                ]})
            if submission == "timeout":
                raise httpx.ReadTimeout("response lost")
            if submission == "rate_limited":
                return httpx.Response(429)
        return httpx.Response(200, json={"data": [{
            "taskUUID": task["taskUUID"], "seed": 42715, "cost": 0.0015,
            "imageBase64Data": base64.b64encode(png).decode("ascii"),
        }]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        renderer = RunwareRender(client)
        job = {}
        await renderer.submit(image_request, job)
        result = await renderer.retrieve()
        await renderer.close()
    assert result == {"png": png, "seed": 42715, "cost": 0.0015}
    assert [task["taskType"] for task in calls].count("imageInference") == 1
    assert {task["taskUUID"] for task in calls} == {job["provider_id"]}
    assert uuid.UUID(job["provider_id"]).version == 4
    if submission != "immediate":
        assert calls[1]["taskType"] == "getResponse"


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["wrong_uuid", "wrong_seed", "bad_png", "unavailable"])
async def test_rejects_invalid_results_without_leaking_provider_payload(image_request, failure):
    def respond(request):
        task, = json.loads(request.content)
        row = {
            "taskUUID": str(uuid.uuid4()) if failure == "wrong_uuid" else task["taskUUID"],
            "imageBase64Data": "invalid png!",
            "seed": 2 if failure == "wrong_seed" else 42715,
            "cost": 0.0015,
        }
        if failure == "unavailable":
            row.update(code="modelUnavailable", message="secret prompt or guide")
            return httpx.Response(400, json={"errors": [row]})
        return httpx.Response(200, json={"data": [row]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        renderer = RunwareRender(client)
        with pytest.raises(RunwareError) as error:
            await renderer.submit(image_request, {})
            await renderer.retrieve()
    assert "secret prompt or guide" not in str(error.value)


@pytest.fixture
async def local_runware_db(monkeypatch, tmp_path):
    import shutil
    import socket
    import subprocess

    from motor.motor_asyncio import AsyncIOMotorClient
    from pymongo.errors import ServerSelectionTimeoutError

    from api.controllers import runware_jobs

    executable = shutil.which("mongod")
    if not executable:
        pytest.skip("mongod is required for the local Runware recovery tests")
    folder = tmp_path / "mongo"
    folder.mkdir()
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    process = subprocess.Popen(
        [executable, "--dbpath", str(folder), "--port", str(port), "--bind_ip", "127.0.0.1",
         "--nounixsocket", "--logpath", str(folder / "mongod.log")],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    client = AsyncIOMotorClient(
        f"mongodb://127.0.0.1:{port}/?directConnection=true",
        serverSelectionTimeoutMS=700,
    )
    try:
        async with asyncio.timeout(8):
            while True:
                if process.poll() is not None:
                    pytest.fail("Temporary MongoDB exited before taking connections")
                try:
                    await client.admin.command("ping")
                    break
                except ServerSelectionTimeoutError:
                    await asyncio.sleep(0.1)
        database = client.get_database("runware_recovery_tests")
        monkeypatch.setattr(runware_jobs, "jobs", database.generation_jobs)
        monkeypatch.setattr(runware_jobs, "images", database.images)
        monkeypatch.setattr(runware_jobs, "preview_rollouts", database.preview_rollouts)
        yield database
    finally:
        client.close()
        if process.poll() is None:
            process.terminate()
        await asyncio.to_thread(process.wait, 8)


@pytest.fixture
def smoke_style():
    from api.schemas.schemas import Style

    return Style(
        _id="507f1f77bcf86cd799439011", style_key="Papercut", title="Papercut", prompt="layered paper",
        sd_model="test-model", loras=[{"model_name": "test-lora", "strength": 0.6}],
    )


@pytest.fixture
def png_data():
    png = BytesIO()
    Image.new("RGB", (768, 768), "gray").save(png, format="PNG")
    return base64.b64encode(png.getvalue()).decode("ascii")


@pytest.mark.asyncio
async def test_runware_route_replays_with_immutable_job_and_owner_only_result(
    monkeypatch, tmp_path, recipe, smoke_style, png_data, local_runware_db, caplog,
):
    from api import main
    from api.controllers import runware_jobs, users_controller
    from api.schemas.schemas import UserAuth
    from api.utils.auth import get_current_user

    caplog.set_level("INFO", logger=runware_jobs.__name__)
    path = tmp_path / "recipes.json"
    path.write_text(json.dumps({"styles": {"Papercut": recipe}}))
    monkeypatch.setenv("QART_PROVIDER", "runware")
    monkeypatch.setenv("RUNWARE_API_KEY", "test-key")
    monkeypatch.setenv("QART_RUNWARE_RECIPES", str(path))
    await local_runware_db.preview_rollouts.insert_one({
        "_id": "runware", "mode": "cohort", "basis_points": 10_000, "revision": "local-smoke", "early_preview": True,
    })
    posts = []
    submitted = asyncio.Event()
    complete = asyncio.Event()

    async def respond(request):
        task, = json.loads(request.content)
        posts.append(task)
        submitted.set()
        await complete.wait()
        return httpx.Response(200, json={"data": [{
            "taskUUID": task["taskUUID"], "seed": task["seed"], "cost": 0.0015,
            "imageBase64Data": png_data,
        }]})

    saving = asyncio.Event()
    release_saves = asyncio.Event()

    async def store_image(image, name, bucket):
        saving.set()
        await release_saves.wait()
        variant = "preview" if bucket == runware_jobs.s3_bucket_watermarked_name else "private"
        return f"https://example.com/{variant}.png"

    upload = AsyncMock(side_effect=store_image)
    monkeypatch.setattr(main, "get_style", AsyncMock(return_value=smoke_style))
    monkeypatch.setattr(runware_jobs, "upload_image_to_s3", upload)
    monkeypatch.setattr(users_controller, "users", local_runware_db.users)
    monkeypatch.setattr(users_controller, "images", local_runware_db.images)
    owner = {"user_id": "guest_creator"}
    monkeypatch.setitem(main.app.dependency_overrides, get_current_user, lambda: owner)
    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(respond)) as upstream,
        httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://app") as app,
        main.app.router.lifespan_context(main.app),
    ):
        monkeypatch.setattr(runware_jobs, "RunwareRender", lambda: RunwareRender(upstream))
        params = {"website": "example.com", "prompt": "a forest", "style_id": str(smoke_style.id),
                  "negative_prompt": "fog"}
        headers = {"Idempotency-Key": "same-click"}
        first, second = await asyncio.gather(*[
            app.post("/api/generate/start", params=params, headers=headers) for _ in range(2)
        ])
        assert first.status_code == second.status_code == 200
        assert first.json() == second.json()
        job_id = first.json()["job_id"]
        progress_url = "/api/generate/progress/" + job_id
        await asyncio.wait_for(submitted.wait(), 5)
        await local_runware_db.preview_rollouts.update_one(
            {"_id": "runware"}, {"$set": {"mode": "paused", "revision": "rollback"}},
        )
        denied = await app.post(
            "/api/generate/start", params=params, headers={"Idempotency-Key": "new-while-paused"},
        )
        assert denied.status_code == 503
        paused_replay = await app.post("/api/generate/start", params=params, headers=headers)
        assert paused_replay.json() == first.json()
        complete.set()
        await asyncio.wait_for(saving.wait(), 5)
        preview_url = "/api/generate/preview/" + job_id
        saving_state = (await app.get(progress_url)).json()
        assert saving_state["preview_available"] is True
        assert saving_state["preview_score"] is not None
        assert "result" not in saving_state
        assert await local_runware_db.images.count_documents({}) == 0
        preview = await app.get(preview_url)
        assert preview.status_code == 200
        assert preview.headers["cache-control"] == "private, no-store"
        assert preview.headers["content-type"] == "image/png"
        assert preview.content != base64.b64decode(png_data)
        owner["user_id"] = "guest_other"
        assert (await app.get(preview_url)).status_code == 404
        owner["user_id"] = "guest_creator"
        release_saves.set()
        async with asyncio.timeout(5):
            while True:
                progress = (await app.get(progress_url)).json()
                if progress["status"] in {"succeeded", "failed"}:
                    break
                await asyncio.sleep(0.05)
        assert progress["status"] == "succeeded"
        assert (await app.get(preview_url)).status_code == 404
        assert progress["result"]["watermarked_image_url"] == "https://example.com/preview.png"
        assert "image_url" not in progress["result"]
        monkeypatch.setenv("QART_PROVIDER", "novita")
        replay = await app.post("/api/generate/start", params=params, headers=headers)
        assert replay.json() == first.json()
        owner["user_id"] = "guest_other"
        assert (await app.get(progress_url)).status_code == 403
        transfer = await users_controller.authenticate_user(UserAuth(
            email="creator@example.com", name="Creator", guest_id="guest_creator",
            auth_providers=[{"provider": "email", "providerId": "creator@example.com"}],
        ))
        assert transfer.status_code == 200
        user = await local_runware_db.users.find_one({"email": "creator@example.com"})
        owner["user_id"] = str(user["_id"])
        account_replay = await app.post("/api/generate/start", params=params, headers=headers)
        assert account_replay.json() == first.json()
        assert (await app.get(progress_url)).json()["result"]["user_id"] == owner["user_id"]
        image = await local_runware_db.images.find_one({})
        assert image["user_id"] == owner["user_id"]
        owner["user_id"] = "guest_creator"
        assert (await app.get(progress_url)).status_code == 403

    assert len(posts) == 1
    job = await local_runware_db.generation_jobs.find_one({"_id": job_id})
    assert job["provider_id"] == posts[0]["taskUUID"]
    assert job["rollout_revision"] == "local-smoke"
    assert job["expires_at"]
    assert job["provider_cost"] == 0.0015
    assert job["preview_score"] == progress["result"]["scannability_score"]
    assert all(job["timings"][key] >= 0 for key in (
        "queue_ms", "submission_ms", "dispatch_to_validated_png_ms", "decode_ms",
        "scoring_ms", "watermark_ms", "upload_ms", "image_save_ms",
    ))
    metrics = [record.getMessage() for record in caplog.records
               if record.getMessage().startswith("runware_preview_terminal ")]
    assert len(metrics) == 1
    terminal = json.loads(metrics[0].split(" ", 1)[1])
    assert terminal["provider_id"] == job["provider_id"]
    assert terminal["status"] == "succeeded"
    assert "forest" not in metrics[0] and "example.com" not in metrics[0]
    assert {"png", "task", "image_doc", "staged_preview"}.isdisjoint(job)
    assert posts[0]["model"] == recipe["model"]
    assert posts[0]["steps"] == 16
    assert len(posts[0]["controlNet"]) == 2
    assert posts[0]["negativePrompt"].endswith(", fog")
    assert [call.args[2] for call in upload.await_args_list] == [
        runware_jobs.s3_bucket_name, runware_jobs.s3_bucket_watermarked_name,
    ]
    assert upload.await_args_list[0].args[0].tobytes() != upload.await_args_list[1].args[0].tobytes()
    assert progress["result"]["scannability_score"] is not None


@pytest.mark.asyncio
@pytest.mark.parametrize("interrupt_at", ["dispatch", "storage", "publication"])
async def test_runware_reclaims_interrupted_jobs_without_another_render(
    monkeypatch, recipe, smoke_style, png_data, local_runware_db, interrupt_at,
):
    from datetime import timedelta
    from api.controllers import runware_jobs

    interruption = asyncio.Event()
    release = asyncio.Event()
    submitted = []
    polls = []
    uploads = []
    stopped = False

    async def respond(request):
        task, = json.loads(request.content)
        if task["taskType"] == "imageInference":
            submitted.append(task["taskUUID"])
            if interrupt_at == "dispatch":
                interruption.set()
                await release.wait()
        else:
            polls.append(task["taskUUID"])
        return httpx.Response(200, json={"data": [{
            "taskUUID": task["taskUUID"], "seed": 42715, "cost": 0.0015,
            "imageBase64Data": png_data,
        }]})

    async def upload(image, name, bucket):
        uploads.append((name, bucket))
        if not stopped and interrupt_at == "storage" and bucket == runware_jobs.s3_bucket_watermarked_name:
            interruption.set()
            await release.wait()
        return f"https://example.com/{bucket}/{name}"

    finish = runware_jobs.finish

    async def finish_or_interrupt(*args, **kwargs):
        if not stopped and interrupt_at == "publication":
            interruption.set()
            await release.wait()
        return await finish(*args, **kwargs)

    monkeypatch.setattr(runware_jobs, "upload_image_to_s3", upload)
    monkeypatch.setattr(runware_jobs, "finish", finish_or_interrupt)
    job_id = "restart-" + interrupt_at
    await runware_jobs.enqueue(
        job_id, "guest_creator", "click", {
            "provider": "runware", "release": "recipe-digest", "style_version": 1,
            "runware_recipe": recipe,
        }, smoke_style, seed=42715, website="example.com", prompt="forest",
        negative_prompt="", qr_weight=0,
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        monkeypatch.setattr(runware_jobs, "RunwareRender", lambda: RunwareRender(client))
        original_worker = asyncio.create_task(runware_jobs.run_one(job_id))
        await asyncio.wait_for(interruption.wait(), 5)
        original_worker.cancel()
        with pytest.raises(asyncio.CancelledError):
            await original_worker
        stopped = True
        await local_runware_db.generation_jobs.update_one(
            {"_id": job_id},
            {"$set": {"lease_until": runware_jobs.now() - timedelta(seconds=1)}},
        )
        claims = await asyncio.gather(runware_jobs.run_one(job_id), runware_jobs.run_one(job_id))
        assert sorted(claims) == [False, True]

    row = await local_runware_db.generation_jobs.find_one({"_id": job_id})
    assert row["status"] == "succeeded"
    assert submitted == [row["provider_id"]]
    assert polls == ([row["provider_id"]] if interrupt_at == "dispatch" else [])
    assert await local_runware_db.images.count_documents({}) == 1
    assert {name for name, _ in uploads} == {str(row["image_id"]) + ".png"}


@pytest.mark.asyncio
async def test_rollout_requires_explicit_enablement_and_only_uses_configured_fallback(
    monkeypatch, local_runware_db,
):
    from api.controllers import runware_jobs

    monkeypatch.setenv("QART_PROVIDER", "runware")
    staff = {"user_id": "staff", "is_admin": True}
    visitor = {"user_id": "guest_visitor", "is_admin": False}
    with pytest.raises(HTTPException) as unconfigured:
        await runware_jobs.select_preview_provider(staff)
    assert unconfigured.value.status_code == 503
    collection = local_runware_db.preview_rollouts
    await collection.insert_one({"_id": "runware", "mode": "internal", "revision": "test"})
    assert await runware_jobs.select_preview_provider(staff) == ("runware", "test", False)
    with pytest.raises(HTTPException):
        await runware_jobs.select_preview_provider(visitor)
    await collection.update_one(
        {"_id": "runware"}, {"$set": {"mode": "cohort", "basis_points": 0, "fallback": "novita"}},
    )
    assert await runware_jobs.select_preview_provider(visitor) == ("novita", "test", False)
    await collection.update_one({"_id": "runware"}, {"$set": {"basis_points": 10_000}})
    assert await runware_jobs.select_preview_provider(visitor) == ("runware", "test", False)
    await collection.update_one({"_id": "runware"}, {"$set": {"basis_points": -1}})
    with pytest.raises(HTTPException):
        await runware_jobs.select_preview_provider(visitor)


@pytest.mark.asyncio
async def test_retry_save_resumes_only_missing_upload(
    monkeypatch, recipe, smoke_style, png_data, local_runware_db,
):
    from datetime import timedelta
    from api import main
    from api.controllers import runware_jobs
    from api.utils.auth import get_current_user

    monkeypatch.setenv("QART_PROVIDER", "runware")
    monkeypatch.setattr(runware_jobs, "MAX_ATTEMPTS", 1)
    submitted = []
    uploads = []
    storage_available = False

    def respond(request):
        task, = json.loads(request.content)
        submitted.append(task["taskType"])
        return httpx.Response(200, json={"data": [{
            "taskUUID": task["taskUUID"], "seed": 42715, "cost": 0.0015,
            "imageBase64Data": png_data,
        }]})

    async def upload(image, name, bucket):
        uploads.append(bucket)
        if bucket == runware_jobs.s3_bucket_watermarked_name and not storage_available:
            raise RuntimeError("Storage unavailable")
        return f"https://example.com/{bucket}/{name}"

    monkeypatch.setattr(runware_jobs, "upload_image_to_s3", upload)
    owner = {"user_id": "guest_creator"}
    monkeypatch.setitem(main.app.dependency_overrides, get_current_user, lambda: owner)
    job_id = "retry-save-test"
    await runware_jobs.enqueue(
        job_id, owner["user_id"], "click", {
            "provider": "runware", "release": "recipe-digest", "style_version": 1,
            "runware_recipe": recipe, "early_preview": True,
        }, smoke_style, seed=42715, website="example.com", prompt="forest",
        negative_prompt="", qr_weight=0,
    )
    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(respond)) as upstream,
        httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://app") as client,
    ):
        monkeypatch.setattr(runware_jobs, "RunwareRender", lambda: RunwareRender(upstream))
        assert await runware_jobs.run_one(job_id)
        await local_runware_db.generation_jobs.update_one(
            {"_id": job_id}, {"$set": {"lease_until": runware_jobs.now() - timedelta(seconds=1)}},
        )
        assert await runware_jobs.run_one(job_id)
        state = (await client.get("/api/generate/progress/" + job_id)).json()
        assert state["status"] == "failed"
        assert state["recovery_action"] == "retry_save"
        assert (await client.get("/api/generate/preview/" + job_id)).status_code == 200
        owner["user_id"] = "guest_other"
        route = "/api/generate/retry-save/" + job_id
        assert (await client.post(route)).status_code == 404
        owner["user_id"] = "guest_creator"
        storage_available = True
        first, second = await asyncio.gather(client.post(route), client.post(route))
        assert first.json() == second.json() == {"job_id": job_id, "status": "queued"}
        assert await runware_jobs.run_one(job_id)
        assert (await client.get("/api/generate/progress/" + job_id)).json()["status"] == "succeeded"
        assert (await client.get("/api/generate/preview/" + job_id)).status_code == 404

    assert submitted == ["imageInference"]
    assert uploads.count(runware_jobs.s3_bucket_name) == 1
    assert uploads.count(runware_jobs.s3_bucket_watermarked_name) == 2
    assert await local_runware_db.images.count_documents({}) == 1


@pytest.mark.asyncio
async def test_production_trial_is_admin_only_and_has_live_pause(monkeypatch, local_runware_db):
    from api.controllers import runware_jobs
    monkeypatch.setenv("QART_PROVIDER", "runware-internal")
    assert await runware_jobs.select_preview_provider({"user_id": "guest"}) == ("novita", None, False)
    admin = {"user_id": "staff", "is_admin": True}
    assert await runware_jobs.select_preview_provider(admin) == ("runware", "internal-trial-v1", True)
    await local_runware_db.preview_rollouts.insert_one({"_id": "runware", "mode": "paused"})
    assert await runware_jobs.select_preview_provider(admin) == ("novita", None, False)
