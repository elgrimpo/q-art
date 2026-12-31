"""Database integrations use only the per-test local MongoDB fixture."""
import os
import time

import jwt
import pytest


@pytest.fixture
async def mongo_db(local_runware_db, monkeypatch):
    from api.controllers import images_controller, users_controller, payment_controller, styles_controller
    from api.utils import auth

    db = local_runware_db
    for module in (users_controller, images_controller):
        monkeypatch.setattr(module, "db", db)
        monkeypatch.setattr(module, "images", db.images)
        monkeypatch.setattr(module, "users", db.users)
    monkeypatch.setattr(auth, "users", db.users)
    monkeypatch.setattr(payment_controller, "_images", db.images)
    monkeypatch.setattr(styles_controller, "styles", db.styles)
    return db


def mint_guest_jwt(guest_id: str) -> str:
    """Return a signed user-scoped JWT for a guest identity."""
    secret = os.environ["BACKEND_JWT_SECRET"]
    now = int(time.time())
    return jwt.encode(
        {
            "sub": guest_id,
            "email": f"{guest_id}@anonymous.com",
            "is_guest": True,
            "scope": "user",
            "iat": now,
            "exp": now + 3600,
        },
        secret,
        algorithm="HS256",
    )


def mint_service_jwt() -> str:
    """Return a signed service-scoped JWT for /api/user/auth calls."""
    secret = os.environ["BACKEND_JWT_SECRET"]
    now = int(time.time())
    return jwt.encode(
        {"scope": "service", "iat": now, "exp": now + 3600},
        secret,
        algorithm="HS256",
    )


def mint_user_jwt(user_id: str, email: str) -> str:
    """Return a signed user-scoped JWT for a real (non-guest) identity."""
    secret = os.environ["BACKEND_JWT_SECRET"]
    now = int(time.time())
    return jwt.encode(
        {
            "sub": email,
            "email": email,
            "is_guest": False,
            "scope": "user",
            "iat": now,
            "exp": now + 3600,
        },
        secret,
        algorithm="HS256",
    )
