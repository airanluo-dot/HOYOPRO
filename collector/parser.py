"""Conservative Chinese notice parsing. Publication/visibility dates are never event dates."""
import hashlib
import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlsplit

TZ = timezone(timedelta(hours=8))
PARSER_VERSION = "1.4.0"
PRIORITY = {"launch": 0, "test": 0, "version": 0, "banner": 1, "livestream": 1,
            "reward": 1, "code": 1, "activity": 2, "maintenance": 2, "preload": 2,
            "cycle": 2, "claim": 2, "shop": 2, "web": 2, "development": 3}
HOSTS = ("mihoyo.com", "miyoushe.com", "hoyoverse.com", "hoyolab.com", "yuanshen.com",
         "bh3.com", "benghuai.com", "benghuai2.com", "biligame.com", "bilibili.com",
         "weibo.com", "youtube.com", "hoyo.link", "hoyoverse.cn", "hoyocdn.com",
         "mihayo.com", "hylove.com", "varsapura.com", "petitplanet.com", "honkainexus.com")
ASSET_HOSTS = HOSTS + ("hoyolab.com", "biliimg.com", "hdslb.com", "ytimg.com",
                        "sinaimg.cn", "hoyowiki.com", "miyoushe.cn", "hoyocdn.net")
# Only source adapters may nominate an official account/article on shared platforms.
# These helpers additionally constrain every public URL emitted by the pipeline.
def safe_url(value, extra_hosts=(), media=False):
    if not isinstance(value, str) or len(value) > 4000 or re.search(r"[\x00-\x20\\]", value):
        return None
    try:
        url = urlsplit(value)
        host = url.hostname or ""
        if url.scheme != "https" or url.username or url.password or url.port not in (None, 443):
            return None
    except ValueError:
        return None
    hosts = (ASSET_HOSTS if media else HOSTS) + tuple(extra_hosts)
    return value if any(host == h or host.endswith("." + h) for h in hosts if h) else None


def text(value):
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", str(value or "")).strip()


def short(value, length):
    stripped = re.sub(r"\s+", " ", text(value))
    return stripped if len(stripped) <= length else stripped[:length - 1] + "…"


def instant(value):
    if not isinstance(value, str):
        return None
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return stamp if stamp.tzinfo is not None else None
    except ValueError:
        return None


def valid_day(value):
    try:
        return isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) and date.fromisoformat(value)
    except ValueError:
        return None


def stable(*parts):
    return hashlib.sha256("\x1f".join(str(x) for x in parts).encode()).hexdigest()[:24]


