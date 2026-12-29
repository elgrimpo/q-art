#!/usr/bin/env python3
"""Aggregate Amplitude page views from Export API archives. Outputs counts only."""

import argparse
from collections import Counter
from datetime import date, datetime, timedelta, timezone
import gzip
import io
import json
from pathlib import Path
import zipfile
from zoneinfo import ZoneInfo

from urllib.parse import urlsplit

PAGE_VIEW = "[Amplitude] Page Viewed"
CHANNELS = {"campaign", "organic_search", "ai_referral", "social", "other_referral", "direct"}
ROOT = Path(__file__).resolve().parents[1]
SLUGS = json.loads((ROOT / "src/_utils/use-cases.json").read_text())
PUBLIC_PATHS = set(json.loads((ROOT / "src/_utils/acquisition-pages.json").read_text()))
PUBLIC_PATHS.update(f"/use-cases/{row['slug']}" for row in SLUGS)


def safe_path(path):
    if not isinstance(path, str):
        return "other"
    if path in PUBLIC_PATHS:
        return path
    if path.startswith("/styles/"):
        return "/styles/[slug]"
    if path.startswith("/images/"):
        return "/images/[id]"
    return "other"


def entries(archive):
    with zipfile.ZipFile(archive) as files:
        for name in files.namelist():
            if not name.endswith((".gz", ".json", ".jsonl")):
                continue
            with files.open(name) as compressed:
                stream = gzip.GzipFile(fileobj=compressed) if name.endswith(".gz") else compressed
                with io.TextIOWrapper(stream, encoding="utf-8") as lines:
                    for line in lines:
                        if line.strip():
                            yield json.loads(line)


def cohort_rows(counter, columns):
    return [dict(zip(columns, key), visitors=count) for key, count in sorted(counter.items())]


def record_google_landing(users, day, visitor, row, zone):
    props = row.get("event_properties") or {}
    host = props.get("session_external_domain") or ""
    if props.get("session_channel") != "organic_search" or not isinstance(host, str):
        return
    if host.removeprefix("www.").split(".", 1)[0] != "google":
        return
    session_id = row.get("session_id")
    if type(session_id) is not int or not 1_000_000_000_000 <= session_id < 10_000_000_000_000:
        return
    if datetime.fromtimestamp(session_id / 1000, zone).date() != day:
        return
    path = safe_path(props.get("session_landing_path"))
    users.setdefault((day.isoformat(), path), set()).add(visitor)


def weekly_report(rows, start, end, zone):
    first_week = {}
    google_users = {}
    excluded = Counter()
    for _, day, visitor, row in rows:
        props = row.get("event_properties") or {}
        user_props = row.get("user_properties") or {}
        if not start <= day <= end:
            continue
        if str(user_props.get("is_internal")).lower() == "true":
            excluded["internal"] += 1
            continue
        traffic = props.get("traffic_type")
        if traffic != "production":
            excluded[traffic if traffic in ("internal", "test") else "unset_or_unknown"] += 1
            continue
        week = (day - timedelta(days=day.weekday())).isoformat()
        first_week.setdefault((week, visitor), row)
        record_google_landing(google_users, day, visitor, row, zone)

    breakdowns = {}
    coverage = Counter()
    for scope in ("first_touch", "session"):
        counts = Counter()
        for (week, _), row in first_week.items():
            props = row.get("event_properties") or {}
            reported = props.get(f"{scope}_channel")
            captured = props.get(f"{scope}_status") == "complete" and reported in CHANNELS
            channel = reported if captured else "unknown"
            path = safe_path(props.get(f"{scope}_landing_path"))
            counts[week, channel, path] += 1
            coverage[week, scope, captured] += 1
        breakdowns[scope] = cohort_rows(counts, ("week_start", "channel", "landing_path"))

    weekly_coverage = []
    for week, scope in sorted({(week, scope) for week, scope, _ in coverage}):
        complete = coverage[week, scope, True]
        unknown = coverage[week, scope, False]
        total = complete + unknown
        weekly_coverage.append({
            "week_start": week, "scope": scope, "visitors": total,
            "captured": complete, "unknown": unknown, "coverage_percent": round(100 * complete / total, 1),
        })
    return {
        **breakdowns, "coverage": weekly_coverage,
        "excluded_page_view_events": dict(excluded),
        "daily_google_organic": [
            {"date": day, "landing_path": path, "visitors": len(visitors)}
            for (day, path), visitors in sorted(google_users.items())
        ],
    }


