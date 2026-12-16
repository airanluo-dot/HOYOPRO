"""Run from the repository root with python3 -m collector.run."""
import argparse
import concurrent.futures
import copy
import gzip
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from itertools import permutations
from pathlib import Path
from urllib.parse import urlsplit

from .broadcast import confirm_ended
from .polling import NORMAL_REFRESH_MINUTES, plan, retry_deadlines
from .editorial import bind_event_art, bind_version_art
from .banner_windows import SHORT_WISH, WARP_TITLE, WISH_TITLE, normalized, reconcile_banners, same_endpoint
from .banner_evidence import reconcile_channel_reports, subjects
from .cn_banner_details import reconcile_shadow_banners
from .compound_notice import poster_event, same_preload_confirmation
from .activity_identity import ACTIVITY_TYPES, activity_title, same_activity_window
from .announcements import merge_announcements
from .version_launch import checked_version, opening_evidence_available, period_versions
from .version_windows import release_number
from .templates import observed_version
from .parser import (PARSER_VERSION, PRIORITY, TZ, instant, news_display_until, parse_document,
                     safe_url, short, stable, status, valid_day)

ROOT = Path(__file__).resolve().parent.parent
STALE_HOURS = 3
RETAIN_DAYS = 180
MAX_ARCHIVE = 4
VERSION = 1
ACTIVITY_DETAILS = ("conditions", "rewards", "reward")


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()


def save_bytes(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix="." + path.name + "-", delete=False) as file:
        file.write(data)
        name = file.name
    os.replace(name, path)


def read_state(path):
    if not path.exists():
        return {"format": 1, "records": {}, "sources": {}}
    data = json.loads(gzip.decompress(path.read_bytes()))
    if data.get("format") != 1 or not isinstance(data.get("records"), dict) or not isinstance(data.get("sources"), dict):
        raise ValueError("Invalid persistence file; previous public snapshot retained")
    return data


def same_source_content(before, after):
    """Source edit timestamps can drift while the article and its evidence are identical."""
    metadata = after.get("metadata") or {}
    fields = {"articleCover","imageSections","bodyLeadImage"}.intersection(metadata).difference(before.get("metadata") or {})
    if (metadata.get("eventType") == "code" and metadata.get("startTime") == before.get("publishedAt")
            and not before.get("metadata", {}).get("startTime")):
        fields.update(("startTime", "startTimePrecision"))
    fields.add("revisedAt")
    def content(row):
        return dict(row, metadata={k:v for k,v in (row.get("metadata") or {}).items() if k not in fields})
    return content(before) == content(after)


def version_reward(event):
    """Only an explicit, bounded official reward can outlive the news listing."""
    return (event.get("eventType") == "reward" and event.get("sourceTier") in ("P0", "P1", "P2")
            and all(event.get(side + "TimePrecision") == "relative" and event.get(side + "TimeConfidence") == "official"
                    and release_number(event.get(side + "Version")) for side in ("start", "end"))
            and not any(event.get(k) for k in ("endTime", "endDate", "cancelled", "reviewRequired", "conflict")))


def ingest(state, game, documents, reports, now):
    by_source = defaultdict(list)
    for doc in documents:
        if doc.get("gameId") == game["id"]:
            by_source[doc.get("sourceId")].append(doc)
    extra_hosts = tuple(filter(None, (urlsplit(game.get("officialUrl") or "").hostname,)))
    verified_sources = set()
    publishers = {s["id"] for s in game.get("sources", []) if s.get("type") == "miyoushe"}
    configs = {s["id"]: s for s in game.get("sources", [])}
    for report in reports:
        source_id = report["sourceId"]
        key = game["id"] + "/" + source_id
        prior = state["sources"].get(key, {})
        seen = set()
        rows = by_source[source_id]
        ok = bool(report.get("ok")) and (bool(rows) or bool(report.get("allowEmpty") and report.get("emptyReason")))
        error = report.get("error")
        config = configs.get(source_id, {})
        partial = bool(report.get("partial") and rows and error and not report.get("ok"))
        if (ok or partial) and config.get("type") == "livestream" and not publishers.intersection(verified_sources):
            partial = False
            ok, error = False, "本轮未获得通过校验的官方账号资料，保留上次直播记录"
        # Origin checks may finish earlier than slower games awaited by the coordinator.
        observed = instant(report.get("checkedAt"))
        checked = observed.astimezone(timezone.utc).isoformat(timespec="seconds") if observed and observed <= instant(now) else now
        if report.get("ok") and not rows and not ok:
            error = "来源返回空结果，保留已核实数据"
        if ok or partial:
            bad = any(not isinstance(r.get("id"), (str, int)) or not r.get("title") or
                      not safe_url(r.get("url"), extra_hosts) for r in rows)
            previous_count = prior.get("lastGoodCount", 0)
            if bad or (rows and previous_count >= 12 and len(rows) < previous_count * 0.35):
                partial = False
                ok, error = False, "返回字段不完整或条目数骤降，保留已核实数据"
        if ok and rows:
            verified_sources.add(source_id)
        if ok or partial:
            for doc in rows:
                uid = stable(game["id"], source_id, doc["id"])
                if uid in seen:
                    continue
                seen.add(uid)
                old = state["records"].get(uid, {})
                digest = hashlib.sha256(canonical(doc)).hexdigest()
                changed = digest != old.get("hash")
                if (changed or old.get("parserVersion") != PARSER_VERSION or
                        old.get("parserBannerName") != game.get("bannerName")):
                    revised = changed and not (old and same_source_content(old["raw"],doc))
                    notice, events = parse_document(doc, checked, extra_hosts, game_name=game.get("name"),
                                                   banner_name=game.get("bannerName"))
                    revisions = old.get("revisions", [])
                    archive = old.get("archive", [])
                    if revised and old:
                        revisions = (revisions + [{"changedAt": checked, "previousHash": old["hash"], "hash": digest,
                                                 "previousTitle": old["raw"]["title"]}])[-20:]
                        archive = (archive + [{"hash": old["hash"], "replacedAt": checked, "raw": old["raw"]}])[-MAX_ARCHIVE:]
                    first = old.get("firstDiscoveredAt", checked)
                    updated = checked if revised else old.get("updatedAt", checked)
                    for entry in ([notice] if notice else []) + events:
                        entry.update(firstDiscoveredAt=first, updatedAt=updated, revisionHistory=revisions)
                    state["records"][uid] = {"raw": doc, "hash": digest, "sourceHash":digest if revised else old.get("sourceHash",old.get("hash",digest)),
                                            "firstDiscoveredAt": first, "updatedAt": updated,
                                            "revisions": revisions, "archive": archive, "parserVersion": PARSER_VERSION,
                                            "parserBannerName":game.get("bannerName"), "announcement": notice, "events": events}
                    if not revised and "posterCode" in old:
                        state["records"][uid]["posterCode"] = old["posterCode"]
                state["records"][uid]["lastVerifiedAt"] = checked
        report = dict(report)
        if not partial:
            report.pop("partial", None)
        if not ok:
            report.pop("retainedCodes", None)
            report.pop("allowEmpty", None)
            report.pop("emptyReason", None)
            if config.get("type") == "livestream":
                rooms = report.get("verifiedRooms", []) if partial else []
                report["verifiedRooms"] = list({r["url"]: r for r in [*prior.get("verifiedRooms", []), *rooms]}.values())[-3:]
        state["sources"][key] = {
            **report, "sourceId": source_id, "gameId": game["id"], "ok": ok, "count": len(seen),
            "checkedAt": checked, "lastSuccessAt": checked if ok else prior.get("lastSuccessAt"),
            "lastGoodCount": len(seen) if ok and seen else prior.get("lastGoodCount", 0),
            "error": None if ok else short(error or "来源暂不可用", 240),
            "consecutiveFailures": 0 if ok else prior.get("consecutiveFailures", 0) + 1,
            "parserVersion": PARSER_VERSION, "refreshIntervalMinutes": NORMAL_REFRESH_MINUTES}
    # A listing page can drop a live event. Preserve it and its verification time.
    # Keep past records bounded after an extended absence, except future deadlines.
    generated = instant(now)
    oldest = generated - timedelta(days=RETAIN_DAYS)
    confirmed = defaultdict(tuple)
    for row in state["records"].values():
        if row["raw"]["gameId"] == game["id"] and (proof := checked_version(row["raw"], row["lastVerifiedAt"], generated)):
            server, number = proof
            confirmed[server] = max(confirmed[server], number)
    for key, row in list(state["records"].items()):
        if row["raw"]["sourceId"] not in verified_sources:
            continue
        if row["raw"]["gameId"] != game["id"] or instant(row["lastVerifiedAt"]) >= oldest:
            continue
        has_future = any((e.get("endTime") or e.get("startTime") or e.get("endDate") or e.get("startDate") or "")[:10] >= now[:10]
                         for e in row["events"])
        # No number of elapsed days proves that the last eligible version has ended.
        if any(version_reward(e) and confirmed[e["server"]] <= release_number(e["endVersion"]) for e in row["events"]):
            continue
        # An official public launch remains a lifecycle fact after it leaves the feed.
        if not has_future and row["raw"].get("metadata", {}).get("lifecycle") != "正式运营":
            del state["records"][key]