TYPES = [
    ("preload", r"预下载|预更新"),
    ("maintenance", r"停服维护|版本更新维护|停机维护|维护公告|维护说明|临时维护"),
    ("livestream", r"前瞻特别节目|前瞻直播|前瞻节目|版本前瞻"),
    ("code", r"兑换码"),
    ("claim", r"奖励领取截止"),
    ("shop", r"活动商店关闭|兑换商店关闭"),
    ("banner", r"活动祈愿|祈愿预告|祈愿[：:]|跃迁活动|限定跃迁|活动跃迁|调频活动|独家频段|音擎频段|精准补给|角色补给|扩充补给|轮替女神之影|限定女神之影|限时频段|联动跃迁说明|【补给】"),
    ("cycle", r"深境螺旋|幻想真境剧诗|混沌回忆|虚构叙事|末日幻影|式舆防卫战|危局强袭战"),
    ("web", r"网页活动|H5活动"),
    ("test", r"测试招募|测试资格|测试定档|测试开服|测试开启|测试公告|开启测试|测试现已开启|测试报名|测试预告|测试[」”](?:现已)?(?:正式)?开启|测试时间"),
    ("launch", r"公测定档|公测开启|公测现已开启|正式上线|公测时间"),
    ("version", r"(?:\d+\.\d+版本(?:「[^」]+」)?(?:版本)?更新(?:说明|公告)|版本更新(?:公告|说明)|\d+\.\d+版本[「“][^」”]+[」”]现已(?:开启|上线))"),
    ("reward", r"免费领取|免费获取|登录即领|登录奖励|签到奖励|登录赠礼|登录福利|自选五星"),
    ("activity", r"活动|限时开启"),
    ("development", r"实机演示|实机展示|首次公开|首曝|预约开启|开启预约|预约现已开启|开发进度|官方首支|首支预告|正式亮相|gameplay demo|first\s+reveal"),
]
EXCLUDED = re.compile(r"招聘|财报|投资者|营业收入|商务合作|创作者激励|同人征集|同人绘画|二创征集|周边预售|抽奖名单|有奖转发|创作征集|转发抽奖|同人作品|社区活动|开奖|有奖活动|攻略合集|话题讨论|阵容推荐|创作赛|限定周边|FES周边|超话|抽奖|线下快闪|线下主题|摄影征集|合影征集|生日祝福|联动商品|礼包码交易")
VERSION = re.compile(r"(?<![\d.])(\d{1,2}\.\d{1,2}(?:\.\d{1,2})?)\s*版本")
DATE_TOKEN = r"(?:(?:20\d\d)[年./-]\s*)?\d{1,2}[月./-]\s*\d{1,2}(?:日|号)?(?:[ \t]*(?:[上下午晚早]+[ \t]*)?\d{1,2}[:：]\d{2}(?:[:：]\d{2})?)?"
DATE_PARTS = re.compile(r"(?:(20\d\d)[年./-]\s*)?(\d{1,2})[月./-]\s*(\d{1,2})(?:日|号)?(?:[ \t]*([上下午晚早]+)?[ \t]*(\d{1,2}):([0-5]\d)(?::([0-5]\d))?)?$")
WINDOW = re.compile(r"(" + DATE_TOKEN + r")[ \t]*(?:~|～|至|到|—+|–| - |-)(?:[ \t]*(?:当日|同日))?[ \t]*(" + DATE_TOKEN + r")(?![\d:])")
FUZZY = re.compile(r"(?:20\d\d年)?(?:[一二三四1-4]季度|第[一二三四1-4]季度|春季|夏季|秋季|冬季|\d{1,2}月(?:上旬|中旬|下旬)?)(?!\d)")
RELATIVE = re.compile(r"(?:本|下|当前|[\d.]+)?版本更新后|维护结束后|版本结束前|下一版本开启时")
WINDOW_LABEL = re.compile(r"(?:活动|祈愿|跃迁|调频|补给|招募|报名|测试|参与|开放|维护|领取|兑换|开启|预下载)(?:开放|持续|有效|参与)?(?:时间|期间|日期)|时间范围")
MILESTONE_LABELS = {"claim": r"奖励领取(?:截止时间|截止|时间|期限)|领奖(?:截止时间|截止|时间)",
                    "shop": r"(?:活动|兑换)?商店(?:关闭时间|关闭|截止时间|兑换时间)"}
OTHER_LABEL = re.compile(r"开奖|任务解锁|邮件发放|发布时间|公告时间|第一阶段|第二阶段|筛选时间|资格通知|招募结果")


def time_value(token, inherited_year=None):
    token = unicodedata.normalize("NFKC", token).strip()
    match = DATE_PARTS.fullmatch(token)
    if not match:
        return None
    y, m, d, period, h, minute, second = match.groups()
    # A notice publication year is not evidence for the event year.
    year = int(y) if y else inherited_year
    if year is None:
        return None
    try:
        dt = date(year, int(m), int(d))
        if h is None:
            return ("day", dt.isoformat())
        hour = int(h)
        if period in ("下午", "晚上", "晚") and hour < 12:
            hour += 12
        if period in ("上午", "早") and hour == 12:
            hour = 0
        when = datetime(year, int(m), int(d), hour, int(minute), int(second or 0), tzinfo=TZ)
        return ("second" if second else "minute", when.isoformat())
    except ValueError:
        return None


def put_time(event, side, parsed):
    if not parsed:
        return
    precision, value = parsed
    field = side + ("Date" if precision == "day" else "Time")
    event[field] = value
    event[side + "TimePrecision"] = precision
    event[side + "TimeConfidence"] = "official"


