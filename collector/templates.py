"""Official article templates with multiple independently timed subjects."""
import re
import unicodedata
from datetime import date, timedelta

from .parser import DATE_TOKEN, FUZZY, TZ, WINDOW, instant, put_time, short, stable, time_value


def public_launch(e, body):
    """Disambiguate a month/day only in a dated, prospective public-launch statement."""
    segment = e["title"] + "\n" + body[:1300]
    patterns = (r"公测(?:时间)?(?:正式)?定档[：:\s]*(?P<date>" + DATE_TOKEN + ")",
                r"(?P<date>" + DATE_TOKEN + r")[，, !！\s]*(?:全球|全平台)?(?:公测|正式上线|上线)")
    for pattern in patterns:
        match = re.search(pattern, segment)
        if not match:
            continue
        value = time_value(match["date"])
        pub = instant(e.get("publishedAt"))
        if not value and pub:
            published = pub.astimezone(TZ).date()
            value = time_value(match["date"], published.year)
            if value:
                delta = (instant(value[1]).astimezone(TZ).date() if value[0] != "day" else
                         date.fromisoformat(value[1])) - published
                if delta < timedelta(0) or delta > timedelta(days=62):
                    value = None
                else:
                    e["calendarYearBasis"] = "官方定档公告发布于" + published.isoformat() + "，公告所指为随后两个月内的同年日期。"
        if value:
            put_time(e, "start", value)
            if e.get("calendarYearBasis"):
                e["startTimeConfidence"] = "official_rule"
            e["originalTimeText"] = e["sourceText"] = match[0]
            e["publicLaunch"] = True
            return
    match = re.search(r"公测(?:时间)?(?:正式)?定档\s*((?:20\d\d年)(?:[春夏秋冬]季|第?[一二三四]季度))", segment)
    if match:
        e.update(timeRange=match[1], startTimePrecision="range", startTimeConfidence="official", publicLaunch=True,
                 originalTimeText=match[0], sourceText=match[0])


def patch_times(e, body):
    """The patching job and the first moment players can log in are distinct."""
    version = e.get("version")
    if not version:
        return []
    escaped = re.escape(version)
    for expression in (escaped + r"版本结束时间为\s*(" + DATE_TOKEN + ")",
                       escaped + r"版本的持续时间为.{0,40}?(?:-|至|~)\s*(" + DATE_TOKEN + ")"):
        match = re.search(expression, body[:3000])
        if match and time_value(match[1]):
            put_time(e, "end", time_value(match[1]))
            e["originalTimeText"] = e["sourceText"] = match[0]
            break
    maintenance = re.search(r"(?:更新开始时间|版本更新时间|更新时间)[】〓:： \t\n]*(" + DATE_TOKEN +
                            r")(?:\s*[（(]UTC\+8[)）])?.{0,12}?[，,。\s\n]*预计(?:需要|将持续)?\s*(\d{1,2}(?:\.\d)?)\s*(?:个)?小时",
                            body[:12000])
    if not maintenance:
        return []
    start = time_value(maintenance[1])
    if not start or start[0] == "day":
        return []
    child = dict(e, assets=[], eventId=e["eventId"] + "-maintenance", title=version + "版本更新维护", eventType="maintenance",
                 priority=2, startTime=None, endTime=None, startDate=None, endDate=None, timeRange=None,
                 startTimePrecision="unknown", endTimePrecision="unknown", startTimeConfidence="unknown", endTimeConfidence="unknown",
                 relatedEvents=[e["eventId"]], originalTimeText=maintenance[0], sourceText=maintenance[0], actualOpenConfirmed=False)
    put_time(child, "start", start)
    end = instant(start[1]) + timedelta(hours=float(maintenance[2]))
    child.update(endTime=end.isoformat(), endTimePrecision=start[0], endTimeConfidence="official_rule",
                 expectedEndTime=end.isoformat(), endIsExpected=True)
    e["relatedEvents"].append(child["eventId"])
    return [child]


def split_star_rail(e, body):
    pattern = r'(?m)^(「[^」\n]{1,70}」)(角色|光锥)(?:活动|联动)跃迁期间[，,]([^\n]+)'
    headers = list(re.finditer(pattern, body))
    if not headers:
        return []
    out = []
    for i, match in enumerate(headers):
        subject = match[1] + match[2] + "跃迁"
        section = body[match.end():headers[i+1].start() if i+1 < len(headers) else len(body)]
        # Official table near this banner has its own time, different for reruns.
        table = re.search(r"活动时间(.{0,180})", re.sub(r"\s+", " ", section))
        item = dict(e, assets=[], eventId=e["eventId"] + "-" + stable(subject)[:10], title=subject, reviewRequired=False,
                    startTime=None, endTime=None, startDate=None, endDate=None, originalTimeText=None,
                    startTimePrecision="unknown", endTimePrecision="unknown", startTimeConfidence="unknown", endTimeConfidence="unknown",
                    timeRange=None, startCondition=None, upCharacters=[], upEquipment=[], relatedEvents=[])
        field = "upCharacters" if match[2] == "角色" else "upEquipment"
        item[field] = re.findall(r"[「“]([^」”]{1,65})[」”]", match[3])
        if table:
            relative = re.search(r"([\d.]+版本更新后)\s*[-~～至]\s*(" + DATE_TOKEN + ")", table[1])
            exact = WINDOW.search(table[1])
            if relative:
                item.update(startCondition=relative[1], timeRange=relative[1], startTimeConfidence="official",
                            startTimePrecision="relative", originalTimeText=relative[0])
                put_time(item, "end", time_value(relative[2]))
            elif exact:
                put_time(item, "start", time_value(exact[1]))
                put_time(item, "end", time_value(exact[2]))
                item["originalTimeText"] = exact[0]
        item["sourceText"] = short(match[0] + " " + (item["originalTimeText"] or ""), 400)
        out.append(item)
    return out


