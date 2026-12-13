"""A version release is a separate milestone from a patch window or a promotion."""
import re
import unicodedata

from .parser import CLOCK_TAG, DATE_TOKEN, FOREIGN_ZONE, TZ, VERSION, _calendar_value, instant, put_time, short, valid_day
from .version_windows import release_number

SUBJECT = re.compile(r"(?:《(?P<game>[^》\n]{1,60})》\s*)?(?:全新\s*)?[vV]?"
                     r"(?P<version>\d{1,2}\.\d{1,2}(?:\.\d{1,2})?)\s*版本\s*"
                     r"(?:[「“【](?P<name>[^」”】\n]{1,60})[」”】]\s*)?")
ACTION = r"(?:正式)?(?:上线|开服|发布|开启)"
DATE = r"\s*(?P<date>" + DATE_TOKEN + r")\s*"
END = r"(?=\s*[,，。！!;；~～]|\s*$)"
SCHEDULED = re.compile(r"(?P<when>将于|将(?:定)?在|定于|已于|于)?" + DATE + ACTION + END)
RESCHEDULED = re.compile(r"(?:(?:的)?(?:正式)?上线(?:时间|日期)(?:现已|将|现)?(?:调整|变更|更改|延期|推迟)(?:为|至)|"
                         r"(?:将|已|现)?(?:延期|延后|推迟)至)" + DATE + r"(?P<action>" + ACTION + r")?" + END)
DELAYED = re.compile(r"(?:现已|将|已|决定)?(?:延期|暂缓|推迟)(?:正式)?上线" + END)
OPENED = re.compile(r"(?:现已|已经|已)(?:正式)?(?:上线|开服|开启)" + END)
TEST_SERVER = re.compile(r"测试服|测试服务器|测试区服|体验服|内测服|先锋服|Beta", re.I)
RETROSPECTIVE = re.compile(r"回顾|回忆录|版本回忆|历届|历代|历史版本|往期版本|盘点")


def version_launch_statements(title, body, game_name, published):
    """Read a dated release, an explicit delay, or an actual opening for a named version."""
    if ("版本" not in body and "版本" not in title) or RETROSPECTIVE.search(title) or TEST_SERVER.search(title):
        return []
    versions = set(VERSION.findall(title))
    game = unicodedata.normalize("NFKC", game_name or "")
    title_game = re.search(r"《([^》]+)》\s*(?:全新)?[vV]?\d+\.\d+\s*版本", unicodedata.normalize("NFKC", title))
    if title_game and title_game[1] != game:
        return []
    candidates = {}
    observed = instant(published)
    published_day = observed.astimezone(TZ).date().isoformat() if observed else None
    title_subjects = re.findall(r"《([^》]+)》", unicodedata.normalize("NFKC", title))
    sentences = re.findall(r"[^\n。！？!?;；]+[。！？!?;；]?", body[:150000])
    for sentence in [title, *sentences]:
        original = sentence.strip(" \t●•▌◆▶")
        line = re.sub(r"^(?:亲爱的|各位|尊敬的)[^，,：:。！？]{1,16}[，,：:]\s*", "", original)
        if FOREIGN_ZONE.search(line) or TEST_SERVER.search(line) or original.endswith(("？","?")):
            continue
        named_game = game_name and line.startswith(game_name)
        if named_game:
            line = line[len(game_name):].lstrip()
        subject = SUBJECT.match(line)
        if not subject or (subject["game"] and unicodedata.normalize("NFKC", subject["game"]) != game) or (versions and subject["version"] not in versions):
            continue
        if not subject["game"] and not named_game and title_subjects and game not in title_subjects:
            continue
        tail = CLOCK_TAG.sub(" ", unicodedata.normalize("NFKC", line[subject.end():])).lstrip(" ,，")
        revised = RESCHEDULED.match(tail) or DELAYED.match(tail)
        # “版本延期至某日” can extend a version period without rescheduling its launch.
        if revised and revised.re is RESCHEDULED and not revised["action"] and "上线" not in revised[0]:
            continue
        action = revised or SCHEDULED.match(tail) or OPENED.match(tail)
        if not action:
            continue
        record = dict(version=subject["version"], versionName=subject["name"], milestoneKind="version_launch",
                      title=subject["version"]+"版本"+("「"+subject["name"]+"」" if subject["name"] else "")+"上线",
                      sourceText=short(original, 400), originalTimeText=short(original, 400))
        confirmed = action.re is OPENED or action.groupdict().get("when") == "已于"
        token = action.groupdict().get("date")
        if token:
            point, inferred = _calendar_value({"publishedAt": published}, token, following=not confirmed)
            if not point:
                continue
            if confirmed and observed:
                if point[0] == "day" and point[1] > published_day:
                    continue
                if point[0] != "day" and instant(point[1]) > observed:
                    continue
            if not confirmed and published_day and point[1][:10] < published_day:
                continue
            put_time(record, "start", point)
            if inferred:
                record.update(startTimeConfidence="official_rule", calendarYearBasis="按同一篇官方公告的发布日期核实上线日期中省略的年份。")
        if confirmed:
            record["actualOpenConfirmed"] = True
        if revised:
            record["launchRescheduled"] = True
        key = (subject["version"], subject["name"], record.get("startDate"), record.get("startTime"), confirmed, bool(revised))
        candidates[key] = record
    return list(candidates.values())