def labeled_sections(body):
    lines = [line.strip(" \t▽▼◆●▌|") for line in body.splitlines() if line.strip()]
    for i, line in enumerate(lines):
        # Include a following date row only for a standalone heading.
        if len(line) < 40 and i + 1 < len(lines) and not re.search(r"\d", line):
            yield line + " " + lines[i + 1]
        else:
            yield line


def choose_window(e, body):
    # The Genshin table places rarity columns between the 祈愿时间 heading and the window.
    # Scope the search to the start of that table, before footnotes and linked offers.
    if e["eventType"] == "banner" and "祈愿时间" in body:
        table = re.sub(r"\s+", " ", body.split("祈愿时间", 1)[1][:450])
        match = WINDOW.search(table)
        if match and match.start() < 120:
            start, end = time_value(match[1]), time_value(match[2])
            if start and end:
                put_time(e, "start", start)
                put_time(e, "end", end)
                e["originalTimeText"] = match[0]
                return
    body = re.sub(r"[（(](?:服务器时间|UTC\+8)[)）]", "", body)
    windows = []
    relative_windows = []
    for line in labeled_sections(body):
        if len(line) > 650 or OTHER_LABEL.search(line) or any(re.search(p, line) for p in MILESTONE_LABELS.values()):
            continue
        label = WINDOW_LABEL.search(line)
        if not label:
            continue
        span = line[label.end():].lstrip("为：:【】[]〓 \t")
        relation = re.match(r"((?:[0-9.]+)?版本更新后|维护结束后)\s*(?:~|至|到|—+|-)\s*(" + DATE_TOKEN + ")", span)
        if relation and time_value(relation[2]):
            relative_windows.append((relation[1], relation[2], relation[0]))
        matches = list(WINDOW.finditer(span))
        if len(matches) != 1 or matches[0].start() > 15:
            continue
        match = matches[0]
        start = time_value(match[1])
        year = re.match(r"(20\d\d)[年./-]", match[1])
        end = time_value(match[2], int(year[1]) if year else None)
        # A window wrapping a calendar year needs explicit confirmation of that year.
        if start and end and start[1][:10] > end[1][:10] and not re.match(r"20\d\d", match[2]):
            end = None
        windows.append((start, end, match[0]))
    if len(set(windows)) == 1:
        start, end, raw = windows[0]
        put_time(e, "start", start)
        put_time(e, "end", end)
        e["originalTimeText"] = raw
        if not start or not end:
            e["timeRange"] = raw
        return
    if not windows and len(set(relative_windows)) == 1:
        condition, end, evidence = relative_windows[0]
        e.update(startCondition=condition, startTimePrecision="relative", startTimeConfidence="official",
                 timeRange=condition, originalTimeText=evidence)
        put_time(e, "end", time_value(end))
        return
    if windows or relative_windows:
        e["reviewRequired"] = True
        return
    for side, label in (("start", r"开始时间|开启时间|开播时间|直播时间|开服时间|上线时间|重置时间|开放时间"),
                        ("end", r"结束时间|截止时间")):
        values = []
        for line in labeled_sections(body):
            if len(line) > 550 or OTHER_LABEL.search(line) or any(re.search(p, line) for p in MILESTONE_LABELS.values()):
                continue
            m = re.search(label, line)
            if m:
                span = line[m.end():].lstrip("：:【】[] \t")
                found = re.match("(" + DATE_TOKEN + ")", span)
                if found:
                    values.append(found[1])
                elif RELATIVE.match(span) or FUZZY.match(span):
                    raw = (RELATIVE.match(span) or FUZZY.match(span))[0]
                    e["timeRange"] = raw
                    e[side + "TimePrecision"] = "relative" if RELATIVE.match(span) else "range"
                    e["originalTimeText"] = raw
        if len(set(values)) == 1:
            put_time(e, side, time_value(values[0]))
            e["originalTimeText"] = " / ".join(filter(None, (e["originalTimeText"], values[0])))
        elif values:
            e["reviewRequired"] = True


