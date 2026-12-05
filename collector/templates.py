"""Official article templates with multiple independently timed subjects."""
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import date, timedelta

from .parser import DATE_TOKEN, FUZZY, SCHEDULE_SPAN, TZ, WINDOW, instant, put_time, short, stable, time_value


WARP_NAME = r"「[^」\n]{1,70}」"
WARP_STATEMENT = re.compile(rf"(?m)^[●•▌\s]*({WARP_NAME})(角色|光锥)((?:活动|联动)跃迁)期间[，,](?P<prose>[^\n]+)")
WARP_HEADING = re.compile(rf"(?m)^[ \t▌●•]*({WARP_NAME})[ \t]*({WARP_NAME}|角色|光锥)[ \t]*((?:活动|联动)跃迁)[ \t]*$")
WARP_SENTENCE_END = re.compile(r"(?<=[。！？])(?![^「」]*」)")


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


def warp_descriptions(title, body):
    """Read only the named statements under one unambiguous official heading."""
    if WARP_HEADING.fullmatch(title) and not WARP_HEADING.search(body):
        body = title + "\n" + body
    sections = {}
    statements = None
    for line in body.splitlines():
        line = line.strip()
        if not line:
            continue
        heading = WARP_HEADING.fullmatch(line)
        if heading:
            key = heading.groups()
            statements = [] if key not in sections else None
            sections[key] = statements
        elif statements is not None:
            statement = WARP_STATEMENT.fullmatch(line)
            if statement:
                statements.append(statement)
            elif not statements or not (
                line == "活动时间" or re.fullmatch(r"概率提升[\s\-－]*\d+星(?:角色|光锥)", line)
                or SCHEDULE_SPAN.fullmatch(line.removeprefix("活动时间").lstrip(" ：:"))
                or f"「{line}」" in statements[-1]["prose"]
            ):
                # An unrelated heading or paragraph ends this section, even in plain text.
                statements = None

    descriptions = defaultdict(list)
    for (first, second, family), rows in sections.items():
        if not rows:
            continue
        single = second in ("角色", "光锥")
        names = [first] if single else [first, second]
        kinds = [second] if single else ["角色", "光锥"]
        if (sorted(row[1] for row in rows) != sorted(names) or sorted(row[2] for row in rows) != sorted(kinds)
                or any(row[3] != family for row in rows)):
            continue
        sentences = [WARP_SENTENCE_END.split(row["prose"], maxsplit=1)[0] for row in rows]
        for row, sentence in zip(rows, sentences):
            descriptions[row[1] + row[2] + "跃迁"].append(sentence)
        if not single:
            descriptions[first + second + family].append(" ".join(sentences))
    return {name: short(parts[0], 210) for name, parts in descriptions.items() if len(parts) == 1}


def split_warps(e, body):
    """Associate each named warp with its own table or its featured five-star roster."""
    from .parser import CLOCK_TAG, window_fields
    headers = list(WARP_STATEMENT.finditer(body))
    if not headers:
        return []
    def normalized(s):
        return re.sub(r"\s+", "", unicodedata.normalize("NFKC",s)).replace("·","•")
    summaries=[]
    family_note = re.search(r"「([^」\n]+联动跃迁)」(?:为)?长期开放[，,]无关闭时间", body)
    if family_note and normalized(family_note[1] + "说明") != normalized(e["title"]):
        family_note = None
    for line in body[:headers[0].start()].splitlines():
        if "跃迁时间为" not in line or "5星" not in line: continue
        roster,span=line.split("跃迁时间为",1)
        match=SCHEDULE_SPAN.match(CLOCK_TAG.sub(" ",unicodedata.normalize("NFKC",span)).lstrip(" :："))
        if match:
            summaries.append((normalized(roster),window_fields(e,match)))
    out = []
    for i, match in enumerate(headers):
        subject = match[1] + match[2] + "跃迁"
        section = body[match.end():headers[i+1].start() if i+1 < len(headers) else len(body)]
        table = re.search(r"活动时间(.{0,180})", re.sub(r"\s+", " ", section))
        item = dict(e, assets=[], eventId=e["eventId"] + "-" + stable(subject)[:10], title=subject, reviewRequired=False,
                    startTime=None, endTime=None, startDate=None, endDate=None, originalTimeText=None,
                    startTimePrecision="unknown", endTimePrecision="unknown", startTimeConfidence="unknown", endTimeConfidence="unknown",
                    timeRange=None, startCondition=None, upCharacters=[], upEquipment=[], relatedEvents=[])
        item.pop("endEvidenceState",None)
        field = "upCharacters" if match[2] == "角色" else "upEquipment"
        item[field] = re.findall(r"[「“]([^」”]{1,65})[」”]", match["prose"])
        fields=None
        if table:
            window=SCHEDULE_SPAN.search(unicodedata.normalize("NFKC",table[1]))
            if window:
                fields=window_fields(e,window)
        if not fields:
            top=re.search(r"5星"+match[2]+r"「([^」]+)」",match["prose"])
            compatible=[f for roster,f in summaries if f and top and normalized("「"+top[1]+"」") in roster]
            if len(compatible)==1:
                fields=compatible[0]
        if fields:
            item.update(fields)
        else:
            item["endEvidenceState"]="unverified"
        if family_note:
            item["bannerFamilyScope"] = "open_ended"
            item["bannerFamilyNote"] = family_note[0]
        item["sourceText"] = short(match[0] + " " + (item["originalTimeText"] or ""), 400)
        out.append(item)
    if e["gameId"] == "starrail":
        out = group_warps(e, body, out)
        descriptions = warp_descriptions(e["title"], body)
        counts = Counter(item["title"] for item in out)
        for item in out:
            title = item["title"]
            item["description"] = descriptions.get(title, "") if counts[title] == 1 else ""
    return out


