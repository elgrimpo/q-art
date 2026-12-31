# Passwordless email login codes (QRAI-82).
import hashlib
import hmac
import logging
import os
import secrets
from datetime import datetime, timedelta

import certifi
import httpx
import motor.motor_asyncio as motor
from fastapi import HTTPException
from fastapi.responses import JSONResponse
from pymongo.errors import DuplicateKeyError

from api.utils.identity import email_key

logger = logging.getLogger(__name__)

# ---------------------------- INITIALIAZE CLIENT ---------------------------- #
mongo_url = os.environ["MONGO_URL"]
_tls = {"tlsCAFile": certifi.where()} if "localhost" not in mongo_url else {}
client = motor.AsyncIOMotorClient(mongo_url, **_tls)
db = client.get_database("QART")
login_codes = db.get_collection("login_code_state")

# ------------------------------- TUNING KNOBS ------------------------------- #
CODE_TTL_SECONDS = 600          # code valid for 10 minutes
RESEND_COOLDOWN_SECONDS = 60    # min gap between sends to one email
MAX_ATTEMPTS = 5                # wrong-code guesses before invalidation
SEND_WINDOW_SECONDS = 3600      # hourly send window
MAX_SENDS_PER_WINDOW = 5        # max sends per email per window

RESEND_API_URL = "https://api.resend.com/emails"

_index_ensured = False


async def _ensure_ttl_index():
    # Keep the rolling send history after challenge expiry or consumption.
    global _index_ensured
    if not _index_ensured:
        await login_codes.create_index("cleanup_at", expireAfterSeconds=0)
        _index_ensured = True


def _hash_code(email: str, code: str) -> str:
    # HMAC binds the code to the email and peppers it with the backend secret,
    # so a DB leak never exposes a usable code.
    secret = os.environ["BACKEND_JWT_SECRET"].encode()
    return hmac.new(secret, f"{email}:{code}".encode(), hashlib.sha256).hexdigest()


# ---------------------------------------------------------------------------- #
#                               REQUEST A CODE                                 #
# ---------------------------------------------------------------------------- #

def _now():
    return datetime.utcnow()


async def _reserve_send(email, now, version):
    # _id uniquely identifies the normalized mailbox. An upsert that misses
    # an existing row because of either guard loses on the unique _id index.
    since = now - timedelta(seconds=SEND_WINDOW_SECONDS)
    cooldown = now - timedelta(seconds=RESEND_COOLDOWN_SECONDS)
    try:
        await login_codes.update_one(
            {
                "_id": email,
                "sends.at": {"$not": {"$gt": cooldown}},
                # sends is chronological and capped at the last five entries.
                "$or": [
                    {f"sends.{MAX_SENDS_PER_WINDOW - 1}": {"$exists": False}},
                    {"sends.0.at": {"$lte": since}},
                ],
            },
            {
                "$push": {"sends": {"$each": [{"at": now, "id": version}],
                                    "$slice": -MAX_SENDS_PER_WINDOW}},
                "$set": {"pending": version, "cleanup_at": now + timedelta(seconds=SEND_WINDOW_SECONDS)},
            },
            upsert=True,
        )
    except DuplicateKeyError:
        row = await login_codes.find_one({"_id": email}, {"sends": 1})
        recent = [s for s in (row or {}).get("sends", []) if s["at"] > since]
        detail = "TooManyRequests" if len(recent) >= MAX_SENDS_PER_WINDOW else "ResendCooldown"
        raise HTTPException(429, detail) from None


async def request_login_code(email: str):
    try:
        await _ensure_ttl_index()
        email = email_key(email)
        version = secrets.token_hex(16)
        code = str(secrets.randbelow(900000) + 100000)
        digest = _hash_code(email, code)
        await _reserve_send(email, _now(), version)
        reservation = {"_id": email, "pending": version}
        try:
            await send_login_code_email(email, code)
        except Exception:
            # A failed delivery leaves any previous challenge usable.
            # Remove only this reservation, even if another send superseded it.
            # The next reservation overwrites pending. Only the matching
            # in-flight sender can publish a challenge.
            await login_codes.update_one(
                {"_id": email}, {"$pull": {"sends": {"id": version}}},
            )
            raise

        result = await login_codes.update_one(reservation, {
            "$set": {"challenge": {
                "id": version, "code_hash": digest, "attempts": 0,
                "expires_at": _now() + timedelta(seconds=CODE_TTL_SECONDS),
            }},
            "$unset": {"pending": ""},
        })
        if not result.matched_count:
            raise HTTPException(409, "CodeSuperseded")
        return JSONResponse(content={"message": "Code sent"})
    except HTTPException:
        raise
    except Exception:
        logger.error("Login code request failed")
        raise HTTPException(500, "Internal server error") from None


# ---------------------------------------------------------------------------- #
#                                 SEND EMAIL                                   #
# ---------------------------------------------------------------------------- #

async def send_login_code_email(email: str, code: str):
    api_key = os.environ.get("RESEND_API_KEY")
    sender = os.environ.get("EMAIL_FROM", "Q-Art <login@qr-ai.co>")
    if not api_key:
        logger.error("RESEND_API_KEY not set; cannot send login code email")
        raise HTTPException(status_code=500, detail="EmailNotConfigured")

    payload = {
        "from": sender,
        "to": [email],
        "subject": "Your Q-Art login code",
        "text": f"Your Q-Art login code is {code}. It expires in 10 minutes.",
        "html": (
            f"<p>Your Q-Art login code is <strong>{code}</strong>.</p>"
            f"<p>It expires in 10 minutes.</p>"
        ),
    }
    async with httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=10.0)) as http_client:
        resp = await http_client.post(
            RESEND_API_URL,
            headers={"Authorization": f"Bearer {api_key}"},
            json=payload,
        )
    if not resp.is_success:
        logger.error("Email delivery failed (status %s)", resp.status_code)
        raise HTTPException(status_code=502, detail="EmailSendFailed")


# ---------------------------------------------------------------------------- #
#                                VERIFY A CODE                                 #
# ---------------------------------------------------------------------------- #

async def verify_login_code(email: str, code: str):
    try:
        email = email_key(email)
        row = await login_codes.find_one({"_id": email}, {"challenge": 1})
        challenge = (row or {}).get("challenge")
        if not challenge:
            raise HTTPException(400, "InvalidCode")
        if challenge["expires_at"] <= _now():
            raise HTTPException(400, "CodeExpired")
        if challenge["attempts"] >= MAX_ATTEMPTS:
            raise HTTPException(400, "TooManyAttempts")

        correct = hmac.compare_digest(challenge["code_hash"], _hash_code(email, code))
        # Recheck all conditions at the write. Concurrent guesses cannot affect
        # a replacement challenge, and only one consumer can remove this one.
        result = await login_codes.update_one(
            {
                "_id": email,
                "challenge.id": challenge["id"],
                "challenge.expires_at": {"$gt": _now()},
                "challenge.attempts": {"$lt": MAX_ATTEMPTS},
            },
            {"$unset": {"challenge": ""}} if correct else {"$inc": {"challenge.attempts": 1}},
        )
        if not correct or not result.matched_count:
            raise HTTPException(400, "InvalidCode")
        return JSONResponse(content={"name": email.split("@")[0]})
    except HTTPException:
        raise
    except Exception:
        logger.error("Login code verification failed")
        raise HTTPException(500, "Internal server error") from None