def observed_domain(value):
    if not isinstance(value, str) or not value.strip():
        return "(none)"
    try:
        parsed = urlsplit(value if "://" in value else f"//{value}")
        return parsed.hostname or "(none)"
    except ValueError:
        return "(invalid)"


def legacy_bucket(row):
    props = row.get("user_properties") or {}
    initial = props.get("initial_referring_domain")
    if initial == "EMPTY":
        return "EMPTY"
    return observed_domain(initial)


def legacy_report(rows, start, end):
    earliest_visitor = {}
    earliest_session = {}
    initial_viewers = {}
    unkeyed = set()
    for instant, day, visitor, row in rows:
        earliest_visitor.setdefault(visitor, (day, row))
        session_id = row.get("session_id")
        if type(session_id) is int and session_id > 0:
            earliest_session.setdefault((visitor, session_id), (day, row))
        elif start <= day <= end:
            unkeyed.add(visitor)
        if start <= day <= end:
            initial_viewers.setdefault(legacy_bucket(row), set()).add(visitor)

    def summarize(earliest):
        counts = Counter()
        for day, row in earliest.values():
            if not start <= day <= end:
                continue
            props = row.get("event_properties") or {}
            tags = "present" if any(props.get(f"utm_{key}") for key in ("source", "medium", "campaign", "content", "term")) else "absent"
            domain = observed_domain(props.get("referring_domain") or props.get("referrer"))
            path = safe_path(props.get("[Amplitude] Page Path"))
            counts[legacy_bucket(row), domain, path, tags] += 1
        columns = ("initial_referring_domain", "observed_domain", "landing_path", "legacy_utm_tags")
        return [dict(zip(columns, key), count=count) for key, count in sorted(counts.items())]

    return {
        "unique_viewers": len(set().union(*initial_viewers.values())),
        "viewers_with_missing_initial_domain": len(
            initial_viewers.get("EMPTY", set()) | initial_viewers.get("(none)", set())
        ),
        "initial_referring_domain": {key: len(value) for key, value in sorted(initial_viewers.items())},
        "earliest_available_by_visitor": summarize(earliest_visitor),
        "earliest_available_by_session": summarize(earliest_session),
        "visitors_with_a_page_view_missing_session_id": len(unkeyed),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("start", type=date.fromisoformat)
    parser.add_argument("end", type=date.fromisoformat)
    parser.add_argument("archives", nargs="+", type=Path)
    parser.add_argument("--mode", choices=("weekly", "legacy"), default="weekly")
    parser.add_argument("--timezone", default="America/Los_Angeles", help="IANA time zone for date boundaries")
    parser.add_argument("--merged-ids", type=Path, help="Optional JSON mapping from original to final Amplitude IDs")
    args = parser.parse_args()
    if args.start > args.end:
        parser.error("start must be on or before end")
    zone = ZoneInfo(args.timezone)
    merged = json.loads(args.merged_ids.read_text()) if args.merged_ids else {}
    rows = []
    seen = set()
    for archive in args.archives:
        for row in entries(archive):
            if row.get("event_type") != PAGE_VIEW or row.get("amplitude_id") is None:
                continue
            event_uuid = row.get("uuid")
            if event_uuid and event_uuid in seen:
                continue
            if event_uuid:
                seen.add(event_uuid)
            instant = datetime.fromisoformat(row["event_time"].replace("Z", "+00:00"))
            if instant.tzinfo is None:
                instant = instant.replace(tzinfo=timezone.utc)
            day = instant.astimezone(zone).date()
            original = str(row["amplitude_id"])
            rows.append((instant, day, str(merged.get(original, original)), row))
    rows.sort(key=lambda record: (record[0], record[3].get("event_id") or 0, record[3].get("uuid") or ""))
    if args.mode == "weekly":
        report = weekly_report(rows, args.start, args.end, zone)
    else:
        report = legacy_report(rows, args.start, args.end)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