def status(event, now):
    if event.get("cancelled"):
        return "cancelled"
    if event.get("conflict") or event.get("reviewRequired"):
        return "conflict"
    today = now.astimezone(TZ).date().isoformat()
    start, end = instant(event.get("startTime")), instant(event.get("endTime"))
    sd, ed = event.get("startDate"), event.get("endDate")
    if (end and end <= now) or (ed and ed < today):
        if event["eventType"] == "maintenance" and not event.get("actualOpenConfirmed"):
            return "awaiting_confirmation"
        return "ended"
    if (start and start > now) or (sd and sd > today):
        return "upcoming"
    if ed == today or sd == today:
        # A date alone can't establish the exact moment today's boundary was crossed.
        return "unknown"
    if ((start and start <= now) or (sd and sd < today) or event.get("startConditionMet")) and (end or ed):
        return "active"
    return "unknown"


def structured_times(e, metadata):
    if not metadata.get("evidenceTimeText"):
        return
    for side in ("start", "end"):
        stamp = metadata.get(side + "Time")
        day = metadata.get(side + "Date")
        if stamp and instant(stamp):
            precision = metadata.get(side + "TimePrecision", "minute")
            if precision in ("minute", "second"):
                put_time(e, side, (precision, instant(stamp).astimezone(TZ).isoformat()))
        elif day and valid_day(day):
            put_time(e, side, ("day", day))
    e["originalTimeText"] = short(metadata["evidenceTimeText"], 400)


def milestones(main, body):
    for subtype, pattern in MILESTONE_LABELS.items():
        if main["eventType"] == subtype:
            continue
        matches = []
        for line in labeled_sections(body):
            label = re.search(pattern, line)
            if not label:
                continue
            span = line[label.end():].lstrip("为：:【】[]〓 \t")
            window = WINDOW.match(span)
            single = re.match(DATE_TOKEN, span)
            if window:
                first = time_value(window[1])
                year = int(first[1][:4]) if first else None
                point = time_value(window[2], year)
            elif single and (("截止" in label[0]) or ("关闭" in label[0])):
                point = time_value(single[0])
            else:
                continue
            if point:
                matches.append((point, (window or single)[0]))
        if len(set(matches)) != 1:
            continue
        point, raw = matches[0]
        e = dict(main)
        for side in ("start", "end"):
            for suffix in ("Time", "Date"):
                e[side + suffix] = None
            e[side + "TimePrecision"] = e[side + "TimeConfidence"] = "unknown"
        e.update(assets=[],eventId=main["eventId"] + "-" + subtype, eventType=subtype,
                 priority=2, title=main["title"] + (" · 奖励领取截止" if subtype == "claim" else " · 活动商店关闭"),
                 relatedEvents=[main["eventId"]], originalTimeText=raw, sourceText=raw, timeRange=None)
        put_time(e, "end", point)
        main["relatedEvents"].append(e["eventId"])
        yield e


def classify(title):
    return next((kind for kind, pattern in TYPES if re.search(pattern, title, re.I)), None)


