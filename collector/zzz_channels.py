"""Read publisher-named Signal Search channels, their rosters and their own windows."""
from collections import Counter
import re
import unicodedata

from .parser import DATE_TOKEN, FOREIGN_ZONE, VERSION, _calendar_value, choose_window, short, stable


HEADING = re.compile(r"^[ \t•●▌]*(「[^」\n]{1,60}」(?:调频活动|独家频段|音擎频段|邦布频段))[ \t]*$", re.M)
NAME = r"(?:\[[^\]\n]{1,75}\]|【[^】\n]{1,75}】|「[^」\n]{1,75}」)"
ROSTER = re.compile(r"(?:限定)?[SA]级(?:限定)?(?P<kind>代理人|音擎|邦布)(?P<names>" + NAME + r"(?:[、和与及]\s*" + NAME + r")*)")
FIELDS = {"代理人":"Characters", "音擎":"Equipment", "邦布":"Bangboo"}
PREVIEW = re.compile(r"(?P<kind>代理人|音擎|邦布)(?P<name>" + NAME + r")(?:也)?(?:即将|将)(?:会)?加入[「【]?(?:限时调频|限时频段)[」】]?(?=[，,。！!；;\s~～]|$)")
AFTER = re.compile(r"(?P<day>"+DATE_TOKEN+r")\s*(?:以|之)?后")
RATE_UP = re.compile(r"(?:概率|获取率)[^。！？\n]{0,15}(?:提升|提高|UP)", re.I)
NOTE = re.compile(r"(?:^|\n)[ \t]*(?:※|【[^】\n]*(?:试玩|试镜)[^】\n]*】)")
PERMANENT = re.compile(r"(?:[SA]级)?邦布" + NAME + r"(?:将|现已)?永久加入(?:「[^」]+」)?邦布频段")
WINDOW_LABEL = re.compile(r"(?:调频|活动|频段)(?:活动)?时间|(?:调频|活动|频段)期间\s*[:：【】]|开始时间|结束时间|截止时间")


def permanent_channel_notice(title, body):
    """A roster addition to a permanent channel is news, not a time-limited banner."""
    return bool("上新" in title and PERMANENT.search(body))


def roster(line, prefix):
    result = {}
    for match in ROSTER.finditer(line):
        bucket = result.setdefault(prefix + FIELDS[match["kind"]], [])
        for name in re.findall(NAME, match["names"]):
            if name[1:-1] not in bucket:
                bucket.append(name[1:-1])
    return result


def channel_phase(title):
    phase = re.search(r"[（(](上期|中期|下期)[)）]", title)
    return {"phase":phase[1]} if phase else {}