def group_identity(e):
    if e.get("publicLaunch") and e.get("startDate"):
        return (e["gameId"], e["server"], "public-launch", e["startDate"])
    if e["eventType"] == "code" and e.get("code") and e.get("version"):
        return (e["gameId"], e["server"], "code", e["version"], e["code"])
    if e["eventType"] == "livestream" and e.get("version"):
        return (e["gameId"], e["server"], "livestream", e["version"])
    if e["eventType"] in ACTIVITY_TYPES:
        return (e["gameId"], e["server"], e["eventType"], activity_title(e))
    title = re.sub(r"^\s*(?:【(?:公告|活动|资讯|补给)】|\[(?:公告|资讯)\])\s*", "", e["title"])
    if e["eventType"] == "banner":
        title = re.sub(r"^「[^」]+」限时上新[：:]", "", title)
    title = re.sub(r"[\s：:，,！!。·丨|“”「」【】《》\[\]]", "", title).casefold()
    return (e["gameId"], e["server"], e["eventType"], title)


def linked(a, b, reprints=None):
    if a.get("publicLaunch") and b.get("publicLaunch") and a.get("startDate") and a["startDate"] == b.get("startDate"):
        return True
    if same_preload_confirmation(a, b):
        return True
    if a["eventType"] == "code" and a.get("version") and a.get("code"):
        return a["version"] == b.get("version") and a["code"] == b.get("code")
    if a["eventType"] == "livestream" and a.get("version") and a["version"] == b.get("version"):
        # Explicitly numbered broadcasts of the same version are separate sessions.
        return re.findall(r"第[一二三四五六七八九十\d]+[期场]|[上下]半场", a["title"]) == re.findall(
            r"第[一二三四五六七八九十\d]+[期场]|[上下]半场", b["title"])
    if a["adapterId"] == b["adapterId"]:
        return False
    if a.get("version") and b.get("version") and a["version"] != b["version"]:
        return False
    if a["eventType"] == "banner":
        # Named wishes and warps have already been reconciled using their featured rosters.
        titles = (normalized(e["title"]) for e in (a, b))
        if any(WISH_TITLE.match(t) or WARP_TITLE.fullmatch(t) or SHORT_WISH.fullmatch(t) for t in titles):
            return False
        if a.get("phase") and b.get("phase") and a["phase"] != b["phase"]:
            return False
        if any(bool(a.get(k)) != bool(b.get(k)) for k in ("bannerSummary", "bannerPreview")):
            return False
        left, right = subjects(a), subjects(b)
        if left and right and left != right:
            return False
        for side in ("start", "end"):
            if all(e.get(side+"Time") or e.get(side+"Date") for e in (a,b)) and not same_endpoint(a,b,side):
                return False
        if a.get("startCondition") and b.get("startCondition") and a["startCondition"] != b["startCondition"]:
            return False
        # Two portals can reprint the complete bulletin while its dates are only in an image.
        first = (a["gameId"], a["sourceId"])
        second = (b["gameId"], b["sourceId"])
        if reprints and reprints.get(first) and reprints[first] == reprints.get(second):
            return True
        # An identical verified window, or an explicitly identified phase, links
        # two notices for the same named pool. Nearby publication dates do not.
        common_start = same_endpoint(a,b,"start") or (a.get("startCondition") and a["startCondition"] == b.get("startCondition"))
        if common_start and same_endpoint(a,b,"end"):
            return True
        if a.get("version") and a["version"] == b.get("version") and a.get("phase") and a["phase"] == b.get("phase"):
            return True
        return (bool(a.get("version") and a["version"] == b.get("version") and left and left == right)
                and a.get("sourceText") == b.get("sourceText") and bool(a.get("sourceText"))
                and (same_endpoint(a,b,"start") or same_endpoint(a,b,"end")
                     or a.get("startAfterDate") and a["startAfterDate"] == b.get("startAfterDate")))
    if same_activity_window(a, b):
        return True
    if a.get("endVersion") or b.get("endVersion"):
        # A reused login headline and nearby publication dates don't identify the same offer.
        return False
    boundary = lambda e: (e["startTime"], e["startDate"], e["endTime"], e["endDate"])
    if any(boundary(a)) and boundary(a) == boundary(b):
        return True
    pa, pb = instant(a.get("publishedAt")), instant(b.get("publishedAt"))
    if a.get("version") and a["version"] == b.get("version") and pa and pb:
        return abs(pa - pb) < timedelta(days=4)
    # Exact official text from different portals is another corroborating anchor.
    return len(a["description"]) >= 35 and a["description"] == b["description"] and pa and pb and abs(pa - pb) < timedelta(days=4)