def group_warps(parent, body, warps):
    """Keep the role and light cone under their official joint heading and schedule."""
    quoted = r"「[^」\n]{1,70}」"
    headings = re.findall(r"(?m)^[ \t▌●•]*(" + quoted + r")[ \t]*(" + quoted + r")[ \t]*((?:活动|联动)跃迁)[ \t]*$", body)
    by_title = {event["title"]: event for event in warps}
    if len(by_title) != len(warps):
        return warps
    if not headings and len(warps) == 2:
        roles = [title.removesuffix("角色跃迁") for title in by_title if title.endswith("角色跃迁")]
        cones = [title.removesuffix("光锥跃迁") for title in by_title if title.endswith("光锥跃迁")]
        if roles and cones:
            headings = [(roles[0], cones[0], "联动跃迁" if "联动跃迁" in parent["title"] else "活动跃迁")]
    replacements = {}
    window = ("startTime", "startDate", "startCondition", "endTime", "endDate", "endCondition")
    for first, second, suffix in headings:
        character = by_title.get(first + "角色跃迁")
        equipment = by_title.get(second + "光锥跃迁")
        if not character:
            character = by_title.get(second + "角色跃迁")
            equipment = by_title.get(first + "光锥跃迁")
        if not character or not equipment or any(character.get(k) != equipment.get(k) for k in window):
            continue
        if character["title"] in replacements or equipment["title"] in replacements:
            return warps
        title = first + second + suffix
        replacements[character["title"]] = dict(character, title=title, eventId=parent["eventId"] + "-" + stable(title)[:10],
            upEquipment=equipment["upEquipment"], sourceText=short(character["sourceText"] + " " + equipment["sourceText"], 400))
        replacements[equipment["title"]] = None
    return [row for event in warps if (row := replacements.get(event["title"], event)) is not None]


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


