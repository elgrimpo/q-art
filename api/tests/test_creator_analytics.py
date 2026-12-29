from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from bson import ObjectId

from api.controllers import creator_analytics, runware_jobs
from api.controllers.admin_controller import download_unlocked_image


def test_terminal_payload_uses_only_funnel_properties():
    device_id, job_id, request_id = map(str, (uuid4(), uuid4(), uuid4()))
    metadata = {
        "device_id": device_id, "entry_point": "generate",
        "entry_page": "https://private.example/?prompt=secret",
        "traffic_type": "production", "prompt": "secret",
    }
    identity = creator_analytics.identity(metadata, {"is_admin": True, "user_id": "staff1"}, request_id)
    created = datetime.now(timezone.utc)
    row = {
        "_id": job_id, "funnel_identity": identity, "image_id": ObjectId(),
        "created_at": created, "provider": "runware", "style_key": "cinematic", "attempts": 2,
    }
    event = creator_analytics.terminal_event(row, "succeeded", created + timedelta(seconds=3), 81, None)
    assert event["device_id"] == device_id
    assert event["insert_id"] == f"qr-{job_id}-terminal"
    assert event["event_properties"] == {
        "job_id": job_id, "imageId": str(row["image_id"]), "request_id": request_id,
        "entry_page": "other", "entry_point": "generate", "traffic_type": "internal",
        "provider": "runware", "style_key": "cinematic", "outcome": "completed",
        "latency_ms": 3000, "score_band": "good", "attempts": 2,
    }


def test_use_case_attribution_is_derived_from_the_allowlisted_page():
    metadata = {
        "device_id": str(uuid4()),
        "entry_page": "/use-cases/weddings",
        "use_case": "user-supplied-value",
        "prompt": "private prompt",
        "website": "https://private.example",
    }
    properties = creator_analytics.identity(metadata, {"is_guest": True})["properties"]
    assert properties == {
        "entry_page": "/use-cases/weddings",
        "entry_point": "other",
        "traffic_type": "unknown",
        "use_case": "weddings",
    }

    metadata["entry_page"] = "/use-cases/weddings?prompt=private"
    properties = creator_analytics.identity(metadata, {"is_guest": True})["properties"]
    assert properties["entry_page"] == "other"
    assert "use_case" not in properties


async def test_finish_updates_job_and_enqueues_terminal_together(monkeypatch):
    job_id = str(uuid4())
    row = {
        "_id": job_id, "lease_id": "lease", "created_at": runware_jobs.now(), "image_id": ObjectId(),
        "provider": "runware", "style_key": "cinematic", "attempts": 1,
        "funnel_identity": creator_analytics.identity(
            {"device_id": str(uuid4()), "traffic_type": "test"}, {"is_guest": True},
        ),
    }
    update = AsyncMock(return_value=type("UpdateResult", (), {"matched_count": 1})())
    monkeypatch.setattr(runware_jobs.jobs, "update_one", update)
    monkeypatch.setattr(runware_jobs.jobs, "find_one", AsyncMock(return_value=None))
    await runware_jobs.finish(row, "failed", error="GenerationFailed", recovery_action="new_variation")
    query, write = update.await_args.args
    assert query["lease_id"] == "lease"
    assert query["status"] == "processing"
    assert write["$set"]["status"] == "failed"
    terminal = write["$push"]["funnel_events"]
    assert terminal["insert_id"] == f"qr-{job_id}-terminal"
    assert terminal["event_properties"]["outcome"] == "failed"
    assert terminal["event_properties"]["score_band"] == "unavailable"
    assert "user_id" not in terminal


async def test_delivery_retries_identical_insert_id_after_failed_ack():
    event = {"insert_id": "qr-job-terminal"}
    class Jobs:
        update_one = AsyncMock()

        def find(self, *args):
            return self

        def limit(self, count):
            return self

        async def __aiter__(self):
            yield {"_id": "job", "funnel_events": [event]}

    jobs = Jobs()
    client = AsyncMock()
    client.post.side_effect = [httpx.Response(503), httpx.Response(200)]
    await creator_analytics.deliver(jobs, client, "test-key")
    jobs.update_one.assert_not_awaited()
    await creator_analytics.deliver(jobs, client, "test-key")
    assert client.post.await_args_list[0] == client.post.await_args_list[1]
    jobs.update_one.assert_awaited_once_with({"_id": "job"}, {
        "$pull": {"funnel_events": {"insert_id": "qr-job-terminal"}},
    })


async def test_download_requires_an_unlocked_image_for_the_requester(monkeypatch):
    from api.controllers import admin_controller
    from fastapi import HTTPException

    image_id = ObjectId()
    lookup = AsyncMock(side_effect=[None, {"_id": image_id}])
    download = AsyncMock(return_value=b"PNG")
    monkeypatch.setattr(admin_controller.images, "find_one", lookup)
    monkeypatch.setattr(admin_controller, "_download_from_s3", download)

    with pytest.raises(HTTPException) as exc:
        await download_unlocked_image(str(image_id), "different-user")
    assert exc.value.status_code == 404
    download.assert_not_awaited()

    result = await download_unlocked_image(str(image_id), "owner")
    lookup.assert_awaited_with({"_id": image_id, "user_id": "owner", "unlocked": True}, projection={"_id": 1})
    assert result.media_type == "image/png"
    assert result.headers["Cache-Control"] == "private, no-store"
    download.assert_awaited_once_with(str(image_id))


def test_acquisition_properties_and_session_survive_server_delivery():
    metadata = {
        "device_id": str(uuid4()),
        "session_id": 1_800_000_000_000,
        "acquisition": {
            "first_touch_channel": "campaign",
            "first_touch_landing_path": "/",
            "first_touch_utm_source": "newsletter",
            "first_touch_click_id_present": True,
            "first_touch_gclid": "private-click-id",
            "session_channel": "unknown",
            "session_status": "complete",
            "session_landing_path": "/generate?prompt=private",
            "session_external_domain": "qr-ai.co",
            "session_utm_term": "private@example.com",
        },
    }
    identity = creator_analytics.identity(metadata, {"is_guest": True})
    row = {"_id": "job", "image_id": ObjectId(), "funnel_identity": identity,
           "provider": "runware", "style_key": "cinematic"}
    event = creator_analytics.event(row, "QR Generation Started", "start", datetime.now(timezone.utc))
    assert event["session_id"] == 1_800_000_000_000
    assert creator_analytics.acquisition_properties(event["event_properties"]) == {
        "first_touch_channel": "campaign", "first_touch_status": "complete",
        "first_touch_landing_path": "/", "first_touch_utm_source": "newsletter",
        "first_touch_click_id_present": True,
        "session_channel": "unknown", "session_status": "incomplete", "session_landing_path": "other",
    }
    assert "private" not in str(event)
