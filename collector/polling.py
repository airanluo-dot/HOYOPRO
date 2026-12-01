"""Select registered sources for a 15-minute scheduler using persisted evidence and HTTP limits."""
import hashlib
from datetime import timedelta
from urllib.parse import urlsplit

from .parser import instant

NORMAL_REFRESH_MINUTES = 120
EVENT_ACCELERATION_ENABLED = False
# Keep existing failure and 429 retry windows independent of normal refresh.
BACKOFF_BASE_MINUTES = {"P0": 15, "P1": 15, "P2": 30, "P3": 60}
NEAR_BOUNDARY = timedelta(hours=1)
MAX_BACKOFF = timedelta(hours=6)
TIMED_PROGRESS = {"version", "launch", "test", "banner", "livestream", "maintenance", "preload"}


def nearby_games(events, now):
    games = set()
    for event in events:
        if (event.get("eventType") not in TIMED_PROGRESS or event.get("isEstimated") or event.get("isStale")
                or event.get("status") in ("cancelled", "conflict") or event.get("reviewRequired")):
            continue
        for side in ("start", "end"):
            boundary = instant(event.get(side + "Time"))
            if (boundary and event.get(side + "TimeConfidence") in ("official", "official_rule")
                    and abs(boundary - now) <= NEAR_BOUNDARY):
                games.add(event["gameId"])
    return games


def retry_deadlines(reports, now):
    deadlines = {}
    for report in reports:
        host = report.get("retryHost")
        until = instant(report.get("retryAfterUntil"))
        if not until and report.get("httpStatus") == 429:
            checked = instant(report.get("checkedAt"))
            if checked:
                key = report["gameId"] + "/" + report["sourceId"]
                cadence = BACKOFF_BASE_MINUTES.get(report.get("sourceTier"), 60)
                until = checked + failure_delay(key, max(1, report.get("consecutiveFailures", 1)), cadence)
        if host and until and until > now and until > deadlines.get(host, now):
            deadlines[host] = until
    return deadlines


def failure_delay(source_key, failures, cadence):
    # Stable jitter per source and failure count, including across ephemeral runners.
    seed = hashlib.sha256((source_key + "/" + str(failures)).encode()).digest()
    jitter_seconds = int.from_bytes(seed[:2], "big") % 90
    minutes = cadence * 2 ** min(max(0, failures), 6)
    return min(timedelta(minutes=minutes, seconds=jitter_seconds), MAX_BACKOFF)


def plan(registry, state, events, now, adaptive):
    """Return only games and sources due now, preserving the registry order and source dependencies."""
    accelerated = nearby_games(events, now) if adaptive and EVENT_ACCELERATION_ENABLED else set()
    embargoes = retry_deadlines(state["sources"].values(), now)
    games = []
    for game in registry:
        due = []
        for src in game.get("sources", []):
            key = game["id"] + "/" + src["id"]
            past = state["sources"].get(key, {})
            checked = instant(past.get("checkedAt"))
            explicit = instant(past.get("retryAfterUntil"))
            host = urlsplit(src.get("url") or "").hostname
            if (explicit and explicit > now) or host in embargoes:
                continue
            cadence = BACKOFF_BASE_MINUTES.get(src.get("tier"), 60)
            failures = past.get("consecutiveFailures", 0)
            if checked and failures and (adaptive or past.get("httpStatus") == 429):
                if now < checked + failure_delay(key, failures, cadence):
                    continue
            interval = 15 if game["id"] in accelerated else NORMAL_REFRESH_MINUTES
            if adaptive and checked and not failures:
                # A scheduled run may straddle a boundary by seconds. Use the previous
                # run's UTC cadence slot, and require separation of at least interval-2 min.
                last_slot = int(checked.timestamp()) // (interval * 60)
                this_slot = int(now.timestamp()) // (interval * 60)
                if this_slot <= last_slot or now - checked < timedelta(minutes=min(interval - 2, 90)):
                    continue
            due.append(src)
        # Live-room discovery requires publisher documents verified in this very run.
        has_publisher = any(src.get("type") == "miyoushe" for src in due)
        selected = [src for src in due if src.get("type") != "livestream" or has_publisher]
        if selected:
            games.append(dict(game, sources=selected))
    return games