def birthday_rerun_sections(parent, body):
    """Separate named birthday reruns, exchange periods and the currency recovery in an official roundup."""
    from .parser import (SCHEDULE_SPAN, _calendar_value, choose_window, short, stable,
                         window_fields)
    if "系列限时复刻" not in parent["title"] or "女神之影" not in body:
        return []
    headers = list(re.finditer(r"(?m)^(?:[一二三四五六七八九十]+、(「[^\n]{2,90})|✨([^\n]{2,60}上架商城))\s*$", body))
    children = []
    def child(kind, title, segment):
        result = dict(parent, eventId=parent["eventId"]+"-"+stable(kind,title)[:10],eventType=kind,
                      title=title,description=short(segment,260),priority=1 if kind=="banner" else 2,assets=[],
                      upCharacters=[],upEquipment=[],relatedEvents=[],reviewRequired=False,
                      startTime=None,endTime=None,startDate=None,endDate=None,startTimeConfidence="unknown",
                      endTimeConfidence="unknown",startTimePrecision="unknown",endTimePrecision="unknown",
                      originalTimeText=None,timeRange=None,availabilityScope="limited")
        for k in ("endEvidenceState","calendarYearBasis","startCondition","permanentContentNote"):
            result.pop(k,None)
        return result
    for i, heading in enumerate(headers):
        name=(heading[1] or heading[2]).strip()
        block=body[heading.end():headers[i+1].start() if i+1<len(headers) else len(body)]
        if "活动时间" in block and "女神之影" in block:
            e=child("banner",name,block)
            choose_window(e,unicodedata.normalize("NFKC",block))
            if e["endTime"] or e["endDate"]:
                e["upCharacters"]=re.findall(r"(?:活动思绪)([^，。\n]{1,45}【[^】]{1,35}】)概率提升",block)
                choices=re.search(r"可选择(?:生日限定思绪)?((?:【[^】]+】[、或和]*)+)概率提升",block)
                if choices:e["choicePoolItems"]=re.findall(r"【([^】]+)】",choices[1])
                e["sourceText"]=e["originalTimeText"];children.append(e)
        elif "兑换" in name or "商城" in name:
            for line in block.splitlines():
                span=unicodedata.normalize("NFKC",line).lstrip(" \t-•")
                window=SCHEDULE_SPAN.match(span)
                if window:
                    detail=span[window.end():].strip(" ,，。")
                    if not detail:continue
                    # Keep the exchanged item or offer as identity; avoid an index that shifts on revision.
                    title=short(name+" · "+detail.split("。")[0],125)
                    e=child("shop" if "兑换" in name else "activity",title,detail)
                    fields=window_fields(e,window)
                    if fields and (fields.get("endTime") or fields.get("endDate")):
                        e.update(fields,sourceText=short(line,400));children.append(e)
                recovery=re.match(r"※?\s*("+DATE_TOKEN+r")[，,]\s*未使用的【([^】]+)】将.{0,100}?回收",span)
                if recovery:
                    point,inferred=_calendar_value(parent,recovery[1],following=True)
                    if point:
                        e=child("activity","【"+recovery[2]+"】回收",line)
                        put_time(e,"start",point)
                        if inferred:e["startTimeConfidence"]="official_rule"; e["calendarYearBasis"]="按此次官方复刻公告日期核实年份。"
                        e.update(milestoneKind="currency_recovery",availabilityScope="milestone",
                                 originalTimeText=recovery[1],sourceText=short(line,350))
                        children.append(e)
    return children if sum(e["eventType"]=="banner" for e in children)>=2 else []


def official_opening(event, body):
    """Subject-specific single milestones, never dates of a different activity in a preview."""
    from .parser import CLOCK_TAG, FOREIGN_ZONE, _calendar_value
    kind = event["eventType"]
    if kind == "livestream":
        subject, actions, marker = r"(?:前瞻(?:特别)?节目|前瞻直播)", r"(?:正式)?(?:开播|播出|直播|开启)", "broadcast_start"
    elif kind == "preload":
        subject, actions, marker = r"(?:版本)?预下载", r"(?:正式)?(?:开启|开放|开始)", "preload_start"
    elif kind == "test" and "资格发放" in event["title"]:
        subject, actions, marker = r"(?:全部)?测试资格", r"(?:起)?(?:陆续)?发放(?:完毕|完成)?", "qualification_issue"
    else:
        return
    for original in body.splitlines()[:12]:
        if FOREIGN_ZONE.search(original):
            continue
        line=CLOCK_TAG.sub(" ",unicodedata.normalize("NFKC",original))
        line=re.sub(r"(?<=\d)\s+(?=[年月日])","",line)
        # A weekday annotates the already-stated date and does not increase its precision.
        line=re.sub(r"[（(](?:本周|本星期|星期|周)[一二三四五六日天][)）]"," ",line)
        match=re.search(subject+r"[，,\s]*(?:将|已)?于\s*("+DATE_TOKEN+r")\s*("+actions+")",line)
        if match:
            completed=kind=="test" and re.search(r"完毕|完成",match[2])
            side="end" if completed else "start"
            if event.get(side+"Time") or event.get(side+"Date"):
                return
            point,inferred=_calendar_value(event,match[1])
            if point:
                put_time(event,side,point)
                if inferred:
                    event[side+"TimeConfidence"]="official_rule"
                    event["calendarYearBasis"]="按发布本场直播、预下载或资格通知的官方公告日期核实年份。"
                event.update(milestoneKind=marker,originalTimeText=match[0],sourceText=short(original,350))
            return