def opening_evidence_available(event, as_of):
    """An embargoed or future opening needs a source verification at or after its boundary."""
    if event.get("milestoneKind") != "version_launch" or not event.get("actualOpenConfirmed"):
        return True
    day = as_of.astimezone(TZ).date().isoformat()
    for value in (event.get("publishedAt"), event.get("startTime"), event.get("startDate")):
        exact = instant(value)
        if (exact and exact > as_of) or (valid_day(value) and value > day):
            return False
    return True


def checked_version(raw, verified, now):
    """A version statement fetched before it took effect needs another check."""
    meta = raw.get("metadata") or {}
    number = release_number(meta.get("currentVersion"))
    if (not number or raw.get("sourceTier") not in ("P0", "P1", "P2")
            or meta.get("kind") in ("homepage", "resource") or meta.get("derivedSection") or meta.get("resourceType")
            or meta.get("timezone", "Asia/Shanghai") != "Asia/Shanghai" or TEST_SERVER.search(raw["title"])
            or re.search(r"预下载|预更新|前瞻|预告", raw["title"])):
        return None
    effective = instant(meta.get("versionEffectiveAt") or raw.get("publishedAt") or verified)
    if effective and effective <= min(now, instant(verified)):
        return meta.get("server", "CN"), number
    return None


def period_versions(documents, events, now, observed=None):
    """Keep the highest confirmed release per server. Only fresh evidence can show availability."""
    launches = [e for e in events if e.get("milestoneKind") == "version_launch"]
    conflicts = {(e["server"], release_number(e["version"])) for e in launches if e["status"] == "conflict"}
    latest = {}
    fresh = set()

    def record(server, number, url, current):
        if number and (server, number) not in conflicts:
            latest[server] = max(latest.get(server, ()), (number, current, url))

    for raw in documents:
        server = (raw.get("metadata") or {}).get("server", "CN")
        if not raw["isStale"] and raw.get("sourceTier") in ("P0", "P1", "P2"):
            fresh.add((server, raw["url"]))
        if proof := checked_version(raw, raw["lastVerifiedAt"], now):
            record(*proof, raw["url"], not raw["isStale"])
    for e in launches:
        url = e.get("actualOpenSourceUrl")
        if e["status"] == "ended" and e.get("actualOpenConfirmed") and url:
            record(e["server"], release_number(e["version"]), url, (e["server"], url) in fresh)
    if observed:
        server, version, article, corroboration = observed
        # A patch and a downloaded package alone don't establish a playable release.
        if (server, article) in fresh and (server, corroboration) in fresh:
            record(server, release_number(version), article, True)
    return latest
