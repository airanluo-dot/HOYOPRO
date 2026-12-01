"""Game-specific banner evidence from CN supply, prayer and Shadow of Themis notices."""
import re
from collections import defaultdict

from .parser import (DATE_TOKEN, EXCLUDED, SCHEDULE_SPAN, _calendar_value, _parse_document,
                     instant, put_time, short, stable, window_fields)

GAMES = {"ggz", "honkai3", "tears"}
PRAYER = re.compile(r"^(?:(?:自选)?(?:魔女(?:特别)?|公主|梦想)|全神器超绝|(?:周年)?特别)祈愿[丨|｜]|"
                    r"^祈愿活动[丨|｜]|[丨|｜](?:自选)?(?:角色专属装备|魔法少女|梦想)祈愿开启[！!~～]?$")
CARD = r"[\u3400-\u9fff·]{1,12}(?:SSS|SSR|SR|R)【[^】\n]{1,45}】"
DAILY_SHADOW = re.compile(r"^新增了「([^」\n]{1,55})」(?:[^，。\n]{0,20})女神之影，将于(" + DATE_TOKEN + r")开放(?:[，；。]|$)")
CARD_SHADOW = re.compile(r"^[-－]「([^」]+)」活动女神之影开启，(" + CARD + r")获得概率提升")
OVERVIEW_SHADOW = re.compile(r"^[一二三四五六七八九十]+、(「([^」]+)」活动女神之影限时开放)，活动限定思绪((?:" + CARD + r"[、及和]?)+)获得概率提升")
CHOICE_GROUP = re.compile(r"^自选UP组合装备[①-⑳\d一二三四五六七八九十]+$")
QUOTED = r"「([^」\n]{1,60})」"


def supported(raw):
    meta = raw.get("metadata") or {}
    return (raw.get("gameId") in GAMES and raw.get("sourceTier") in ("P0", "P1", "P2")
            and meta.get("kind") not in ("resource", "homepage")
            and meta.get("timezone", "Asia/Shanghai") == "Asia/Shanghai" and meta.get("server", "CN") == "CN")


def classify_banner(raw, kind, body):
    if not supported(raw):
        return kind
    title = raw["title"]
    if raw["gameId"] == "honkai3" and kind == "banner" and "补给卡" in title:
        # A supply *card* is a currency. Login rewards alone don't open a supply.
        if re.search(r"(?:登录|签到).{0,14}(?:领|可得).{0,15}补给卡", title) and "登录" in body:
            return "reward"
    if raw["gameId"] == "ggz" and PRAYER.search(title) and re.search(r"本期.{0,12}(?:UP|祈愿)|进行.{0,10}祈愿|在.{0,12}祈愿中", body):
        return "banner"
    return kind


def unique(items):
    return list(dict.fromkeys(items))


def phase_event(event, title, label, span, proof):
    fields = window_fields(event, span)
    if not fields or not (fields.get("endTime") and (fields.get("startTime") or fields.get("startCondition"))):
        return None
    result = dict(event, title=title, eventId=event["eventId"] + "-" + stable(label, span[0])[:10],
                  description=short(proof, 210), sourceText=short(proof, 360), upCharacters=[], upEquipment=[],
                  relatedEvents=[], assets=[], additionalSources=[], startTime=None, endTime=None, startDate=None,
                  endDate=None, startTimePrecision="unknown", endTimePrecision="unknown", timeRange=None,
                  startTimeConfidence="unknown", endTimeConfidence="unknown", reviewRequired=False, phase=label)
    for key in ("startCondition", "startConditionMet", "endCondition", "calendarYearBasis", "endEvidenceState"):
        result.pop(key, None)
    result.update(fields)
    return result


def honkai_supply(event, body):
    supply = re.split(r"(?:^|\n)={3,}\s*(?:养成活动|体验关卡|主题活动|商城|其他内容)", body, maxsplit=1)[0]
    if "协同者补给轮替时间如下" in supply:
        dates = supply.split("协同者补给轮替时间如下", 1)[1].split(">>", 1)[0]
        phases = []
        for line in dates.splitlines():
            match = re.fullmatch(r"([^：:\n]{1,40})[：:]\s*(.*)", line.strip())
            span = SCHEDULE_SPAN.fullmatch(match[2]) if match else None
            if not span:
                if line.strip("：: \t"):
                    return [event]
                continue
            label = "第" + str(len(phases) + 1) + "期"
            item = phase_event(event, "协同者补给丨" + match[1] + " · " + label, label, span, line)
            if not item:
                return [event]
            item["upCharacters"] = [match[1]]
            phases.append(item)
        if phases:
            return phases
    # The individual ammo/weapon and stigma item names always follow their explicit types.
    # A list of targets that rotate across multiple supply channels is not a global rate-up.
    if re.search(r"补给轮替分为.{1,3}期", supply):
        return [event]
    for line in supply.splitlines():
        if re.search(r"(?:推荐搭配|推荐装备).{1,130}(?:获取|获得)概率提升", line):
            gear = re.findall(r"(?:武器|神之键|圣痕套装)" + QUOTED + r"|与" + QUOTED + r"圣痕套装", line)
            if gear:
                event["upEquipment"] = unique(a or b for a, b in gear)
        target = re.search(r"保护规则[：:].{0,25}必定获得S级女武神角色卡" + QUOTED, line)
        if target and not event["upCharacters"]:
            event["upCharacters"] = [target[1]]
    return [event]