def parse_document(raw, now, extra_hosts=()):
    title, body = short(raw.get("title"), 350), text(raw.get("text"))[:150000]
    game_id, source_id = raw["gameId"], raw["sourceId"]
    url = safe_url(raw.get("url"), extra_hosts)
    if not url or not title or EXCLUDED.search(title):
        return None, []
    metadata = raw.get("metadata") or {}
    only_notice = metadata.get("eventType") == "announcement"
    kind = metadata.get("eventType") or classify(title)
    if kind not in PRIORITY:
        kind = None
    if metadata.get("kind") == "resource":
        return None, []
    if not kind and not only_notice and metadata.get("kind") not in ("homepage", "resource"):
        if "活动时间" in body[:800] and not re.search("攻略|社区|小程序|周边|招募作者", title):
            kind = "activity"
    if not kind and (metadata.get("kind") in ("homepage", "resource") or not (only_notice or metadata.get("isProgressNotice") or
                        re.search(r"版本新增|更新修复|已知问题|版本游戏优化|资格发放|规则调整", title))):
        return None, []
    identity = stable(game_id, source_id, raw["id"])
    pub = raw.get("publishedAt")
    if not (instant(pub) or valid_day(pub)):
        pub = None
    assets = [{"url": a, "alt": title} for a in dict.fromkeys(raw.get("images") or []) if safe_url(a, extra_hosts, True)][:6]
    common = dict(gameId=game_id, title=title, description=short(body, 210) or title,
                  sourceUrl=url, sourceId=str(raw["id"]), adapterId=source_id, sourceTier=raw.get("sourceTier"),
                  publishedAt=pub, assets=assets, eventType=kind or "announcement",
                  lastVerifiedAt=now, updatedAt=now, firstDiscoveredAt=now, revisionHistory=[])
    notice = dict(common, id=identity)
    if only_notice:
        return notice, []
    cycle_candidate = re.search(r"更新说明|更新公告|已知问题|优化说明",title) and re.search(r"深境螺旋|幻想真境剧诗|混沌回忆|虚构叙事|末日幻影|式舆防卫战|危局强袭战",body)
    if (not kind and not cycle_candidate) or (kind == "banner" and re.search(r"祈愿预告.{0,8}第.{1,3}期|版本.{0,3}第.{1,3}期.{0,3}祈愿预告|全新内容一览", title)):
        return notice, []
    version_match = VERSION.search(title)
    e = dict(common, eventId=identity, priority=PRIORITY.get(kind, 3), version=metadata.get("version") or (version_match[1] if version_match else None),
             versionName=metadata.get("versionName"), server=metadata.get("server", "CN"), timezone=metadata.get("timezone", "Asia/Shanghai"),
             startTime=None, endTime=None, startDate=None, endDate=None, startTimeConfidence="unknown", endTimeConfidence="unknown",
             startTimePrecision="unknown", endTimePrecision="unknown", originalTimeText=None, timeRange=None, estimationBasis=None,
             isEstimated=False, isStale=False, status="unknown", sourceText=short(body, 350) or title, additionalSources=[],
             relatedEvents=[], parserVersion=PARSER_VERSION, upCharacters=[], upEquipment=[], code=None,
             reviewRequired=False, cancelled=bool(re.search(r"取消(?:公告|通知)|(?:活动|测试)(?:现已|正式)取消", title)))
    if metadata.get("kind") != "resource" and kind in ("activity", "banner", "reward", "code", "web", "claim", "shop", "test", "preload", "cycle", "livestream"):
        primary_text = metadata.get("timeScopeText", body)
        choose_window(e, unicodedata.normalize("NFKC", primary_text))
    structured_times(e, metadata)
    if e["originalTimeText"]:
        e["sourceText"] = e["originalTimeText"]
    if kind == "launch":
        from .templates import public_launch
        public_launch(e, body)
        if metadata.get("yearEvidenceUrl") and safe_url(metadata["yearEvidenceUrl"], extra_hosts):
            e["yearEvidenceUrl"] = metadata["yearEvidenceUrl"]
            e["startTimeConfidence"] = "official"
            e["calendarYearBasis"] = "日期与年份来自同一游戏两条官方定档公告。"
        if metadata.get("eventType") == "launch" and metadata.get("startDate"):
            e["publicLaunch"] = True
    if kind and re.search("延期|延长|取消|调整", title):
        target = re.search(r"[「【]([^」】]{1,65})[」】]", title)
        if target:
            e["correctionTarget"] = target[1]
            fixed = re.search(r"(?:结束|截止)时间(?:拟)?(?:调整为|变更为|延长至|延期至|改为)\s*(" + DATE_TOKEN + ")", body)
            if fixed and time_value(fixed[1]):
                e.update(endTime=None, endDate=None, sourceText=fixed[0], originalTimeText=fixed[0])
                put_time(e, "end", time_value(fixed[1]))
    if kind == "maintenance":
        e["actualOpenConfirmed"] = bool(re.search(r"(?:维护(?:现已|已经)完成|服务器现已开放)", title))
    if kind == "banner":
        for key in ("upCharacters", "upEquipment"):
            e[key] = [short(n, 85) for n in metadata.get(key, []) if isinstance(n, str) and n in title + body]
        for label, key in (("角色", "upCharacters"), ("武器|光锥|音擎", "upEquipment")):
            for line in body.splitlines():
                if not re.search(r"(?:概率.{0,7}提升|概率UP)", line, re.I):
                    continue
                # Attach quoted names only to an explicit rarity + item category.
                for group in re.finditer(r"(?:[四五45]星|[AS]级)(?:" + label + r")[：: \t]*((?:[「“][^」”\n]{1,45}[」”][、，和及\s]*)+)", line):
                    e[key].extend(re.findall(r"[「“]([^」”\n]{1,45})[」”]", group[1]))
            e[key] = list(dict.fromkeys(e[key]))
    if kind == "code":
        codes = list(dict.fromkeys(re.findall(r"(?:兑换码|礼包码)\s*[：:]\s*([A-Z\d]{6,32})(?![A-Z\d])", body)))
        if len(codes) == 1:
            e["code"] = codes[0]
        if metadata.get("code") and metadata["code"] in body:
            codes = [metadata["code"]]
            e["code"] = codes[0]
        e["codes"] = codes
        e["reward"] = short(metadata.get("reward"),180) or None
        e["expiresEvidenceUrl"] = safe_url(metadata.get("expiresEvidenceUrl"), extra_hosts)
    start_boundary = e["startTime"] or e["startDate"]
    end_boundary = e["endTime"] or e["endDate"]
    if start_boundary and end_boundary and (start_boundary[:10] > end_boundary[:10] or
        (e["startTime"] and e["endTime"] and instant(e["startTime"]) > instant(e["endTime"]))):
        e["reviewRequired"] = True
        e["startTimeConfidence"] = e["endTimeConfidence"] = "unverified"
    children = list(milestones(e, body)) if kind in ("activity", "web", "reward") else []
    if cycle_candidate:
        from .templates import cycle_entries
        rotations = cycle_entries(dict(e, id=identity), body, e["version"])
        for rotation in rotations:
            rotation.pop("id", None)
            rotation["relatedEvents"] = [identity] if kind else []
        if not kind:
            return notice, rotations
        children += rotations
    if kind in ("version", "preload", "maintenance"):
        from .templates import patch_times
        children += patch_times(e, body)
    if kind == "development" and "公测定档" in body:
        from .templates import public_launch
        release = dict(e,assets=[],eventType="launch",eventId=e["eventId"] + "-launch",priority=0,
                       title=title.split("》",1)[0] + "》公测" if title.startswith("《") else title)
        public_launch(release, body)
        if release.get("publicLaunch"):
            release["relatedEvents"] = [e["eventId"]]
            children.append(release)
    if kind == "banner" and game_id == "starrail":
        from .templates import split_star_rail
        split = split_star_rail(e, body)
        if split:
            return notice, split
    if kind == "banner":
        # Multiple character/equipment channels in one official ZZZ announcement.
        headers = list(re.finditer(r'(?m)^\s*(「[^」\n]{1,50}」调频活动)\s*$', body))
        if len(headers) > 1:
            banners = []
            for i, heading in enumerate(headers):
                section = body[heading.end():headers[i + 1].start() if i + 1 < len(headers) else len(body)].split("※", 1)[0]
                names = re.findall(r"限定([SA]级)(代理人|音擎)\[([^\]\n]{1,75})\]", section)
                banner = dict(e, assets=[], title=heading[1], eventId=identity + "-" + stable(heading[1])[:10], sourceText=short(heading[1] + section, 360),
                              upCharacters=[n for _, k, n in names if k == "代理人"], upEquipment=[n for _, k, n in names if k == "音擎"])
                banners.append(banner)
            return notice, banners
    if metadata.get("derivedSection"):
        e["assets"] = []
        e["parentSourceId"] = metadata.get("parentSourceId")
        return None, [e, *children]
    return notice, [e, *children]
