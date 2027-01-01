import asyncio
from unittest.mock import AsyncMock, Mock

from bson import ObjectId
from botocore.exceptions import ClientError
from fastapi import HTTPException
import pytest

from api.controllers import admin_controller, unlock_controller


@pytest.mark.e2e
async def test_paid_hd_replays_after_storage_failure_and_preserves_downloads(mongo_db, monkeypatch):
    image_id, prior_id = ObjectId(), ObjectId()
    user_id = str(ObjectId())
    documents = mongo_db["images"]
    await documents.insert_many([
        {"_id": image_id, "user_id": user_id, "unlocked": False, "unlock_pending": True,
         "width": 768, "image_url": "original-url", "watermarked_image_url": "preview-url"},
        {"_id": prior_id, "user_id": user_id, "unlocked": True, "image_url": "prior-purchase"},
    ])
    originals = {f"{image_id}.png": b"original", f"{prior_id}.png": b"prior"}
    objects = dict(originals)
    metadata = {}
    started, proceed = asyncio.Event(), asyncio.Event()
    calls = []
    upload_attempts = 0
    update_image = documents.find_one_and_update

    class Body:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            pass

        async def read(self):
            return self.data

    async def get_object(*, Bucket, Key):
        body = Body()
        body.data = objects[Key]
        return {"Body": body}

    async def put_object(*, Bucket, Key, Body, ContentType, ChecksumSHA256, Metadata):
        nonlocal upload_attempts
        upload_attempts += 1
        if upload_attempts == 1:
            raise OSError("simulated S3 failure")
        objects[Key] = Body
        metadata[Key] = Metadata

    async def head_object(*, Bucket, Key):
        if Key not in objects:
            raise ClientError({"Error": {"Code": "404"}}, "HeadObject")
        return {"ContentLength": len(objects[Key]), "Metadata": metadata[Key]}

    async def fail_first_publication(query, update, **options):
        if update.get("$set", {}).get("unlocked") and upload_attempts == 2:
            raise OSError("simulated Mongo publication failure")
        return await update_image(query, update, **options)

    class FakeRunware:
        async def upscale(self, task_id, source, on_accepted):
            calls.append((task_id, source))
            if source is not None:
                await on_accepted()
                started.set()
                await proceed.wait()
            return b"verified HD PNG", 0.0006

        async def close(self):
            pass

    async def download(key):
        return objects[key]

    storage = AsyncMock()
    storage.__aenter__.return_value = storage
    storage.get_object.side_effect = get_object
    storage.put_object.side_effect = put_object
    storage.head_object.side_effect = head_object
    monkeypatch.setattr(unlock_controller, "s3_session", Mock(client=Mock(return_value=storage)))
    monkeypatch.setattr(unlock_controller, "images", documents)
    monkeypatch.setattr(admin_controller, "images", documents)
    monkeypatch.setattr(admin_controller, "_download_from_s3", download)
    monkeypatch.setattr(unlock_controller, "RunwareHD", FakeRunware)
    monkeypatch.setenv("RUNWARE_KEY", "test-runware-key")

    try:
        with monkeypatch.context() as paused:
            paused.setenv("QART_HD_PAUSED", "1")
            with pytest.raises(HTTPException, match="preparation is pending") as pending:
                await unlock_controller.unlock_image(str(image_id), None, user_id)
            assert pending.value.status_code == 503
            prior = await admin_controller.download_unlocked_image(str(prior_id), user_id)
            assert b"".join([part async for part in prior.body_iterator]) == b"prior"
            assert calls == []

        request = asyncio.create_task(unlock_controller.unlock_image(str(image_id), None, user_id))
        try:
            await asyncio.wait_for(started.wait(), timeout=5)
            with pytest.raises(HTTPException, match="preparation is pending") as pending:
                await unlock_controller.unlock_image(str(image_id), None, user_id)
            assert pending.value.status_code == 503
        finally:
            proceed.set()
            with pytest.raises(HTTPException) as upload_failure:
                await request
            assert upload_failure.value.status_code == 503
        assert (await documents.find_one({"_id": image_id}))["unlock_pending"] is True

        with monkeypatch.context() as outage:
            outage.setattr(documents, "find_one_and_update", fail_first_publication)
            with pytest.raises(HTTPException) as publication_failure:
                await unlock_controller.unlock_image(str(image_id), None, user_id)
            assert publication_failure.value.status_code == 503
        monkeypatch.delenv("RUNWARE_KEY")
        monkeypatch.delenv("RUNWARE_API_KEY", raising=False)
        result = await unlock_controller.unlock_image(str(image_id), None, user_id)
        assert result["width"] == result["height"] == 2048
        assert result["unlocked"] is True
        task_id = calls[0][0]
        assert calls == [(task_id, b"original"), (task_id, None)]
        assert "image_url" not in result
        stored = await documents.find_one({"_id": image_id})
        assert stored["image_url"].endswith(f"/hd/v1/{image_id}/{task_id}.png")
        assert "hd_task_id" not in result
        assert objects[f"{image_id}.png"] == originals[f"{image_id}.png"]

        async def read_download(id):
            response = await admin_controller.download_unlocked_image(str(id), user_id)
            return b"".join([part async for part in response.body_iterator])

        assert await read_download(image_id) == b"verified HD PNG"
        assert await read_download(prior_id) == b"prior"
        with pytest.raises(HTTPException) as unauthorized:
            await admin_controller.download_unlocked_image(str(image_id), "other-owner")
        assert unauthorized.value.status_code == 404
        assert await unlock_controller.unlock_image(str(image_id), None, user_id) == result
        assert len(calls) == 2
    finally:
        await documents.delete_many({"_id": {"$in": [image_id, prior_id]}})