def official_channels(event, body):
    """Detailed heading, single named notice or compressed multi-channel notice."""
    headers = list(HEADING.finditer(body))
    titled = HEADING.fullmatch(event["title"])
    if not (headers or titled or (event["gameId"] == "zzz" and "限时频段" in event["title"])):
        return []
    common = body[:headers[0].start()] if headers else body
    common = NOTE.split(common, maxsplit=1)[0]
    sections = [(h[1], body[h.end():headers[i+1].start() if i+1<len(headers) else len(body)])
                for i,h in enumerate(headers)] or [(titled[1] if titled else event["title"], common)]
    records = []
    counts = Counter(title for title, _ in sections)
    for title, section in sections:
        # Pity notes, trial-stage rosters and their dates do not describe the named channel.
        section = NOTE.split(section, maxsplit=1)[0]
        members, evidence = {}, []
        for line in section.splitlines():
            if not RATE_UP.search(line) or re.search(r"不会|并非|自定义|常驻频段", line):
                continue
            items = roster(line, "up")
            for key, names in items.items():
                bucket = members.setdefault(key, [])
                bucket.extend(n for n in names if n not in bucket)
            if items:
                evidence.append(line.strip())
        # Parse the local window if the editor supplied one; otherwise read only the common preamble.
        scoped = section if WINDOW_LABEL.search(section) else common
        timing = dict(eventType="banner", publishedAt=event.get("publishedAt"), lastVerifiedAt=event.get("lastVerifiedAt"))
        if not FOREIGN_ZONE.search(scoped) and event["timezone"] == "Asia/Shanghai":
            choose_window(timing, unicodedata.normalize("NFKC", scoped))
        if not members and not ((headers or titled) and timing.get("originalTimeText")):
            continue
        child = dict(event, additionalSources=list(event["additionalSources"]), relatedEvents=list(event["relatedEvents"]))
        for side in ("start","end"):
            child.update({side+"Time":None,side+"Date":None,side+"TimePrecision":"unknown",side+"TimeConfidence":"unknown"})
        for key in ("startCondition","startConditionMet","endCondition","calendarYearBasis","availabilityScope","limitedToVersion"):
            child.pop(key,None)
        child.update(originalTimeText=None,timeRange=None,reviewRequired=False,upCharacters=[],upEquipment=[])
        child.update(timing)
        child.update(members)
        child.update(channel_phase(event["title"]))
        citation = " ".join([title, *evidence])
        if child.get("originalTimeText"):
            citation += " / " + child["originalTimeText"]
        child.update(title=title, sourceText=short(citation, 500), description=short(" ".join(evidence), 210))
        if not headers and not titled:
            child["bannerSummary"] = True
        elif headers:
            identity = stable(title, section) if counts[title] > 1 else stable(title)
            child.update(eventId=event["eventId"]+"-"+identity[:10], assets=[])
        records.append(child)
    return list({record["eventId"]: record for record in records}.values())


def supplementary_channels(raw, game_name):
    """An explicit promise to add a subject is stronger than a reward, trial or equipment recommendation."""
    facts = []
    title, body = raw["title"], raw.get("text") or ""
    versions = set(VERSION.findall(title) or VERSION.findall(body))
    version = versions.pop() if len(versions) == 1 else None
    for sentence in re.split(r"[。！!;；\n]", body[:150000]):
        match = PREVIEW.search(sentence)
        if match and not re.search(r"可能|预计|或将|是否|如果|若|不(?:会|再)|尚未|测试服|[?？]|消息并非属实", sentence):
            mentioned_games = re.findall(r"《([^》]+)》", sentence[:match.start()])
            if mentioned_games and game_name and game_name not in mentioned_games:
                continue
            name = match["name"][1:-1]
            fact = dict(title=name+"将加入限时调频", version=version, bannerAnnounced=True, bannerPreview=True,
                        sourceText=short(sentence,400), **{"available"+FIELDS[match["kind"]]:[name]})
            lead = sentence[:match.start()]
            after = AFTER.search(lead)
            # Only bind a date modifying the appearance, not an adjacent giveaway or trial.
            if after and re.fullmatch(r"[，,\s]*(?:《[^》]+》[xX×\s]*)*(?:联动|限定|[SA]级|全新)*", lead[after.end():]) and not FOREIGN_ZONE.search(sentence):
                point, inferred = _calendar_value(raw, after["day"], following=True)
                if point and point[0] == "day":
                    fact.update(startCondition=after[0], startAfterDate=point[1], originalTimeText=after[0],
                                startTimePrecision="relative", startTimeConfidence="official_rule" if inferred else "official")
                    if inferred:
                        fact["calendarYearBasis"]="依据同期官方公告的发布日期确定月份及日期所属年份。"
            facts.append(fact)
        elif "加入限时频段" in sentence and "内容一览" in title:
            # A phase roundup identifies availability, not separate pool names or featured rates.
            members = roster(sentence, "available")
            if members:
                facts.append(dict(title=title+" · 限时频段", version=version, bannerSummary=True,
                                  sourceText=short(sentence,400), **channel_phase(title), **members))
    return list({(row["title"], row.get("startCondition")): row for row in facts}.values())
