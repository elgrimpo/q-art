"""Deliver allowlisted creator funnel events from the persisted job."""
import asyncio
import json
import logging
import os
import re
from datetime import timezone
from pathlib import Path
from uuid import UUID

import httpx

logger = logging.getLogger(__name__)
URL = "https://api2.amplitude.com/2/httpapi"
ANALYTICS_DATA_DIR = Path(__file__).resolve().parents[2] / "src/_utils"
with (ANALYTICS_DATA_DIR / "acquisition-pages.json").open(encoding="utf-8") as file:
    ENTRY_PAGES = set(json.load(file))
with (ANALYTICS_DATA_DIR / "use-cases.json").open(encoding="utf-8") as file:
    USE_CASES_BY_PAGE = {f"/use-cases/{page['slug']}": page["slug"] for page in json.load(file)}
ENTRY_PAGES.update(USE_CASES_BY_PAGE)
ENTRY_POINTS = {"generate", "iterate", "newVariation", "retry"}
CHANNELS = {"campaign", "organic_search", "ai_referral", "social", "other_referral", "direct", "unknown"}
UTM_FIELDS = ("utm_source", "utm_medium", "utm_campaign", "utm_content", "utm_term")
CAMPAIGN_SLUG = re.compile(r"[a-z][a-z0-9]*(?:[-_][a-z0-9]+)*")
HOSTNAME = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")
CONTINUATION_HOSTS = ("qr-ai.co", "accounts.google.com", "stripe.com")


def acquisition_properties(values):
    if not isinstance(values, dict):
        return {}
    properties = {}
    for prefix in ("first_touch_", "session_"):
        channel = values.get(prefix + "channel")
        page = values.get(prefix + "landing_path")
        if not isinstance(channel, str) or channel not in CHANNELS:
            continue
        properties[prefix + "channel"] = channel
        properties[prefix + "status"] = "incomplete" if channel == "unknown" else "complete"
        properties[prefix + "landing_path"] = page if isinstance(page, str) and page in ENTRY_PAGES else "other"
        domain = values.get(prefix + "external_domain")
        if (
            isinstance(domain, str) and len(domain) <= 253 and HOSTNAME.fullmatch(domain)
            and not any(domain == host or domain.endswith("." + host) for host in CONTINUATION_HOSTS)
        ):
            properties[prefix + "external_domain"] = domain
        for field in UTM_FIELDS:
            tag = values.get(prefix + field)
            if isinstance(tag, str) and len(tag) <= 48 and CAMPAIGN_SLUG.fullmatch(tag):
                properties[prefix + field] = tag
        click_id_present = values.get(prefix + "click_id_present")
        if isinstance(click_id_present, bool):
            properties[prefix + "click_id_present"] = click_id_present
    return properties


def ingestion_key():
    return os.getenv("AMPLITUDE_API_KEY") or os.getenv("NEXT_PUBLIC_AMPLITUDE_API_KEY")


def identity(metadata, user, request_key=None):
    if not isinstance(metadata, dict):
        return None
    try:
        device_id = str(UUID(metadata.get("device_id")))
    except (AttributeError, TypeError, ValueError):
        return None
    entry_page = metadata.get("entry_page")
    if not isinstance(entry_page, str) or entry_page not in ENTRY_PAGES:
        entry_page = "other"
    use_case = USE_CASES_BY_PAGE.get(entry_page)
    entry_point = metadata.get("entry_point")
    traffic = metadata.get("traffic_type")
    if user.get("is_admin"):
        traffic = "internal"
    try:
        retry_of = str(UUID(metadata.get("retry_of")))
    except (AttributeError, TypeError, ValueError):
        retry_of = None
    try:
        request_id = str(UUID(request_key))
    except (AttributeError, TypeError, ValueError):
        request_id = None
    session_id = metadata.get("session_id")
    # Amplitude session IDs are Unix epoch milliseconds.
    valid_session = type(session_id) is int and 1_000_000_000_000 <= session_id < 10_000_000_000_000
    return {
        "device_id": device_id,
        **({"session_id": session_id} if valid_session else {}),
        "user_id": None if user.get("is_guest") else user["user_id"],
        "properties": {
            **acquisition_properties(metadata.get("acquisition")),
            "entry_page": entry_page,
            **({"use_case": use_case} if use_case else {}),
            "entry_point": entry_point if isinstance(entry_point, str) and entry_point in ENTRY_POINTS else "other",
            "traffic_type": traffic if traffic in ("production", "internal", "test") else "unknown",
            **({"retry_of_job_id": retry_of} if retry_of else {}),
            **({"request_id": request_id} if request_id else {}),
        },
    }


def score_band(score):
    if score is None:
        return "unavailable"
    for threshold, band in ((90, "excellent"), (80, "good"), (70, "fair"), (40, "poor")):
        if score >= threshold:
            return band
    return "unscannable"


def event(row, name, suffix, instant, **properties):
    identity = row["funnel_identity"]
    return {
        "event_type": name,
        "device_id": identity["device_id"],
        **({"session_id": identity["session_id"]} if "session_id" in identity else {}),
        **({"user_id": identity["user_id"]} if identity["user_id"] else {}),
        "insert_id": f"qr-{row['_id']}-{suffix}",
        "time": round(instant.timestamp() * 1000),
        "event_properties": {
            **identity["properties"],
            "job_id": row["_id"],
            "imageId": str(row["image_id"]),
            "provider": row["provider"],
            "style_key": row["style_key"],
            **properties,
        },
    }


def terminal_event(row, status, instant, score, recovery_action):
    created = row["created_at"].replace(tzinfo=timezone.utc)
    return event(
        row, "QR Generation Settled", "terminal", instant,
        outcome="completed" if status == "succeeded" else "failed",
        latency_ms=max(0, round((instant - created).total_seconds() * 1000)),
        score_band=score_band(score), attempts=row["attempts"],
        **({"recovery_action": recovery_action} if recovery_action else {}),
    )


async def deliver(jobs, client, api_key):
    cursor = jobs.find({"funnel_events.insert_id": {"$exists": True}}, {"funnel_events": 1}).limit(50)
    async for row in cursor:
        for pending in row["funnel_events"]:
            response = await client.post(URL, json={"api_key": api_key, "events": [pending]})
            if response.status_code != 200:
                logger.warning("Amplitude ingestion did not acknowledge %s (HTTP %s)",
                               pending["insert_id"], response.status_code)
                if response.status_code == 400:
                    continue
                return
            await jobs.update_one({"_id": row["_id"]}, {
                "$pull": {"funnel_events": {"insert_id": pending["insert_id"]}},
            })


async def run_delivery(jobs, api_key):
    async with httpx.AsyncClient(timeout=5) as client:
        while True:
            try:
                await deliver(jobs, client, api_key)
            except Exception as exc:
                logger.warning("Amplitude creator event delivery failed (%s)", type(exc).__name__)
            await asyncio.sleep(5)