def observed_version(records, now):
    """Match a patch-notes document to a subsequent operational observation."""
    candidates = []
    for raw in records:
        t, body = raw["title"], raw["text"]
        if not re.search(r"版本(?:「[^」]+」)?(?:版本)?更新(?:说明|公告)$", t):
            continue
        version = re.search(r"(\d+\.\d+)(?:\.\d+)?版本", t)
        if not version or re.search("测试服|Beta|预告", t, re.I):
            continue
        v = version[1]
        quoted = re.search(r"「([^」]{1,60})」", t)
        name = quoted[1] if quoted else None
        v_re = re.escape(v)
        for witness in records:
            if raw["id"] == witness["id"]:
                continue
            w = witness["title"]
            if re.search("已知问题|游戏优化|更新修复与优化", w):
                is_observed = re.search(v_re + r"版本(?:游戏优化|已知问题)", w) or re.search(
                    v_re + r"版本更新后[，,].{1,45}(?:存在|出现)", witness["text"]) or re.search(
                    v_re + r"版本第.{1,4}期.{1,25}(?:结束时间调整为|问题已修复)", witness["text"])
                if is_observed:
                    candidates.append((tuple(map(int, v.split("."))), v, name, raw["url"], witness["url"]))
                    break
        else:
            # Effectively opened, confirmed version-bound channel/event with concrete start.
            # A matching live launcher package and a past P0 update window corroborate only together.
            current_package = any(r.get("metadata",{}).get("resourceType") == "main" and
                                  re.fullmatch(re.escape(v) + r"(?:\.0)?", r.get("metadata",{}).get("resourceVersion","")) for r in records)
            began = re.search(r"(?:更新开始时间|版本更新时间|更新时间)[】〓:： \t\n]*(" + DATE_TOKEN + ")", body[:2500])
            point = time_value(began[1]) if began else None
            if current_package and point and instant(point[1]) and instant(point[1]) < now-timedelta(days=1) and raw["sourceTier"] == "P0":
                candidates.append((tuple(map(int,v.split("."))), v, name, raw["url"], None))
    return max(candidates, key=lambda v: v[0]) if candidates else None


def cycle_entries(notice, body, version):
    """Parse only dated rotations named by the publisher, including single-instance overrides."""
    names = r"深境螺旋|幻想真境剧诗|混沌回忆|虚构叙事|末日幻影|式舆防卫战|危局强袭战"
    lines = [x.strip() for x in body.splitlines() if x.strip()]
    entries = []
    used = set()
    anchor = re.search(r"(?:更新开始时间|版本更新时间|更新时间)[】〓:： \t\n]*(20\d\d)[/年.-]", body[:2600])
    for i, line in enumerate(lines):
        line = line.lstrip("●•◇◆■▶ ")
        period = re.fullmatch("(" + names + r")[•·・：:]([^，。!?！？]{1,38})", line)
        announced = re.search(r"(?:新一|第[一二三四五])期(" + names + r")将于(" + DATE_TOKEN + r")更新", line)
        adjusted = re.search(r"([\d.]+)版本(第[一二三四五]期)「(" + names + r")」结束时间调整为\s*(" + DATE_TOKEN + ")", line)
        start = end = None
        rule = None
        if period and i + 1 < len(lines):
            window = WINDOW.fullmatch(lines[i + 1])
            if window:
                start, end = time_value(window[1]), time_value(window[2])
                if not (start and end):
                    continue
                title, evidence = period[0], line + " " + window[0]
            else:
                continue
        elif announced:
            start = time_value(announced[2])
            if not start and anchor:
                start = time_value(announced[2], int(anchor[1]))
                if start:
                    patch_start = re.search(r"(?:更新开始时间|版本更新时间|更新时间)[】〓:： \t\n]*(" + DATE_TOKEN + ")", body[:2600])
                    fixed = time_value(patch_start[1]) if patch_start else None
                    if not fixed or not 0 <= (date.fromisoformat(start[1][:10]) - date.fromisoformat(fixed[1][:10])).days <= 75:
                        continue
                    rule = "同一篇版本更新说明的完整更新时间确定年份，保留官方公告的日期精度。"
            if not start:
                continue
            title, evidence = announced[1] + " · " + announced[0].split(announced[1], 1)[0] + "更新", announced[0]
        elif adjusted:
            end = time_value(adjusted[4])
            if not end:
                continue
            title, evidence = adjusted[3] + " · " + adjusted[2], adjusted[0]
            version = adjusted[1]
        else:
            continue
        signature = (title, (start or end)[1])
        if signature in used:
            continue
        used.add(signature)
        e = dict(notice, assets=[], eventId=notice["id"] + "-" + stable(title)[:10], eventType="cycle", title=title,
                 description=evidence, sourceText=evidence, originalTimeText=evidence, priority=2, version=version,
                 startTime=None, endTime=None, startDate=None, endDate=None, startTimePrecision="unknown",
                 endTimePrecision="unknown", startTimeConfidence="unknown", endTimeConfidence="unknown", timeRange=None)
        put_time(e, "start", start)
        put_time(e, "end", end)
        if rule:
            e.update(startTimeConfidence="official_rule",calendarYearBasis=rule)
        entries.append(e)
    return entries
