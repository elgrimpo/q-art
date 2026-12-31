import asyncio
import json
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, Mock, patch

import pytest
from fastapi import HTTPException
from fastapi.responses import JSONResponse

from api.controllers import login_code_controller as login
from api.controllers.login_code_controller import request_login_code, verify_login_code

EMAIL = "user@example.test"


@pytest.fixture
async def mailbox(isolated_db, monkeypatch):
    clock = Mock(return_value=datetime.utcnow().replace(microsecond=0))
    send = AsyncMock()
    monkeypatch.setattr(login, "_now", clock)
    monkeypatch.setattr(login, "login_codes", isolated_db.login_code_state)
    monkeypatch.setattr(login, "_index_ensured", False)
    monkeypatch.setattr(login, "send_login_code_email", send)
    monkeypatch.setattr(login.secrets, "randbelow", Mock(side_effect=range(100)))
    return clock, send


async def test_concurrent_sends_and_single_consumption(mailbox):
    clock, send = mailbox
    results = await asyncio.gather(*(request_login_code(" User@Example.TEST ") for _ in range(12)),
                                   return_exceptions=True)
    assert sum(isinstance(r, JSONResponse) for r in results) == 1
    assert sum(isinstance(r, HTTPException) and r.detail == "ResendCooldown" for r in results) == 11
    send.assert_awaited_once()
    email, code = send.await_args.args
    assert email == EMAIL and len(code) == 6 and code.isdigit()
    row = await login.login_codes.find_one({"_id": EMAIL})
    assert row["challenge"]["code_hash"] == login._hash_code(email, code)
    assert row["challenge"]["attempts"] == 0
    assert row["challenge"]["expires_at"] < row["cleanup_at"]
    assert "code" not in row["challenge"]
    assert (await login.login_codes.index_information())["cleanup_at_1"]["expireAfterSeconds"] == 0

    results = await asyncio.gather(*(verify_login_code(email, code) for _ in range(12)),
                                   return_exceptions=True)
    assert [json.loads(r.body) for r in results if isinstance(r, JSONResponse)] == [{"name": "user"}]
    assert sum(isinstance(r, HTTPException) and r.detail == "InvalidCode" for r in results) == 11
    with pytest.raises(HTTPException, match="ResendCooldown"):
        await request_login_code(email)


async def test_rolling_cap_survives_expiry_and_consumption(mailbox):
    clock, send = mailbox
    start = clock.return_value
    for i in range(login.MAX_SENDS_PER_WINDOW):
        clock.return_value = start + timedelta(seconds=i * login.RESEND_COOLDOWN_SECONDS)
        await request_login_code(EMAIL)
        if i == 0:
            await verify_login_code(EMAIL, send.await_args.args[1])
    clock.return_value += timedelta(seconds=login.CODE_TTL_SECONDS)
    with pytest.raises(HTTPException, match="CodeExpired"):
        await verify_login_code(EMAIL, send.await_args.args[1])
    with pytest.raises(HTTPException, match="TooManyRequests"):
        await request_login_code(EMAIL)
    assert send.await_count == login.MAX_SENDS_PER_WINDOW
    clock.return_value = start + timedelta(hours=1)
    await request_login_code(EMAIL)
    assert send.await_count == login.MAX_SENDS_PER_WINDOW + 1


async def test_failed_delivery_preserves_code_and_allows_retry(mailbox):
    clock, send = mailbox
    await request_login_code(EMAIL)
    first = send.await_args.args[1]
    clock.return_value += timedelta(minutes=1)
    send.side_effect = HTTPException(502, "EmailSendFailed")
    with pytest.raises(HTTPException, match="EmailSendFailed"):
        await request_login_code(EMAIL)
    await verify_login_code(EMAIL, first)
    send.side_effect = None
    await request_login_code(EMAIL)
    row = await login.login_codes.find_one({"_id": EMAIL})
    assert len(row["sends"]) == 2


async def test_replacement_rejects_stale_writes_and_bounds_attempts(mailbox):
    clock, send = mailbox
    await request_login_code(EMAIL)
    first = send.await_args.args[1]
    snapshot = await login.login_codes.find_one({"_id": EMAIL})
    clock.return_value += timedelta(minutes=1)
    await request_login_code(EMAIL)
    current = send.await_args.args[1]
    with patch.object(login.login_codes, "find_one", AsyncMock(return_value=snapshot)):
        for guess in (first, "000000"):
            with pytest.raises(HTTPException, match="InvalidCode"):
                await verify_login_code(EMAIL, guess)
    assert (await login.login_codes.find_one({"_id": EMAIL}))["challenge"]["attempts"] == 0
    errors = await asyncio.gather(*(verify_login_code(EMAIL, first) for _ in range(12)),
                                  return_exceptions=True)
    assert all(isinstance(e, HTTPException) and e.status_code == 400 for e in errors)
    row = await login.login_codes.find_one({"_id": EMAIL})
    assert row["challenge"]["attempts"] == login.MAX_ATTEMPTS
    with pytest.raises(HTTPException, match="TooManyAttempts"):
        await verify_login_code(EMAIL, current)


@pytest.mark.parametrize("failed", [True, False])
async def test_delayed_send_cannot_replace_newer_challenge(mailbox, failed):
    clock, send = mailbox

    async def slow_delivery(email, _code):
        clock.return_value += timedelta(minutes=1)
        send.side_effect = None
        await request_login_code(email)
        if failed:
            raise HTTPException(502, "EmailSendFailed")

    send.side_effect = slow_delivery
    with pytest.raises(HTTPException, match="EmailSendFailed" if failed else "CodeSuperseded"):
        await request_login_code(EMAIL)
    await verify_login_code(EMAIL, send.await_args.args[1])
    row = await login.login_codes.find_one({"_id": EMAIL})
    assert len(row["sends"]) == (1 if failed else 2)


@patch("api.main.request_login_code", new_callable=AsyncMock)
async def test_request_code_endpoint_delegates(mock_req):
    from api.main import request_code_endpoint
    from api.schemas.schemas import LoginCodeRequest

    await request_code_endpoint(LoginCodeRequest(email=EMAIL), _=None)
    mock_req.assert_awaited_once_with(EMAIL)


@patch("api.main.verify_login_code", new_callable=AsyncMock)
async def test_verify_code_endpoint_delegates(mock_verify):
    from api.main import verify_code_endpoint
    from api.schemas.schemas import LoginCodeVerify

    await verify_code_endpoint(LoginCodeVerify(email=EMAIL, code="123456"), _=None)
    mock_verify.assert_awaited_once_with(EMAIL, "123456")
