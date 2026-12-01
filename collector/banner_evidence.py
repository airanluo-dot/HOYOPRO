"""Attach a phase overview or early teaser to the concrete channels that account for it."""
import re
from unicodedata import normalize

from .banner_windows import add_evidence, apply_window, same_endpoint


def subjects(event, *, short_names=False):
    result = set()
    for category in ("Characters", "Equipment", "Bangboo"):
        for prefix in ("up", "available"):
            for value in event.get(prefix + category, []):
                name = normalize("NFKC", value).strip()
                if short_names:
                    # Previews may omit the type annotation included in a detailed rate-up notice.
                    name = re.sub(r"\([^()]*\)\)*$", "", name)
                result.add((category, name))
    return result


def same_window(summary, pool):
    if summary.get("phase") and pool.get("phase") and summary["phase"] != pool["phase"]:
        return False
    if summary.get("startCondition") and pool.get("startCondition") and summary["startCondition"] != pool["startCondition"]:
        return False
    shared_endpoint = False
    for side in ("start", "end"):
        if all(e.get(side + "Time") or e.get(side + "Date") for e in (summary, pool)):
            if not same_endpoint(summary, pool, side):
                return False
            shared_endpoint = True
    return shared_endpoint or bool(summary.get("phase") and summary["phase"] == pool.get("phase"))


def reconcile_channel_reports(events):
    """Only retire a report when every listed subject maps unambiguously to its own pool."""
    named = [e for e in events if e["eventType"] == "banner" and not any(e.get(k) for k in
             ("bannerSummary", "bannerPreview", "conflict", "cancelled", "reviewRequired"))]
    retained = []
    for report in events:
        preview = bool(report.get("bannerPreview"))
        if not (preview or report.get("bannerSummary")) or not report.get("version") or any(
                report.get(k) for k in ("conflict", "cancelled", "reviewRequired")):
            retained.append(report)
            continue
        expected = subjects(report, short_names=preview)
        owners = {subject: [] for subject in expected}
        for pool in named:
            if pool.get("isStale") and not report.get("isStale"):
                continue
            if any(report.get(k) != pool.get(k) for k in ("gameId", "server", "version")):
                continue
            if preview:
                opening = pool.get("startTime") or pool.get("startDate")
                if not (opening and report.get("startAfterDate") and opening[:10] >= report["startAfterDate"]):
                    continue
            elif not same_window(report, pool):
                continue
            for subject in expected.intersection(subjects(pool, short_names=preview)):
                owners[subject].append(pool)
        if not owners or any(len(matches) != 1 for matches in owners.values()):
            retained.append(report)
            continue
        for pool in {matches[0]["eventId"]: matches[0] for matches in owners.values()}.values():
            for source in (report, *report["additionalSources"]):
                add_evidence(pool, source)
            if not preview and report.get("originalTimeText"):
                before = tuple(pool.get(k) for k in ("startTime", "startDate", "startCondition", "endTime", "endDate"))
                apply_window(pool, report)
                if before != tuple(pool.get(k) for k in ("startTime", "startDate", "startCondition", "endTime", "endDate")):
                    if not before[2] and report.get("startCondition") and not (pool.get("startTime") or pool.get("startDate")):
                        pool["startTimeConfidence"] = report["startTimeConfidence"]
                        pool["startTimePrecision"] = report["startTimePrecision"]
                    pool.update(windowEvidenceUrl=report["sourceUrl"], windowEvidenceText=report["originalTimeText"])
    return retained