def source_evidence(event):
    fields = ("sourceUrl", "sourceId", "sourceText", "publishedAt", "lastVerifiedAt", "startTime", "endTime", "startDate", "endDate")
    if event.get("milestoneKind") == "version_launch" and event.get("versionName"):
        fields += ("versionName",)
    fields += tuple(k for k in ACTIVITY_DETAILS if event.get(k))
    return {key: event[key] for key in (*fields, "supplyTableImageUrl", "windowEvidenceUrl", "windowEvidenceText") if key in event}


def add_source(match, e):
    match["additionalSources"].append(source_evidence(e))
    match["lastVerifiedAt"] = max(match["lastVerifiedAt"], e["lastVerifiedAt"])
    match["isStale"] = match["isStale"] and e["isStale"]
    for asset in e.get("editorialAssets", []):
        if asset not in match.setdefault("editorialAssets", []):
            match["editorialAssets"].append(asset)


def merge_version_launch(reports, windows=None):
    # Only an explicitly announced reschedule with known chronology supersedes earlier dates.
    corrections = [e for e in reports if e.get("launchRescheduled") and instant(e["publishedAt"])]
    amendment = max(corrections, key=lambda e: instant(e["publishedAt"]), default=None)
    superseded, current = [], []
    for e in reports:
        earlier = amendment and instant(e["publishedAt"]) and instant(e["publishedAt"]) < instant(amendment["publishedAt"])
        if earlier:
            superseded.append(e)
        else:
            current.append(e)
    # Prefer a source that actually states the selected precision. A confirmation without a
    # clock time can establish availability, but its publication time is never the launch time.
    primary = min(current, key=lambda e: (not bool(e["startTime"]), not bool(e["startDate"]), not bool(e.get("launchRescheduled"))))
    merged = copy.deepcopy(primary)
    version = ".".join(map(str, release_number(primary["version"])))
    names = {e["versionName"] for e in current if e.get("versionName")}
    if not merged.get("versionName") and len(names) == 1:
        merged["versionName"] = next(iter(names))
        merged["title"] = f'{version}版本「{merged["versionName"]}」上线'
    merged["eventId"] = stable(primary["gameId"], primary["server"], "version_launch", version)
    dates = {e["startDate"] or instant(e["startTime"]).astimezone(TZ).date().isoformat()
             for e in current if e["startDate"] or e["startTime"]}
    times = {instant(e["startTime"]) for e in current if e["startTime"]}
    undated_delays = [e for e in current if e.get("launchRescheduled") and not (e["startTime"] or e["startDate"])]
    unresolved_delay = any(not (instant(primary["publishedAt"]) and instant(e["publishedAt"])
                                 and instant(primary["publishedAt"]) > instant(e["publishedAt"])) for e in undated_delays)
    if len(dates) > 1 or len(times) > 1 or (dates and unresolved_delay) or any(e.get("reviewRequired") for e in current):
        merged.update(conflict=True, startTimeConfidence="unverified")
    proofs = [e for e in current if e.get("actualOpenConfirmed")]
    for proof in proofs:
        # Publication is an upper bound for “already open”, never the opening time itself.
        observed = instant(proof["publishedAt"]) or instant(proof["lastVerifiedAt"])
        if observed and (any(t > observed for t in times) or any(d > observed.astimezone(TZ).date().isoformat() for d in dates)):
            merged.update(conflict=True, startTimeConfidence="unverified")
    for e in current:
        if e is not primary:
            add_source(merged, e)
    if amendment:
        for old in superseded:
            merged["revisionHistory"].append(dict(changedAt=amendment["publishedAt"], sourceUrl=amendment["sourceUrl"],
                previousSourceUrl=old["sourceUrl"], previousStartDate=old["startDate"], previousStartTime=old["startTime"], change="rescheduled"))
            # Keep superseded evidence without making the new schedule look freshly verified.
            merged["additionalSources"].append(source_evidence(old))
    if merged.get("conflict"):
        merged.pop("actualOpenConfirmed", None)
        merged.pop("actualOpenSourceUrl", None)
    elif proofs:
        # A later repost must not restart an already expired opening notice.
        proof = min(proofs, key=lambda e: (not bool(e["startTime"]), instant(e["publishedAt"]) or instant(e["firstDiscoveredAt"])))
        merged.update(actualOpenConfirmed=True, actualOpenSourceUrl=proof["sourceUrl"])
        if windows:
            confirm_patch(windows, merged, proof)
    return merged


def confirm_patch(windows, launch, proof):
    """Only the actual launch statement can close the matching version update."""
    # Publication bounds the observation. It never supplies the time players could log in.
    observed = instant(proof["startTime"]) or instant(proof["publishedAt"]) or instant(proof["firstDiscoveredAt"])
    day = valid_day(launch["startDate"]) or observed.astimezone(TZ).date()
    matching = [w for (start, expected), w in windows.items()
                if start <= observed and start.astimezone(TZ).date() <= day <= expected.astimezone(TZ).date()
                and not re.search(r"临时维护|紧急维护", w["title"])
                and not (w.get("conflict") or w["reviewRequired"] or w["cancelled"])]
    if len(matching) != 1:
        return
    window, = matching
    window.update(actualOpenConfirmed=True, actualOpenSourceUrl=proof["sourceUrl"], description=proof["sourceText"], endIsExpected=False,
                  endTime=proof["startTime"], endTimePrecision="unknown", endTimeConfidence="unknown")
    if proof["startTime"]:
        window.update(endTimePrecision=proof["startTimePrecision"], endTimeConfidence=proof["startTimeConfidence"])
    # Expire only the notice at the next daily reset. Rechecking the post must not extend it.
    reset = observed.astimezone(TZ).replace(hour=4, minute=0, second=0, microsecond=0)
    if reset <= observed:
        reset += timedelta(days=1)
    window["openingNoticeUntil"] = int(reset.timestamp() * 1000)


