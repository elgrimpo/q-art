"""Gallery and media policy against an isolated MongoDB with fake object storage."""
import os
from unittest.mock import AsyncMock

import httpx
import jwt
import pytest
from bson import ObjectId

from api.controllers import admin_controller, images_controller
from api.main import app
from api.utils import auth


def headers(identity):
    if not identity:
        return {}
    guest = identity.startswith("guest_")
    email = f"{identity}@example.test"
    token = jwt.encode({
        "sub": identity if guest else email, "scope": "user", "email": email, "is_guest": guest,
    }, os.environ["BACKEND_JWT_SECRET"], algorithm="HS256")
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def gallery(monkeypatch, local_runware_db):
    db = local_runware_db
    monkeypatch.setenv("ADMIN_EMAILS", "admin@example.test")
    monkeypatch.setattr(auth, "users", db.users)
    monkeypatch.setattr(images_controller, "db", db)
    monkeypatch.setattr(images_controller, "images", db.images)
    monkeypatch.setattr(admin_controller, "images", db.images)
    storage = AsyncMock(return_value=b"png")
    monkeypatch.setattr(admin_controller, "_download_from_s3", storage)
    await db.users.insert_many([{"_id": name, "email": name + "@example.test", "email_key": name + "@example.test"}
                                for name in ("member", "other", "admin")])
    record = {
        "user_id": "member", "prompt": "private prompt", "content": "private destination",
        "generation_job_id": "private job", "image_url": "private original",
        "watermarked_image_url": "private preview", "unlocked": True,
        "likes": [{"userId": "other"}], "new_internal_field": "private",
    }
    records = {
        "legacy": dict(record, featured=True, is_hero=True),
        "paid": dict(record, is_shared=True, featured=True, hd_task_id="private-task", hd_version=1),
        "link": dict(record, is_shared=True, unlocked=False),
        "guest": dict(record, user_id="guest_sample", unlocked=False),
        "prior": dict(record, watermarked_image_url=None, featured=True, is_shared=True),
    }
    await db.images.insert_many(list(records.values()))
    ids = {name: str(row["_id"]) for name, row in records.items()}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        yield client, ids, storage


async def test_gallery_scopes_and_allowlists(gallery):
    client, ids, _ = gallery
    base = "/api/images/get"
    for viewer in (None, "guest_sample", "member", "other", "admin"):
        result = await client.get(base + "?user_id=member&featured=false&exclude_user_id=other",
                                  headers=headers(viewer))
        assert result.headers["cache-control"] == "private, no-store"
        item, = result.json()
        assert item == {
            "_id": ids["paid"], "is_shared": True, "likes_count": 1,
            "liked_by_me": viewer == "other", "watermarked_image_url": "/api/images/preview/" + ids["paid"],
        }
        mine = await client.get(base + "?scope=mine&user_id=member&sort_by=Most%20Liked", headers=headers(viewer))
        if viewer is None:
            assert mine.status_code == 401
        else:
            expected = {"member": 4, "guest_sample": 1}.get(viewer, 0)
            assert len(mine.json()) == expected
            for row in mine.json():
                assert row["user_id"] == viewer and row["prompt"] == "private prompt"
                assert not {"image_url", "hd_task_id", "likes", "new_internal_field"} & row.keys()
        admin = await client.get(base + "?scope=admin", headers=headers(viewer))
        if viewer == "admin":
            assert len(admin.json()) == 5
            assert "private" not in admin.text
        else:
            assert admin.status_code == (403 if viewer else 401)
    invalid = await client.get(base, headers={"Authorization": "Bearer invalid"})
    assert invalid.status_code == 401