def list_names(lines):
    names = []
    for line in lines:
        if not line or len(line) > 55 or re.search(r"[：:！!。；;]|^(?:\*|活动|进行|本期|其他|二、|三、|自选UP组合装备)", line):
            break
        names.append(line)
    return names


def ggz_prayer(event, body):
    lines = [s.strip() for s in body.splitlines() if s.strip()]
    groups = []
    for i, line in enumerate(lines):
        if CHOICE_GROUP.fullmatch(line):
            names = list_names(lines[i + 1:])
            if names:
                groups.append(names)
        elif re.fullmatch(r"(?:[一二三四五]、)?本期全神器特别UP装备[:：]", line):
            event["upEquipment"] = unique(list_names(lines[i + 1:]) + event["upEquipment"])
        elif (roles := re.fullmatch(r"(?:[一二三四五]、)?本期UP角色\s+(.{1,100})", line)):
            event["upCharacters"] = unique(name.strip() for name in re.split(r"[&＆、]", roles[1]) if name.strip())
    if groups:
        event["upEquipment"] = []
        event["selectableEquipmentGroups"] = groups
        event["selectableEquipment"] = unique(name for group in groups for name in group)
    # Some older posts put the window directly before the sentence that opens the prayer.
    # A date for exchanging currency, awakening equipment, or unlocking a bonus is separate.
    if not (event.get("startTime") or event.get("endTime")):
        windows = {}
        for line in lines:
            span = SCHEDULE_SPAN.match(line)
            if not span:
                continue
            subject = line[span.end():]
            opens_prayer = re.match(r"期间[，,]?(?:将开启.{0,15}祈愿|全新装备[^。！]{1,80}加入本期.{0,15}祈愿)", subject)
            featured_appearance = ("形象限时UP" in event["title"] and
                                   re.match(r"期间[，,]进行.{0,10}祈愿时，有[0-9.]+%几率会乱入并解锁形象", subject))
            if opens_prayer or featured_appearance:
                fields = window_fields(event, span)
                if fields and fields.get("startTime") and fields.get("endTime"):
                    windows[(fields["startTime"], fields["endTime"])] = fields, line
        if len(windows) == 1:
            fields, line = next(iter(windows.values()))
            event.update(fields, sourceText=short(line, 350))
            event.pop("endEvidenceState", None)
    if not re.search(r"选择当前主题的任意.{1,3}个装备来进行祈愿", body):
        return [event]
    try:
        start = next(i for i in range(len(lines) - 1) if lines[i:i+2] == ["开放时间", "UP装备"]) + 2
    except StopIteration:
        return [event]
    phases = []
    quantity = re.search(r"选择当前主题的任意([一二三四五六七八九]|[1-9]\d?)个装备", body)
    spans = [(i, span) for i in range(start, len(lines)) if (span := SCHEDULE_SPAN.fullmatch(lines[i]))]
    for n, (i, span) in enumerate(spans, 1):
        end = spans[n][0] if n < len(spans) else len(lines)
        names = list_names(lines[i + 1:end])
        label = "第" + str(n) + "期"
        item = phase_event(event, event["title"] + " · " + label, label, span,
                           lines[i] + " 可选装备：" + "、".join(names))
        if not item or not names:
            return [event]
        if quantity:
            number = quantity[1]
            item["selectableEquipmentCount"] = int(number) if number.isdigit() else "一二三四五六七八九".index(number) + 1
        item["selectableEquipment"] = names
        phases.append(item)
    return phases or [event]


def shadow_name(event):
    if event.get("shadowName"):
        return event["shadowName"]
    title = event["title"]
    match = re.match(r"^「([^」]+)」(?:活动限定|生日系列限时复刻|活动女神之影)", title)
    if match:
        return match[1]
    match = re.match(r"^([^丨|]+)[丨|]活动女神之影", title)
    return match[1] if match else None


def tears_cards(event, raw):
    if event["title"] != raw["title"]:
        return
    body = raw["text"].split("✨「泪之痕", 1)[0]
    rates = re.search(r"本次活动女神之影(?:SSS|SSR)?思绪(?:仅)?包含[：:]\s*((?:" + CARD + r"[、及和]?)+)[，,]且概率提升", body)
    if rates:
        event["upCharacters"] = unique(re.findall(CARD, rates[1]))
    themes = re.search(r"复刻女神之影界面自选((?:「[^」\n]+」[、或和]*)+)主题", body)
    if themes:
        event["choicePoolItems"] = re.findall(QUOTED, themes[1])


