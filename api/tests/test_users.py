import asyncio

import pytest
from bson import ObjectId
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException
from api.controllers import users_controller
from api.scripts.migrate_email_keys import migrate
from api.utils.identity import EMAIL_INDEX

from api.controllers.users_controller import (
    authenticate_user,
    get_user_info,
    increment_user_count,
)
from api.schemas.schemas import AuthProvider, UserAuth


# ---------------------------------------------------------------------------- #
#                                   FIXTURES                                   #
# ---------------------------------------------------------------------------- #

FAKE_USER_ID = "507f1f77bcf86cd799439011"
FAKE_GUEST_ID = "guest_session_xyz"

GOOGLE_PROVIDER = AuthProvider(provider="google", providerId="google_123")
EMAIL_PROVIDER = AuthProvider(provider="email", providerId="TEST@example.com")


def _db_user(**overrides):
    base = {
        "_id": ObjectId(FAKE_USER_ID),
        "name": "Test User",
        "email": "test@example.com",
        "auth_providers": [{"provider": "google", "providerId": "google_123"}],
        "picture": None,
        "image_counts": {},
        "credits": 10,
        "payment_history": [],
    }
    base.update(overrides)
    return base


def _user_auth(**overrides):
    defaults = dict(
        name="Test User",
        email="test@example.com",
        auth_providers=[GOOGLE_PROVIDER],
        guest_id=None,
        picture=None,
    )
    defaults.update(overrides)
    return UserAuth(**defaults)


# ---------------------------------------------------------------------------- #
#                              GET USER INFO                                   #
# ---------------------------------------------------------------------------- #

@patch("api.controllers.users_controller.users")
async def test_get_user_info_returns_user_when_found(mock_users):
    mock_users.find_one = AsyncMock(return_value=_db_user())

    result = await get_user_info("test@example.com")

    assert result.email == "test@example.com"
    assert result.name == "Test User"


@patch("api.controllers.users_controller.users")
async def test_get_user_info_raises_404_when_not_found(mock_users):
    mock_users.find_one = AsyncMock(return_value=None)

    with pytest.raises(HTTPException) as exc_info:
        await get_user_info("nobody@example.com")

    assert exc_info.value.status_code == 404


@patch("api.controllers.users_controller.users")
async def test_get_user_info_returns_matched_user(mock_users):
    mock_users.find_one = AsyncMock(return_value={
        "_id": "507f1f77bcf86cd799439012",
        "name": "A", "email": "a@b.com",
        "auth_providers": [], "credits": 10, "payment_history": [],
    })
    result = await get_user_info("a@b.com")
    assert result.email == "a@b.com"
    mock_users.find_one.assert_awaited_once_with({"email_key": "a@b.com"})


# ---------------------------------------------------------------------------- #
#                            AUTHENTICATE USER                                 #
# ---------------------------------------------------------------------------- #

@pytest.fixture
async def accounts(local_runware_db, monkeypatch):
    monkeypatch.setattr(users_controller, "users", local_runware_db.users)
    monkeypatch.setattr(users_controller, "images", local_runware_db.images)
    return local_runware_db


async def test_concurrent_first_logins_and_guest_transfer(accounts):
    for collection in (accounts.images, accounts.generation_jobs):
        await collection.insert_many([{"user_id": FAKE_GUEST_ID}, {"user_id": "guest_other"}])

    async def sign_in(i):
        return await authenticate_user(_user_auth(
            email=" Test@Example.com " if i % 2 else "test@example.com",
            auth_providers=[GOOGLE_PROVIDER if i % 2 else EMAIL_PROVIDER],
            guest_id=FAKE_GUEST_ID,
        ))

    results = await asyncio.gather(*(sign_in(i) for i in range(16)))
    assert all(result.status_code == 200 for result in results)
    assert await accounts.users.count_documents({}) == 1
    user = await accounts.users.find_one({})
    assert user["email"] == user["email_key"] == "test@example.com"
    assert "credits" not in user and "payment_history" not in user
    assert sorted(user["auth_providers"], key=lambda p: p["provider"]) == [
        {"provider": "email", "providerId": user["email_key"]},
        GOOGLE_PROVIDER.model_dump(),
    ]
    for collection in (accounts.images, accounts.generation_jobs):
        assert await collection.count_documents({"user_id": str(user["_id"])}) == 1
        assert await collection.count_documents({"user_id": "guest_other"}) == 1