def merge_events(items, raw_documents=()):
    reprints = {}
    for raw in raw_documents:
        body = re.sub(r"\s+", "", normalized(raw.get("text") or ""))
        published = instant(raw.get("publishedAt"))
        if raw.get("sourceTier") in ("P0", "P1", "P2") and published and len(body) >= 80:
            reprints[(raw["gameId"], raw["id"])] = (published.astimezone(TZ).date(), stable(body))
    groups = defaultdict(list)
    launches = defaultdict(list)
    patches = defaultdict(dict)
    aliases = {}
    def source_order(event):
        table = event.get("supplyTableImageUrl")
        verified_table = table and table == event.get("windowEvidenceUrl") and event.get("endTime") and not event.get("conflict")
        direct_code = event["eventType"] == "code" and event.get("startTime")
        return (not bool(direct_code), not bool(event.get("yearEvidenceUrl")), not bool(verified_table),
                event.get("sourceTier") or "P9", event["eventId"])

    for e in sorted(items, key=source_order):
        if e.get("milestoneKind") == "version_launch" and release_number(e.get("version")):
            launches[(e["gameId"], e["server"], release_number(e["version"]))].append(e)
            continue
        if e["eventType"] == "maintenance" and e.get("endIsExpected") and release_number(e.get("version")):
            # The preview and the patch notes may come from the very same adapter.
            windows = patches[e["gameId"], e["server"], release_number(e["version"])]
            slot = instant(e["startTime"]), instant(e["expectedEndTime"])
            if slot in windows:
                match = windows[slot]
                add_source(match, e)
                aliases[e["eventId"]] = match["eventId"]
                match["relatedEvents"].extend(e["relatedEvents"])
            else:
                windows[slot] = e
            continue
        candidates = groups[group_identity(e)]
        match = next((prior for prior in candidates if linked(prior, e, reprints)), None)
        if not match:
            candidates.append(e)
            continue
        add_source(match, e)
        if e["eventType"] in ("version", "preload"):
            aliases[e["eventId"]] = match["eventId"]
        for side in ("start", "end"):
            old = match[side + "Time"] or match[side + "Date"]
            new = e[side + "Time"] or e[side + "Date"]
            if old and new and not same_endpoint(match, e, side):
                match["conflict"] = True
                match[side + "TimeConfidence"] = "unverified"
            elif new and (not old or (match[side + "Date"] and e[side + "Time"] and not match.get("conflict")
                                       and e[side + "TimeConfidence"] in ("official", "official_rule"))):
                for suffix in ("Time", "Date", "TimeConfidence", "TimePrecision"):
                    match[side + suffix] = e[side + suffix]
                match.pop(side + "EvidenceState", None)
                if side == "start" and e.get("milestoneKind") == "broadcast_start":
                    match["milestoneKind"] = e["milestoneKind"]
    merged = [e for candidates in groups.values() for e in candidates]
    for key, reports in launches.items():
        merged.append(merge_version_launch(reports, patches.get(key)))
    for windows in patches.values():
        merged.extend(windows.values())
    for e in merged:
        if e.get("relatedEvents"):
            e["relatedEvents"] = list(dict.fromkeys(aliases.get(i, i) for i in e["relatedEvents"]))
    return merged


def apply_corrections(events):
    """A separate correction needs an unambiguous target and chronology in the same release."""
    for amendment in events:
        name = amendment.get("correctionTarget")
        announced = instant(amendment.get("publishedAt"))
        if not name or not announced or not amendment.get("version"):
            continue
        candidates = [e for e in events if e is not amendment and not e.get("correctionTarget") and
                      e["eventType"] == amendment["eventType"] and e["server"] == amendment["server"] and
                      e.get("milestoneKind") != "version_launch" and
                      e.get("version") == amendment["version"] and
                      name in re.findall(r"[「【]([^」】]{1,65})[」】]", e["title"]) and
                      instant(e.get("publishedAt")) and instant(e["publishedAt"]) < announced]
        if len(candidates) != 1:
            continue
        original = candidates[0]
        if not amendment.get("cancelled") and not (amendment.get("endTime") or amendment.get("endDate")):
            continue
        original["revisionHistory"] = [*original["revisionHistory"], {"changedAt": amendment["publishedAt"],
            "sourceUrl": amendment["sourceUrl"], "previousEndTime": original["endTime"], "previousEndDate": original["endDate"],
            "change": "cancelled" if amendment.get("cancelled") else "deadline"}]
        if amendment.get("cancelled"):
            original["cancelled"] = True
        else:
            for field in ("endTime", "endDate", "endTimePrecision", "endTimeConfidence"):
                original[field] = amendment[field]
        original["additionalSources"].append({k: amendment[k] for k in ("sourceUrl","sourceText","sourceId","publishedAt","lastVerifiedAt")})
        amendment["amendsEventId"] = original["eventId"]
    return [e for e in events if not e.get("amendsEventId")]


def health(reports):
    if not reports:
        return "unconfigured"
    count = sum(bool(r["ok"]) for r in reports)
    if count == len(reports):
        return "ok"
    return "partial" if count or any(r.get("partial") for r in reports) else "error"


def latest(values):
    valid = [x for x in values if instant(x)]
    return max(valid, key=instant) if valid else None


def listed_banner(event, game, now):
    if event["eventType"] != "banner" or event.get("isStale") or "conflict" in (event.get("startEvidenceState"), event.get("endEvidenceState")):
        return False
    phase = event["status"]
    if phase in ("active", "upcoming"):
        return True
    if phase not in ("deadline", "unknown") or not event.get("sourceUrl"):
        return False
    version = release_number(event.get("version"))
    same_server = event.get("server") and event["server"] == game.get("versionServer")
    current = release_number(game.get("currentVersion")) if same_server and not game.get("currentVersionStale") else None
    if version and current and version < current:
        return False
    today = now.astimezone(TZ).date()
    if phase == "deadline" or any(event.get(side + "TimeConfidence") in ("official", "official_rule")
                                   and valid_day(event.get(side + "Date")) == today for side in ("start", "end")):
        return True
    has_roster = any(event.get(key) for key in ("upCharacters", "upEquipment", "upBangboo", "availableCharacters", "availableEquipment",
                                               "availableBangboo", "selectableCharacters", "selectableEquipment", "choicePoolItems"))
    has_rule = event.get("startCondition") and event.get("startTimeConfidence") in ("official", "official_rule")
    if not (has_roster or has_rule):
        return False
    lower_bound = valid_day(event.get("startAfterDate"))
    published = instant(event.get("publishedAt"))
    return bool((version and current) or
                (event.get("bannerAnnounced") and lower_bound and lower_bound >= today) or
                (event.get("bannerFamilyScope") == "open_ended" and event.get("bannerFamilyNote")) or
                (published and published <= now and published.astimezone(TZ).date() >= today - timedelta(days=14)))