def shadow_report(raw, name, source_line, now):
    # Use the common parser's URL validation and event shape. A shop window elsewhere in
    # the patch notes cannot be inherited by this banner.
    title = "「" + name + "」活动女神之影"
    meta = {"eventType": "banner", "timeScopeText": ""}
    section = dict(raw, title=title, text=source_line, images=[], metadata=meta)
    _, rows = _parse_document(section, now, (), False)
    if not rows:
        return None
    e = rows[0]
    e.update(eventId=stable(e["eventId"], name, source_line), shadowName=name, sourceText=short(source_line, 450),
             description=short(source_line, 210), shadowReport=True)
    return e


def shadow_reports(raw, now):
    result = []
    body, title = raw["text"], raw["title"]
    for line in body.splitlines():
        line = line.strip()
        daily = DAILY_SHADOW.match(line) if "游戏日常更新公告" in title else None
        summary = OVERVIEW_SHADOW.match(line) if "活动预告" in title else None
        card = CARD_SHADOW.match(line) if re.search(r"[丨|]活动限定[^丨|]{1,30}(?:SSS|SSR)思绪【[^】]+】$", title) else None
        if not daily and not summary and not card:
            continue
        if daily:
            name = daily[1]
        elif summary:
            name = summary[2]
        else:
            name = card[1]
        e = shadow_report(raw, name, line, now)
        if not e:
            continue
        if daily:
            point, inferred = _calendar_value(e, daily[2])
            if not point:
                continue
            put_time(e, "start", point)
            if inferred:
                e["startTimeConfidence"] = "official_rule"
            e["originalTimeText"] = daily[0]
        else:
            e["upCharacters"] = unique(re.findall(CARD, summary[3])) if summary else [card[2]]
            heading = re.search(r"(" + DATE_TOKEN + r")(更新后)，[^。\n]{0,20}活动「" + re.escape(name) + r"」即将开启", body)
            if heading:
                point, inferred = _calendar_value(e, heading[1])
                if point:
                    put_time(e, "start", point)
                    e.update(startCondition=heading[2], originalTimeText=heading[0],
                             startTimeConfidence="official_rule" if inferred else "official")
        if card:
            e["shadowCardPreview"] = True
        result.append(e)
    return result


def refine_banners(raw, notice, events, now):
    if not supported(raw):
        return events
    result = []
    game, body = raw["gameId"], raw.get("text", "")
    for e in events:
        if e["eventType"] != "banner":
            result.append(e)
        elif game == "honkai3":
            from .supply_table import apply_supply_table
            pools = honkai_supply(e, body)
            if len(pools) == 1:
                apply_supply_table(pools[0], raw)
            result.extend(pools)
        elif game == "ggz":
            result.extend(ggz_prayer(e, body))
        else:
            tears_cards(e, raw)
            result.append(e)
    if game == "tears" and not EXCLUDED.search(raw["title"]):
        reports = shadow_reports(raw, now)
        if any(e.get("shadowCardPreview") for e in reports):
            result = [e for e in result if e["eventType"] != "activity" or e["title"] != raw["title"]]
        result.extend(reports)
    return result


def reconcile_tears_banners(events):
    from .banner_windows import absorb
    from copy import deepcopy
    exact = defaultdict(list)
    reports = []
    merged = []
    for event in events:
        if event.get("gameId") != "tears" or event.get("eventType") != "banner":
            merged.append(event)
            continue
        event = deepcopy(event)
        name = shadow_name(event)
        if event.get("shadowReport"):
            reports.append(event)
        else:
            merged.append(event)
            if name and event.get("startTime"):
                exact[(event["server"], name, instant(event["startTime"]))].append(event)
    # Prefer the combined official preview with its complete roster. Individual card
    # previews must identify the same theme AND opening date/update condition.
    reports.sort(key=lambda e: -len(e["upCharacters"]))
    for report in reports:
        start = instant(report.get("startTime"))
        if not start and report.get("startDate") and report.get("startCondition"):
            start = (report["startDate"], report["startCondition"])
        key = report["server"], report["shadowName"], start
        leads = exact[key]
        if key[2] and len(leads) == 1:
            absorb(leads[0], report)
            leads[0]["upCharacters"] = unique(leads[0]["upCharacters"] + report["upCharacters"])
        else:
            merged.append(report)
            if key[2] and not leads:
                leads.append(report)
    for event in reports:
        event.pop("shadowName", None)
        event.pop("shadowReport", None)
        event.pop("shadowCardPreview", None)
    return merged