async def test_migration_preserves_existing_owner_and_provider(accounts):
    original = _db_user(email=" Test@Example.COM ")
    await accounts.users.insert_one(original)
    await accounts.images.insert_one({"user_id": FAKE_USER_ID, "unlocked": True})
    await accounts.images.insert_one({"user_id": "other-member"})
    with pytest.raises(HTTPException, match="Account migration required"):
        await authenticate_user(_user_auth())
    assert await migrate(accounts.users) == 1
    assert "email_key" not in await accounts.users.find_one({})
    assert await migrate(accounts.users, apply=True) == 1
    assert await migrate(accounts.users, apply=True) == 0
    assert (await accounts.users.index_information())[EMAIL_INDEX]["unique"]
    await authenticate_user(_user_auth(guest_id="other-member"))
    assert await accounts.users.find_one({}) == dict(original, email_key="test@example.com")
    assert (await get_user_info("TEST@example.com")).email == original["email"]
    assert (await accounts.images.find_one({"unlocked": True}))["user_id"] == FAKE_USER_ID
    assert await accounts.images.find_one({"user_id": "other-member"})


async def test_migration_stops_before_writing_on_ambiguous_accounts(accounts):
    await accounts.users.insert_many([
        {"email": "Test@example.com"}, {"email": " test@example.com "}, {"email": None},
    ])
    with pytest.raises(ValueError):
        await migrate(accounts.users, apply=True)
    assert await accounts.users.count_documents({"email_key": {"$exists": True}}) == 0
    assert EMAIL_INDEX not in await accounts.users.index_information()


async def test_provider_conflict_does_not_transfer_guest(accounts):
    await authenticate_user(_user_auth())
    await accounts.images.insert_one({"user_id": FAKE_GUEST_ID})
    with pytest.raises(HTTPException, match="Provider conflict"):
        await authenticate_user(_user_auth(
            auth_providers=[AuthProvider(provider="google", providerId="different")],
            guest_id=FAKE_GUEST_ID,
        ))
    assert await accounts.images.find_one({"user_id": FAKE_GUEST_ID})
    assert (await accounts.users.find_one({}))["auth_providers"] == [GOOGLE_PROVIDER.model_dump()]


# ---------------------------------------------------------------------------- #
#                          INCREMENT USER COUNT                                #
# ---------------------------------------------------------------------------- #

@patch("api.controllers.users_controller.db")
async def test_increment_skips_db_for_guest_user(mock_db):
    """Guest users must never trigger any database write."""
    await increment_user_count("guest_abc123", {"generate": "1"})

    mock_db.__getitem__.assert_not_called()


@patch("api.controllers.users_controller.db")
async def test_increment_generate_increments_count(mock_db):
    """A generate action must increment the image_counts.year.month.generate field."""
    mock_collection = AsyncMock()
    mock_db.__getitem__ = MagicMock(return_value=mock_collection)

    await increment_user_count(FAKE_USER_ID, {"generate": "1"})

    generate_call = next(
        c for c in mock_collection.update_one.call_args_list
        if any("generate" in k for k in c.args[1].get("$inc", {}).keys())
    )
    assert generate_call is not None


@patch("api.controllers.users_controller.db")
async def test_increment_generate_does_not_touch_credits(mock_db):
    """increment_user_count must not modify the credits field."""
    mock_collection = AsyncMock()
    mock_db.__getitem__ = MagicMock(return_value=mock_collection)

    await increment_user_count(FAKE_USER_ID, {"generate": "1"})

    for c in mock_collection.update_one.call_args_list:
        assert "credits" not in c.args[1].get("$inc", {})


@patch("api.controllers.users_controller.db")
async def test_increment_upscale_increments_count(mock_db):
    """An upscale action must increment the image_counts.year.month.upscale field."""
    mock_collection = AsyncMock()
    mock_db.__getitem__ = MagicMock(return_value=mock_collection)

    await increment_user_count(FAKE_USER_ID, {"upscale_resize": 1024})

    upscale_call = next(
        c for c in mock_collection.update_one.call_args_list
        if any("upscale" in k for k in c.args[1].get("$inc", {}).keys())
    )
    assert upscale_call is not None


@patch("api.controllers.users_controller.db")
async def test_increment_download_increments_count(mock_db):
    """A download action must increment the image_counts.year.month.download field."""
    mock_collection = AsyncMock()
    mock_db.__getitem__ = MagicMock(return_value=mock_collection)

    await increment_user_count(FAKE_USER_ID, {"download": True})

    download_call = next(
        c for c in mock_collection.update_one.call_args_list
        if any("download" in k for k in c.args[1].get("$inc", {}).keys())
    )
    assert download_call is not None