def resolve_version_window(event, game, clock, releases=None):
    """An explicit version-only deadline may be known to have passed without an exact end instant."""
    if any(event.get(key) for key in ("cancelled", "conflict", "reviewRequired", "endTime", "endDate")):
        return
    first = release_number(event.get("startVersion"))
    limit = release_number(event.get("endVersion") or event.get("limitedToVersion"))
    current, source = release_number(game.get("currentVersion")), game.get("versionSourceUrl")
    fresh = not game.get("currentVersionStale")
    if first:
        if (event["eventType"] not in ACTIVITY_TYPES or event.get("sourceTier") not in ("P0", "P1", "P2")
                or not event.get("server") or not limit or first > limit):
            return
        if releases is not None:
            current, fresh, source = releases.get(event["server"], (None, False, None))
        elif event["server"] != game.get("versionServer"):
            return
    if not current or not source or not limit:
        return
    if current > limit:
        event.update(endedByRule=True, status="ended", endConditionSourceUrl=source)
    elif not fresh:
        return
    elif first:
        event.update(startConditionMet=current >= first, startConditionServer=event["server"],
                     startConditionSourceUrl=source, versionPeriodUpcoming=current < first,
                     versionPeriodActive=current >= first)
        event["status"] = status(event, clock)
    elif current == limit and status(event, clock) != "upcoming":
        event.update(versionPeriodActive=True, status="active", endConditionSourceUrl=source)


def track_changes(state, now):
    """Track source content transitions independently from verification and publication."""
    signatures = {}
    for key, row in state["records"].items():
        if row["announcement"] or row["events"] or row["raw"].get("metadata", {}).get("kind") == "resource":
            signatures[key] = row.get("sourceHash",row["hash"])
    current_hash = hashlib.sha256(canonical(signatures)).hexdigest()
    previous = state.get("dataHash")
    if previous and current_hash != previous:
        state["lastChangedAt"] = now
    elif not previous:
        state["lastChangedAt"] = latest(row["updatedAt"] for key, row in state["records"].items() if key in signatures)
    state["dataHash"] = current_hash


