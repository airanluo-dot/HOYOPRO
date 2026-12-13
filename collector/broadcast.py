"""Evidence shared by live-room discovery, code publication and preview schedules."""
import re
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

from .parser import VERSION, code_expiries, instant, safe_url
from .templates import official_opening

NEAR_SHOW = timedelta(days=3)
ROOM_PATH = "/bbs/event/live/"


def version(title):
    match = VERSION.search(title) or re.search(r"(?<![\d.])(\d{1,2}\.\d{1,2}(?:\.\d{1,2})?)(?![\d.])(?=\s*[「“前])", title)
    return match[1] if match else None


def room_id(url):
    if not safe_url(url) or ROOM_PATH not in url:
        return None
    parsed = urlsplit(url)
    if parsed.hostname != "webstatic.mihoyo.com" or not parsed.path.startswith(ROOM_PATH):
        return None
    ids = parse_qs(parsed.query, keep_blank_values=True).get("act_id", [])
    if len(ids) != 1 or not re.fullmatch(r"[A-Za-z0-9_]{4,64}", ids[0]):
        raise ValueError("直播间入口缺少唯一有效的活动编号")
    return ids[0]


def recap(row):
    return bool(re.search(r"(?:节目|直播)(?:回顾|回放)", row["title"]) or
                re.search(r"回顾(?:本次|本期)?(?:前瞻)?(?:特别)?节目", row["text"][:500]))


def demand(posts, now):
    """Only expect a room near an announced show or during an explicit redemption window."""
    pending, expected, expired, redeemable = set(), set(), set(), set()
    for row in posts:
        title, body = row["title"], row["text"]
        pub = instant(row.get("publishedAt"))
        if ("前瞻" not in title and not recap(row)) or not pub or pub > now:
            continue
        number = version(title)
        for (precision, value), _, _ in code_expiries(row, body):
            ended = value < now.date().isoformat() if precision == "day" else instant(value) <= now
            (expired if ended else redeemable).add(number)
        event = dict(row, eventType="livestream")
        official_opening(event, body)
        start = instant(event.get("startTime"))
        if start and start > now:
            pending.add(number)
        elif start and now - start <= NEAR_SHOW and re.search(r"米游社直播|直播间入口|兑换码|礼包码", body):
            expected.add(number)
        elif not start and now - pub < timedelta(days=1) and re.search(
                r"(?:正在直播|现已开播|直播进行中).{0,30}米游社|米游社直播间.{0,30}(?:正在直播|现已开播|直播进行中)", body):
            expected.add(number)
    return (expected - expired - pending) | redeemable, pending


def expiry_for(posts, number, begin):
    candidates = []
    for row in posts:
        pub = instant(row.get("publishedAt"))
        if (not number or not pub or abs(pub - begin) > NEAR_SHOW or ("前瞻" not in row["title"] and not recap(row))
                or version(row["title"]) != number or not safe_url(row.get("url"))):
            continue
        for (precision, value), wording, inferred in code_expiries(row, row["text"]):
            if (value >= begin.date().isoformat() if precision == "day" else instant(value) > begin):
                candidates.append((value, precision, wording, inferred, row["url"]))
    if not candidates:
        return {}
    value, precision, wording, inferred, url = max(candidates, key=lambda c: (len(c[0]), not c[3], c[1] == "second"))
    if any(other != value and other != value[:10] for other, *_ in candidates):
        return {"reviewRequired": True}
    fields = dict(endTimePrecision=precision, evidenceTimeText=wording, expiresEvidenceUrl=url)
    fields["endDate" if precision == "day" else "endTime"] = value
    if inferred:
        fields["calendarYearBasis"] = "依据同期官方前瞻公告的发布日期确定省略的年份。"
    return fields


def confirmed_deadline(code, articles, now):
    """A live entry can disappear while the issuer still confirms the redemption window."""
    deadline = instant(code.get("endTime"))
    if not deadline or deadline <= now or not code.get("version"):
        return False
    return any(row["url"] == code.get("expiresEvidenceUrl") and version(row["title"]) == code["version"]
               and {point[1] for point, _, _ in code_expiries(row, row["text"])} == {code["endTime"]}
               for row in articles)


def confirm_ended(event, documents, rooms, now):
    """Corroborate completion, without manufacturing an end instant from a publication."""
    number, start = event.get("version"), instant(event.get("startTime"))
    if not number or not start or start > now or event.get("endTime") or event.get("endDate"):
        return
    for raw in documents:
        meta = raw.get("metadata") or {}
        pub = instant(raw.get("publishedAt"))
        title = raw["title"]
        if (raw["gameId"] != event["gameId"] or meta.get("server", "CN") != event["server"]
                or raw.get("sourceTier") not in ("P0", "P1", "P2") or ("前瞻" not in title and not recap(raw))
                or version(title) != number or not pub or not start <= pub <= min(now, start + NEAR_SHOW)
                or not safe_url(raw.get("url")) or re.search(r"预告|预热|即将", title)):
            continue
        ended = re.search(r"(?:节目|直播)(?:现已|已经|已)(?:圆满)?结束", raw["text"][:400])
        if ended or recap(raw):
            event.update(endedByRule=True, endCondition=ended[0] if ended else "官方已发布节目回顾或回放",
                         endConditionSourceUrl=raw["url"])
            return
    for room in rooms:
        begin = instant(room.get("begin"))
        if (room.get("ended") and room.get("version") == number and begin and begin <= now and abs(start - begin) < timedelta(days=1)
                and event["server"] == "CN" and safe_url(room.get("url"))):
            event.update(endedByRule=True, endCondition="官方直播间已结束", endConditionSourceUrl=room["url"])
            return