async def test_sharing_withdrawal_and_preview_authorization(gallery, local_runware_db):
    client, ids, storage = gallery
    image_id = ids["legacy"]
    detail = "/api/images/get/" + image_id
    preview = "/api/images/preview/" + image_id
    sharing = "/api/images/sharing/" + image_id
    for viewer in (None, "guest_sample", "other"):
        assert (await client.get(detail, headers=headers(viewer))).status_code == 404
        assert (await client.get(preview, headers=headers(viewer))).status_code == 404
    storage.assert_not_awaited()
    for viewer in ("member", "admin"):
        assert (await client.get(detail, headers=headers(viewer))).status_code == 200
        assert (await client.get(preview, headers=headers(viewer))).status_code == 200
    for viewer in (None, "guest_sample", "other", "admin"):
        denied = await client.put(sharing, json={"is_shared": True}, headers=headers(viewer))
        assert denied.status_code in (401, 403, 404)
    owner = headers("member")
    assert (await client.put(sharing, json={"is_shared": "true"}, headers=owner)).status_code == 422
    assert (await client.put(sharing, json={"is_shared": True}, headers=owner)).status_code == 200
    for viewer in (None, "guest_sample", "other"):
        public = await client.get(detail, headers=headers(viewer))
        assert public.status_code == 200 and "private" not in public.text
        assert public.headers["cache-control"] == "private, no-store"
        assert "unlocked" not in public.json()
        response = await client.get(preview, headers=headers(viewer))
        assert response.content == b"png"
        assert response.headers["cache-control"] == "private, no-store"
        storage.assert_awaited_with(image_id + ".png", "test-previews")
    assert (await client.put(sharing, json={"is_shared": False}, headers=owner)).status_code == 200
    for path in (detail, preview):
        assert (await client.get(path)).status_code == 404
    row = await local_runware_db.images.find_one({"_id": ObjectId(image_id)})
    assert not row["featured"] and not row["is_hero"] and not row["is_shared"]
    feature = "/api/images/bookmark/" + image_id
    assert (await client.put(feature, headers=headers("admin"))).status_code == 409
    link = ids["link"]
    assert (await client.put("/api/images/bookmark/" + link, headers=headers("admin"))).status_code == 200
    assert (await client.put("/api/images/hero/" + link, headers=headers("admin"))).status_code == 200
    listed = (await client.get("/api/images/get")).json()
    assert {row["_id"] for row in listed} == {link, ids["paid"]}
    assert (await client.put("/api/images/like/" + image_id, headers=headers("other"))).status_code == 404
    assert (await client.get("/api/images/get/" + ids["link"])).status_code == 200
    assert (await client.get("/api/images/get/" + ids["guest"], headers=headers("guest_sample"))).status_code == 200
    assert (await client.get("/api/images/get/" + ids["guest"], headers=owner)).status_code == 404


async def test_downloads_are_independent_of_sharing(gallery):
    client, ids, storage = gallery
    for name in ("legacy", "paid", "link", "prior"):
        image_id = ids[name]
        key = f"hd/v1/{image_id}/private-task.png" if name == "paid" else f"{image_id}.png"
        path = "/api/images/download/" + image_id
        admin_path = "/api/admin/download/" + image_id
        storage.reset_mock()
        for viewer in (None, "guest_sample", "other", "admin"):
            response = await client.get(path, headers=headers(viewer))
            assert response.status_code == (404 if viewer else 401)
        assert (await client.get(admin_path, headers=headers("member"))).status_code == 403
        storage.assert_not_awaited()
        owner = await client.get(path, headers=headers("member"))
        if name == "link":
            assert owner.status_code == 404
            storage.assert_not_awaited()
        else:
            assert owner.content == b"png"
            assert owner.headers["cache-control"] == "private, no-store"
            storage.assert_awaited_once_with(key)
        admin = await client.get(admin_path, headers=headers("admin"))
        assert admin.content == b"png"
        storage.assert_awaited_with(key)
        info = await client.get(f"/api/admin/image/{image_id}/info", headers=headers("admin"))
        assert info.status_code == 200 and "private" not in info.text
    assert (await client.get("/api/images/get/" + ids["prior"])).status_code == 404


async def test_guest_transfer_keeps_other_guests_private(monkeypatch, local_runware_db):
    from api.controllers import users_controller
    from api.schemas.schemas import UserAuth

    db = local_runware_db
    monkeypatch.setattr(users_controller, "users", db.users)
    monkeypatch.setattr(users_controller, "images", db.images)
    for guest in ("guest_a", "guest_b"):
        await db.images.insert_one({"_id": guest, "user_id": guest})
        await db.generation_jobs.insert_one({"_id": guest, "user_id": guest})
    await users_controller.authenticate_user(UserAuth(
        name="Test", email="test@example.test", guest_id="guest_a",
        auth_providers=[{"provider": "email", "providerId": "test@example.test"}],
    ))
    owner_id = str((await db.users.find_one({}))["_id"])
    for collection in (db.images, db.generation_jobs):
        assert (await collection.find_one({"_id": "guest_a"}))["user_id"] == owner_id
        assert (await collection.find_one({"_id": "guest_b"}))["user_id"] == "guest_b"