def materialize(registry, state, now):
    generated = instant(now)
    generated_ms = generated.timestamp() * 1000
    cutoff = generated - timedelta(hours=STALE_HOURS)
    sources = [dict(report, refreshIntervalMinutes=NORMAL_REFRESH_MINUTES) for report in state["sources"].values()]
    source_map = {(s["gameId"], s["sourceId"]): s for s in sources}
    games, details, all_events = [], {}, []
    for game in registry:
        gid = game["id"]
        reports = [s for s in sources if s["gameId"] == gid]
        events, notice_rows, versions, lifecycle_updates, fresh, resources, raw_documents = [], [], [], [], [], [], []
        document_events, cover_documents = {}, []
        for uid, row in state["records"].items():
            raw = row["raw"]
            if raw["gameId"] != gid:
                continue
            verified = row["lastVerifiedAt"]
            source = source_map.get((gid, raw["sourceId"]), {})
            accepted = source.get("ok") or (source.get("partial") and verified == source.get("checkedAt"))
            stale = instant(verified) < cutoff or not accepted
            raw_documents.append(dict(raw, lastVerifiedAt=verified, isStale=stale))
            if not stale:
                fresh.append(raw)
            meta = raw.get("metadata") or {}
            if meta.get("currentVersion"):
                versions.append((meta.get("versionEffectiveAt") or raw.get("publishedAt") or verified, meta, raw["url"], stale, verified))
            if meta.get("lifecycle") and meta.get("lifecycleEvidence"):
                lifecycle_updates.append((meta.get("lifecycleEffectiveAt") or raw.get("publishedAt") or verified, meta, raw["url"], stale))
            display_until = news_display_until(row)
            if row["announcement"]:
                notice = dict(row["announcement"], displayUntil=display_until, lastVerifiedAt=verified, isStale=stale)
                notice_rows.append((notice, raw))
            in_feed = generated_ms <= display_until
            if not in_feed and not any(map(version_reward, row["events"])):
                continue
            if in_feed and meta.get("articleCover") and (instant(raw.get("publishedAt")) or generated) <= generated:
                cover_documents.append(raw)
            if raw.get("metadata", {}).get("kind") == "resource":
                resources.append(dict(raw["metadata"], displayUntil=display_until, title=raw["title"], sourceUrl=raw["url"], lastVerifiedAt=verified, isStale=stale))
            as_of = min(generated, instant(verified))
            from_document = [dict(copy.deepcopy(e), displayUntil=display_until, lastVerifiedAt=verified, isStale=stale) for e in row["events"]
                             if (in_feed or version_reward(e)) and opening_evidence_available(e, as_of)]
            if row.get("posterCode") and (code := poster_event(row)):
                from_document.append(dict(code, displayUntil=display_until, lastVerifiedAt=verified, isStale=stale))
            if raw["id"] in source.get("retainedCodes", ()) and source.get("ok") and instant(source["checkedAt"]) >= cutoff:
                for event in from_document:
                    if event.get("code") and instant(event.get("endTime")) and instant(event["endTime"]) > generated:
                        event["isStale"] = False
            bind_event_art(raw, from_document)
            document_events[uid] = from_document
            events.extend(from_document)
        notices = [n for n in merge_announcements(notice_rows) if generated_ms <= n["displayUntil"]]
        for notice in notices:
            copies = [notice, *notice.get("additionalSources", ())]
            # An illustrated summary can omit the schedule shown in its verified full edition.
            if len(copies) > 1 and notice["eventType"] == "maintenance":
                rows = [e for copy_ in copies for e in document_events[copy_["id"]] if e["eventType"] == "maintenance"]
                timed = [e for e in rows if e.get("endIsExpected")]
                for brief in rows:
                    if (len(timed) == 1 and brief["version"] == timed[0]["version"] and brief["server"] == timed[0]["server"]
                            and not any(brief.get(k) for k in ("startTime", "endTime", "startDate", "endDate",
                                                              "actualOpenConfirmed", "cancelled", "reviewRequired", "conflict"))):
                        add_source(timed[0], brief)
                        events.remove(brief)
            for target, other in permutations(copies, 2):
                bind_event_art(state["records"][other["id"]]["raw"], document_events[target["id"]],
                               mirror_events=document_events[other["id"]])
        notices.sort(key=lambda n: (n.get("publishedAt") or "", n["id"]), reverse=True)
        events = reconcile_banners(events, raw_documents)
        events = merge_events(reconcile_shadow_banners(events), raw_documents)
        events = apply_corrections(reconcile_channel_reports(events))
        bind_version_art(game, events, cover_documents)
        rooms = []
        for report in reports:
            rooms.extend(report.pop("verifiedRooms", []))
            report.pop("retainedCodes", None)
        for event in events:
            if event["eventType"] == "livestream":
                confirm_ended(event, raw_documents, rooms, generated)
            if event["eventType"] in ACTIVITY_TYPES and not (event.get("conflict") or event.get("reviewRequired")):
                for field in ACTIVITY_DETAILS:
                    values = [s[field] for s in event["additionalSources"] if s.get(field)]
                    if not event.get(field) and values and all(v == values[0] for v in values):
                        event[field] = values[0]
            event["status"] = status(event, generated)
        # Only sources with an explicit availability assertion or verified package+patch may promote a version.
        versions = [v for v in versions if instant(v[0]) and instant(v[0]) <= generated]
        versions.sort(key=lambda v: (instant(v[0]), v[2]), reverse=True)
        fresh_versions = [v for v in versions if not v[3]]
        best = fresh_versions[0] if fresh_versions else (versions[0] if versions else None)
        current = best[1] if best else {}
        lifecycle_updates = sorted((v for v in lifecycle_updates if instant(v[0]) and instant(v[0]) <= generated),
                                   key=lambda v: instant(v[0]), reverse=True)
        public = {k: v for k, v in game.items() if k != "sources"}
        public.setdefault("navOrder", len(games) + 1)
        public.setdefault("sourceIds", [r["sourceId"] for r in reports])
        public.setdefault("servers", ["CN"] if any(r["sourceTier"] in ("P0","P1","P2") for r in reports if "sourceTier" in r) else [])
        public.update(health=health(reports), lastVerifiedAt=latest(s.get("lastSuccessAt") for s in reports),
                      currentVersion=current.get("currentVersion"), currentVersionName=current.get("currentVersionName"),
                      versionSourceUrl=best[2] if best else None, currentVersionStale=best[3] if best else False,
                      versionLastVerifiedAt=best[4] if best else None, latestAnnouncement=notices[0] if notices else None)
        observed = observed_version(fresh, generated)
        use_observed = observed and (not current or (best and best[3]))
        if not current and not observed and not fresh:
            saved = [row["raw"] for row in state["records"].values() if row["raw"]["gameId"] == gid]
            observed = observed_version(saved, generated)
            use_observed = bool(observed)
            public["currentVersionStale"] = bool(observed)
        if use_observed:
            _, v, name, article, corroboration = observed
            public.update(currentVersion=v, currentVersionName=name, versionSourceUrl=article,
                          versionAdditionalSources=[corroboration] if corroboration else [],
                          currentVersionStale=not bool(fresh), versionLastVerifiedAt=latest(row["lastVerifiedAt"]
                              for row in state["records"].values() if row["raw"]["url"] == article))
        version_urls = {public.get("versionSourceUrl"), *public.get("versionAdditionalSources", [])}
        version_servers = {(r.get("metadata") or {}).get("server", "CN") for r in raw_documents if r["url"] in version_urls}
        public["versionServer"] = next(iter(version_servers)) if len(version_servers) == 1 else None
        # Preloaded packages and elapsed maintenance are not evidence that players can enter.
        # A verified launch has already happened, even if its source later times out.
        openings = {(e["server"], release_number(e.get("version"))): e["actualOpenSourceUrl"] for e in events
                    if e.get("milestoneKind") == "version_launch" and e.get("actualOpenConfirmed")
                    and e.get("actualOpenSourceUrl") and e["status"] == "ended"}
        if (public["versionServer"] and public.get("versionSourceUrl") and not public["currentVersionStale"]
                and (not use_observed or observed[4])):
            key = public["versionServer"], release_number(public["currentVersion"])
            openings.setdefault(key, public["versionSourceUrl"])
        witness = (public["versionServer"], observed[1], observed[3], observed[4]) if use_observed else None
        releases = period_versions(raw_documents, events, generated, witness)
        # A later beta or reservation notice cannot undo a confirmed public launch.
        live_update = next((entry for entry in lifecycle_updates if entry[1]["lifecycle"] == "正式运营"), None)
        if game["lifecycle"] not in ("正式运营", "停止运营") and lifecycle_updates:
            _, meta, url, stale = live_update or lifecycle_updates[0]
            public.update(lifecycle=meta["lifecycle"], lifecycleSourceUrl=url, lifecycleStale=stale)
        launch_source = public.get("lifecycleSourceUrl") if public["lifecycle"] == "正式运营" else None
        for e in events:
            condition = e.get("startCondition") or ""
            banner_update = re.fullmatch(r"(\d+(?:\.\d+)+)版本更新后", condition) if e["eventType"] == "banner" else None
            if banner_update:
                version = release_number(banner_update[1])
                evidence = openings.get((e["server"], version))
                server_version = release_number(public["currentVersion"]) if e["server"] == public["versionServer"] else None
                if (server_version and server_version > version) or (e.get("version") and release_number(e["version"]) != version):
                    evidence = None
                e["startConditionMet"] = bool(evidence)
                e["startConditionSourceUrl"] = evidence
                if evidence:
                    e["startConditionServer"] = e["server"]
                e["status"] = status(e, generated)
            elif condition == "公测开服后" and launch_source and e["server"] == "CN":
                e.update(startConditionMet=True, startConditionSourceUrl=launch_source, startConditionServer="CN")
                e["status"] = status(e, generated)
            elif not e.get("startVersion") and public.get("currentVersion") and condition == public["currentVersion"] + "版本更新后":
                e["startConditionMet"] = not public.get("currentVersionStale")
                e["startConditionSourceUrl"] = public.get("versionSourceUrl")
                e["status"] = status(e, generated)
            if not banner_update or e["startConditionMet"]:
                resolve_version_window(e, public, generated, releases)
            if version_reward(e) and (e.get("versionPeriodActive") or e.get("versionPeriodUpcoming")):
                # The post still ages out normally. A current version check can sustain its
                # reward after it leaves a healthy rolling feed, without re-dating the post.
                report = source_map.get((gid, e["adapterId"]), {})
                checked = instant(report.get("lastSuccessAt"))
                if report.get("ok") and checked and checked >= cutoff:
                    e["isStale"] = False
                    e.pop("displayUntil", None)
            if (e.get("publicLaunch") and launch_source and e["server"] == "CN" and
                    e.get("startDate") and e["startDate"] <= generated.astimezone(TZ).date().isoformat()):
                e.update(actualOpenConfirmed=True, actualOpenSourceUrl=launch_source)
                e["status"] = status(e, generated)
            if (e.get("publicLaunch") and e["status"] == "upcoming" and not lifecycle_updates
                    and public["lifecycle"] not in ("正式运营", "停止运营")):
                public.update(lifecycle="即将上线", lifecycleSourceUrl=e["sourceUrl"])
        events = [e for e in events if generated_ms <= e.get("displayUntil", generated_ms)]
        events.sort(key=lambda e: (e["priority"], e.get("startTime") or e.get("startDate") or "~", e["eventId"]))
        # Older text-only notices remain available on the game page. Keep the overview small.
        visible = [e for e in events if e["status"] in ("upcoming", "active","deadline", "scheduled_today") or listed_banner(e, public, generated) or
                   (e["status"] in ("unknown", "awaiting_confirmation") and not e["isStale"] and
                    not (e["eventType"] == "livestream" and instant(e["startTime"]) and instant(e["startTime"]) <= generated) and
                    ((e["publishedAt"] or "")[:10] >= (generated-timedelta(days=14)).date().isoformat()
                     or (e["endTime"] or e["endDate"] or "")[:10] >= now[:10]))]
        public["supportedTypes"] = sorted({e["eventType"] for e in events})
        games.append(dict(public, events=visible))
        details[gid] = {"game": public, "events": events, "announcements": notices, "sources": reports, "resourceObservations": resources}
        all_events.extend(events)
    # Group exact moments separately from date-only or approximate boundaries.
    def eligible(e, side):
        return (not e["isStale"] and e["status"] not in ("cancelled", "conflict", "ended", "awaiting_confirmation")
                and e[side + "TimeConfidence"] in ("official", "official_rule"))
    starting = sorted((e for e in all_events if eligible(e, "start") and e["status"] in ("upcoming", "scheduled_today")),
                      key=lambda e: (not bool(e["startTime"]), e["startTime"] or e["startDate"] or "~", e["eventId"]))
    def expiring(e):
        if not eligible(e, "end"):
            return False
        if e["status"] == "upcoming":
            return False
        if e["status"] in ("active","deadline") or e["eventType"] in ("shop", "claim"):
            return (instant(e["endTime"]) and instant(e["endTime"]) > generated) or (e["endDate"] and e["endDate"] >= generated.astimezone(TZ).date().isoformat())
        return False
    ending = sorted((e for e in all_events if expiring(e)),
                    key=lambda e: (not bool(e["endTime"]), e["endTime"] or e["endDate"] or "~", e["eventId"]))
    soon = generated + timedelta(days=30)
    featured = [e for e in all_events if not e["isStale"] and e["priority"] <= 2 and
                (e["status"] == "active" or (e["status"] in ("upcoming", "scheduled_today") and
                 (e["startTime"] or e["startDate"] or "~")[:10] <= soon.astimezone(TZ).date().isoformat()))]
    order = {g["id"]: i for i,g in enumerate(registry)}
    featured.sort(key=lambda e: (e["priority"], e["status"] != "active", e.get("endTime") or e.get("startTime") or "~", order[e["gameId"]], e["eventId"]))
    last = latest(s["lastSuccessAt"] for s in sources)
    digest = stable(now, PARSER_VERSION, canonical(registry), *sorted(row["hash"] for row in state["records"].values()), canonical(sources))
    header = {"schemaVersion": VERSION, "snapshotId": digest, "generatedAt": now, "lastVerifiedAt": last}
    overall = health(reports=sources)
    if any(g["health"] == "unconfigured" for g in games) and overall == "ok":
        overall = "partial"
    files = {}
    def emit(path, obj):
        files[path] = {**header, **obj}
    emit("overview.json", dict(games=games, featured=featured[:12], starting=starting, ending=ending, health=overall))
    emit("games.json", {"games": [d["game"] for d in details.values()]})
    emit("events.json", {"events": all_events})
    emit("status.json", dict(overall=overall,lastAttemptAt=latest(s["checkedAt"] for s in sources), lastChangedAt=state.get("lastChangedAt"), sources=sources, staleAfterHours=STALE_HOURS,
                             games=[{k:g[k] for k in ("health","lastVerifiedAt")} | {"gameId":g["id"]} for g in games]))
    for gid, detail in details.items():
        prefix = "games/" + gid + "/"
        emit(prefix + "index.json", detail)
        events = detail["events"]
        confirmed = [e for e in events if not e["isStale"] and (e["status"] in ("active","upcoming","permanent") or
                     (e["status"] == "deadline" and e["eventType"] in ("claim","shop")))]
        emit(prefix + "banners.json", {"events": [e for e in events if listed_banner(e, detail["game"], generated)]})
        emit(prefix + "events.json", {"events": [e for e in confirmed if e["eventType"] in ("activity","reward","code","web","claim","shop")]})
        emit(prefix + "schedule.json", {"events": [e for e in starting if e["gameId"] == gid]})
        emit(prefix + "cycles.json", {"events": [e for e in confirmed if e["eventType"] == "cycle"]})
        emit(prefix + "announcements.json", {"announcements": detail["announcements"]})
    return files


def validate(files, registry):
    games = files["overview.json"]["games"]
    ids = [game["id"] for game in registry]
    if len(ids) != len(set(ids)) or not all(re.fullmatch(r"[a-z][a-z0-9_-]*", gid) for gid in ids):
        raise ValueError("Invalid registry identifiers")
    if [g["id"] for g in games] != ids:
        raise ValueError("Registry and snapshot disagree")
    expected = {"overview.json", "events.json", "status.json", "games.json"}
    for gid in ids:
        expected.update("games/" + gid + "/" + key + ".json" for key in ("index","events","banners","cycles","schedule","announcements"))
    if not expected.issubset(files) or len({f["snapshotId"] for f in files.values()}) != 1 or any(f["schemaVersion"] != VERSION for f in files.values()):
        raise ValueError("Incomplete or inconsistent snapshot")
    seen = set()
    for e in files["events.json"]["events"]:
        if e["gameId"] not in ids or e["eventId"] in seen or e["eventType"] not in PRIORITY or not e["sourceUrl"] or not e["sourceText"]:
            raise ValueError("Invalid event identity or missing evidence")
        seen.add(e["eventId"])
        for side in ("start","end"):
            stamp, day, p = e[side+"Time"], e[side+"Date"], e[side+"TimePrecision"]
            if ((stamp and (day or not instant(stamp) or p not in ("hour", "minute", "second"))) or
                (day and (not valid_day(day) or p != "day"))):
                raise ValueError("Time precision mismatch: " + e["eventId"])


def publish(files, destination):
    # The entire candidate tree is verified before it can become a Pages artifact.
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix=".prepare-") as tmp:
        staging = Path(tmp) / "new"
        for name, data in files.items():
            save_bytes(staging/name, canonical(data) + b"\n")
        old = Path(tmp) / "old"
        if destination.exists():
            os.replace(destination, old)
        try:
            os.replace(staging, destination)
        except BaseException:
            if old.exists():
                os.replace(old, destination)
            raise


def migrate_records(registry, state, force=False):
    """Reinterpret retained evidence, including notices missing from the current upstream feed."""
    by_id = {g["id"]: g for g in registry}
    migrated = 0
    for row in state["records"].values():
        raw = row["raw"]
        game = by_id[raw["gameId"]]
        if (not force and row.get("parserVersion") == PARSER_VERSION and
                row.get("parserBannerName") == game.get("bannerName")):
            continue
        host = urlsplit(game.get("officialUrl") or "").hostname
        notice, events = parse_document(raw, row["lastVerifiedAt"], (host,) if host else (), game_name=game.get("name"),
                                       banner_name=game.get("bannerName"))
        for entry in ([notice] if notice else []) + events:
            entry.update(firstDiscoveredAt=row["firstDiscoveredAt"], updatedAt=row["updatedAt"], revisionHistory=row["revisions"])
        row.update(announcement=notice, events=events, parserVersion=PARSER_VERSION, parserBannerName=game.get("bannerName"))
        migrated += 1
    return migrated


def reparse(registry, state_dir, output):
    """Reproduce a public snapshot from saved evidence without counting a new network check."""
    path = state_dir / "records.json.gz"
    if not path.is_file():
        raise ValueError("A saved official collection is required")
    state = read_state(path)
    migrate_records(registry, state, force=True)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    track_changes(state, state.get("lastChangedAt") or now)
    files = materialize(registry, state, now)
    validate(files, registry)
    publish(files, output)
    save_bytes(path, gzip.compress(canonical(state), compresslevel=6, mtime=0))


def run(registry, state_dir, output, collect, adaptive=False):
    save_path = state_dir/"records.json.gz"
    state = read_state(save_path)
    started = datetime.now(timezone.utc)
    migrated = migrate_records(registry, state)
    if migrated:
        # A parser change is not a new upstream revision or a successful source check.
        track_changes(state, state.get("lastChangedAt") or started.isoformat(timespec="seconds"))
    limits = retry_deadlines(state["sources"].values(), started)
    if limits:
        from .sources import set_retry_deadlines
        set_retry_deadlines({host: until.isoformat() for host, until in limits.items()})
    # Use merged, corrected events, including source-health verdicts, for acceleration.
    previous = materialize(registry, state, started.isoformat(timespec="seconds")) if adaptive and state["records"] else None
    events = previous["events.json"]["events"] if previous else []
    selected = plan(registry, state, events, started, adaptive)
    if not selected:
        # Restoring into an empty destination can still require a complete offline artifact.
        if migrated or not (output/"overview.json").is_file():
            restored = previous or materialize(registry, state, started.isoformat(timespec="seconds"))
            validate(restored, registry)
            publish(restored, output)
        if migrated:
            save_bytes(save_path, gzip.compress(canonical(state), compresslevel=6, mtime=0))
        print(json.dumps({"attemptedSources": 0, "status": "skipped", "reason": "no sources due"}))
        return None
    # Freeze discovery hints before any worker's result is ingested. The live adapter
    # must still re-check the current publisher and every room it reuses.
    for game in selected:
        for src in game["sources"]:
            if src.get("type") != "livestream":
                continue
            config = next(g for g in registry if g["id"] == game["id"])
            game["_liveBiz"] = next((s["code"] for s in config["sources"] if s.get("code")), None)
            game["_liveFeeds"] = [s["id"] for s in config["sources"] if s.get("type") in ("cms", "notices")]
            game["_verifiedRooms"] = state["sources"].get(game["id"] + "/" + src["id"], {}).get("verifiedRooms", [])
            feeds = {s["id"] for s in config["sources"] if s.get("type") in ("miyoushe", "livestream", "cms", "notices")}
            game["_liveHistory"] = [r["raw"] for r in state["records"].values()
                                    if r["raw"]["gameId"] == game["id"] and r["raw"]["sourceId"] in feeds
                                    and news_display_until(r) >= started.timestamp() * 1000]
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        submitted = [(g,pool.submit(collect,g)) for g in selected]
        for game,future in submitted:
            try:
                documents, reports = future.result()
            except Exception as exc:
                source_ids = [s["id"] for s in game["sources"]]
                documents, reports = [], [{"sourceId": k, "gameId": game["id"],"ok":False,"error":type(exc).__name__} for k in source_ids]
            ingest(state, game, documents, reports, datetime.now(timezone.utc).isoformat(timespec="seconds"))
    from .calendar_ocr import recover_poster_codes
    recover_poster_codes(registry, state, datetime.now(timezone.utc))
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    track_changes(state, now)
    files = materialize(registry, state, now)
    validate(files, registry)
    publish(files, output)
    save_bytes(save_path, gzip.compress(canonical(state), compresslevel=6, mtime=0))
    summary = files["status.json"]
    print(json.dumps({"status":summary["overall"], "snapshot":summary["snapshotId"], "games":len(registry),
                      "documents":len(state["records"]), "events":len(files["events.json"]["events"]),
                      "sourcesOK":sum(s["ok"] for s in summary["sources"]),"sources":len(summary["sources"])}, ensure_ascii=False))
    return summary


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--state-dir", type=Path, default=ROOT/"state")
    cli.add_argument("--output", type=Path, default=ROOT/"public/data/v1")
    cli.add_argument("--registry", type=Path, default=ROOT/"config/games.json")
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--validate-only", action="store_true")
    mode.add_argument("--reparse", action="store_true")
    mode.add_argument("--adaptive", action="store_true", help="poll due sources on scheduled runs")
    mode.add_argument("--manual", action="store_true", help="request all sources outside official rate limits (default)")
    args = cli.parse_args()
    registry = json.loads(args.registry.read_text(encoding="utf-8"))
    if args.validate_only:
        files = {p.relative_to(args.output).as_posix(): json.loads(p.read_bytes()) for p in args.output.rglob("*.json")}
        validate(files, registry)
        print("Validated " + str(len(files)) + " consistent JSON endpoints")
        return
    if args.reparse:
        reparse(registry, args.state_dir, args.output)
        return
    from .sources import collect_game
    result = run(registry, args.state_dir, args.output, collect_game, adaptive=args.adaptive)
    github_output = os.environ.get("GITHUB_OUTPUT")
    if github_output:
        with open(github_output, "a", encoding="utf-8") as output:
            output.write("collected=" + ("true" if result is not None else "false") + "\n")


if __name__ == "__main__":
    main()
