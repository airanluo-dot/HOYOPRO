"""Conservative Chinese notice parsing. Publication/visibility dates are never event dates."""
import hashlib
import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlsplit

from .version_windows import DELIMITER, LOGIN_REWARD, LOGIN_SPAN, VERSION_SPAN, release_number, version_fields

TZ = timezone(timedelta(hours=8))
PARSER_VERSION = "1.11.3"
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


def news_display_until(row):
    """Inclusive display deadline based on publication, or first discovery for undated sources."""
    published = row["raw"].get("publishedAt")
    start = instant(published)
    if not start and valid_day(published):
        start = datetime.fromisoformat(published).replace(tzinfo=TZ)
    start = start or instant(row["firstDiscoveredAt"])
    return int((start + timedelta(weeks=9)).timestamp() * 1000)


def stable(*parts):
    return hashlib.sha256("\x1f".join(str(x) for x in parts).encode()).hexdigest()[:24]


TYPES = [
    ("preload", r"预下载|预更新"),
    ("maintenance", r"停服维护|版本更新维护|版本维护通知|停服更新公告|停机维护|维护公告|维护说明|临时维护"),
    ("livestream", r"前瞻特别节目|前瞻直播|前瞻节目|版本前瞻"),
    ("code", r"兑换码"),
    ("claim", r"奖励领取截止"),
    ("shop", r"活动商店关闭|兑换商店关闭"),
    ("banner", r"活动祈愿|集录祈愿|祈愿预告|祈愿[：:]|跃迁活动|限定跃迁|活动跃迁|调频活动|独家频段|音擎频段|精准补给|角色补给|扩充补给|活动女神之影|轮替女神之影|限定女神之影|限时频段|联动跃迁说明|【补给】"),
    ("cycle", r"深境螺旋|幻想真境剧诗|混沌回忆|虚构叙事|末日幻影|式舆防卫战|危局强袭战"),
    ("web", r"网页活动|H5活动"),
    ("test", r"测试招募|测试资格|测试定档|测试开服|测试开启|测试公告|开启测试|测试现已开启|测试报名|测试预告|测试[」”](?:现已)?(?:正式)?开启|测试时间"),
    ("launch", r"公测定档|公测开启|公测现已开启|公测时间|^《[^》]+》(全平台|全球)?正式上线[！!。]?$"),
    ("version", r"(?:\d+\.\d+版本(?:「[^」]+」)?(?:版本)?更新(?:说明|公告)|版本更新(?:公告|说明)|\d+\.\d+版本[「“][^」”]+[」”]现已(?:开启|上线))"),
    ("reward", r"免费领取|免费获取|登录奖励|签到奖励|登录赠礼|登录福利|自选五星|" + LOGIN_REWARD.pattern),
    ("activity", r"活动|限时开启"),
    ("development", r"实机演示|实机展示|首次公开|首曝|预约开启|开启预约|预约现已开启|开发进度|官方首支|首支预告|正式亮相|gameplay demo|first\s+reveal"),
]
EXCLUDED = re.compile(r"招聘|财报|投资者|营业收入|商务合作|创作者激励|同人征集|同人绘画|二创征集|周边预售|抽奖名单|有奖转发|创作征集|转发抽奖|同人作品|社区活动|开奖|有奖活动|攻略合集|话题讨论|阵容推荐|创作赛|限定周边|FES周边|超话|抽奖|线下快闪|线下主题|摄影征集|合影征集|生日祝福|联动商品|礼包码交易")
VERSION = re.compile(r"(?<![\d.])(\d{1,2}\.\d{1,2}(?:\.\d{1,2})?)\s*版本")
GIVEAWAY_PREVIEW = re.compile(
    r"【转发抽奖】\s*((?:《[^》]+》\s*)?(\d{1,2}(?:\.\d{1,2}){1,2})\s*(?:版本|(?=「))\s*"
    r"(?:「[^」]+」\s*)?前瞻(?:特别节目|节目|直播)?预告[！!]?)"
)
PERIOD = r"(?:上午|下午|晚上|中午|早上|凌晨|早|晚)"
HOUR_NUMBER = r"(?:\d{1,2}|[零一二两三四五六七八九十]{1,3})"
DATE_TOKEN = (r"(?:(?:20\d\d)[年./-]\s*)?\d{1,2}[月./-]\s*\d{1,2}(?:日|号)?"
              r"(?:[ \t]*" + PERIOD + r"?[ \t]*(?:\d{1,2}[:：]\d{2}(?:[:：]\d{2})?|"
              + HOUR_NUMBER + r"[时点](?:半|整|\d{1,2}分(?:\d{1,2}秒)?)?))?")
DATE_PARTS = re.compile(r"(?:(20\d\d)[年./-]\s*)?(\d{1,2})[月./-]\s*(\d{1,2})(?:日|号)?(?:[ \t]*(" + PERIOD + r")?[ \t]*(\d{1,2}):([0-5]\d)(?::([0-5]\d))?)?$")
WINDOW = re.compile(r"(" + DATE_TOKEN + r")[ \t]*(?:~|～|至|到|—+|–| - |-)(?:[ \t]*(?:当日|同日))?[ \t]*(" + DATE_TOKEN + r")(?![\d:])")
FUZZY = re.compile(r"(?:20\d\d年)?(?:[一二三四1-4]季度|第[一二三四1-4]季度|春季|夏季|秋季|冬季|\d{1,2}月(?:上旬|中旬|下旬)?)(?!\d)")
RELATIVE = re.compile(r"(?:本|下|当前|[\d.]+)?版本更新后|维护结束后|版本结束前|下一版本开启时")
WINDOW_LABEL = re.compile(r"(?:活动|祈愿|跃迁|调频|补给|招募|报名|测试|参与|开放|维护|领取|兑换|开启|预下载)(?:开放|持续|有效|参与)?(?:时间|期间|日期)|时间范围")
MILESTONE_LABELS = {"claim": r"奖励领取(?:截止时间|截止|时间|期限)|领奖(?:截止时间|截止|时间)",
                    "shop": r"(?:活动|兑换)?商店(?:关闭时间|关闭|截止时间|兑换时间)"}
OTHER_LABEL = re.compile(r"开奖|任务解锁|邮件发放|发布时间|公告时间|第一阶段|第二阶段|筛选时间|资格通知|招募结果")


def time_value(token, inherited_year=None):
    token = unicodedata.normalize("NFKC", token).strip()
    original_precision = None
    words = re.search(r"(" + HOUR_NUMBER + r")[时点](半|整|(\d{1,2})分(?:(\d{1,2})秒)?)?$", token)
    if words:
        num = words[1].replace("两","二")
        if not num.isdigit():
            digits = "零一二三四五六七八九"
            if "十" in num and num.count("十") == 1:
                tens, ones = num.split("十")
                if len(tens)>1 or len(ones)>1: return None
                num = str((digits.index(tens) if tens else 1)*10 + (digits.index(ones) if ones else 0))
            elif len(num)==1 and num in digits:
                num = str(digits.index(num))
            else:
                return None
        minute = 30 if words[2]=="半" else int(words[3] or 0)
        if minute>=60 or (words[4] and int(words[4])>=60): return None
        original_precision = "second" if words[4] else "minute" if words[3] or words[2]=="半" else "hour"
        token = token[:words.start()]+num+":"+str(minute).zfill(2)+( ":"+words[4].zfill(2) if words[4] else "")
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
        if period in ("下午", "晚上", "晚", "中午") and hour < 12:
            hour += 12
        if period in ("上午", "早上", "早", "凌晨") and hour == 12:
            hour = 0
        if hour == 24 and (period or int(minute) or int(second or 0)):
            return None
        if period and not (1 <= int(h) <= 12 or
                           period in ("晚上", "晚") and 18 <= int(h) <= 23 or
                           period == "下午" and 13 <= int(h) <= 18):
            return None
        when = datetime(year, int(m), int(d), 0 if hour == 24 else hour, int(minute), int(second or 0), tzinfo=TZ)
        if hour == 24:
            when += timedelta(days=1)
        return (original_precision or ("second" if second else "minute"), when.isoformat())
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


CONDITION = r"(?:(?:[0-9]+(?:\.[0-9xX]+)+|本|新|当前|下)?版本(?:更新|开启)(?:完成)?后|(?:更新|维护)(?:结束|完成)?后|(?:公测)?开服后|即日起)"
CALENDAR_TOKEN = DATE_TOKEN + r"(?![\d:]|\.\d|\s*版本)"
SCHEDULE_SPAN = re.compile(r"(?:自|从)?\s*(?:(?P<first>" + CALENDAR_TOKEN + r"))?\s*(?P<condition>" + CONDITION
                           + r")?\s*(?:起)?\s*" + DELIMITER + r"\s*(?P<last>" + CALENDAR_TOKEN + r")")
CLOCK_TAG = re.compile(r"[（(](?:服务器时间|北京时间|(?:GMT|UTC)\s*\+0?8(?::00)?|星期[一二三四五六日天]|周[一二三四五六日天])[)）]", re.I)
FOREIGN_ZONE = re.compile(r"(?:UTC|GMT)\s*(?:[−-]\d|\+(?!0?8(?:\D|$))\d)|(?:日本|韩国|美东|太平洋)时间|\b(?:JST|PST|PDT|EST|EDT)\b",re.I)
STRIP_LABEL = " \t:：=【】[]〓▶▌◆■●◇▽▼＊*•>「」★☆⭐"
SIDE_SUBJECT = re.compile(r"邮件|补偿对象|开奖|统计范围|生日祝福|资源包|下载地址|兑换码|商店|兑换所|资格|账号注册|统计数据|任务解锁|登录达标|入选|展示期|投稿|评审|名单|阶段|试玩|问卷")
SCOPE_TIME = re.compile(r"(?:赛事持续期|限时(?:活动|奖励)(?:期间|时间|期)|活动期限|售卖时间|测试招募(?:时间|期间)|抽取概率提升时间|"
                        r"(?:本次|本期|整体|限时)?(?:活动|祈愿|跃迁|调频|补给|招募|报名|测试|参与|开放|维护|领取|兑换|开启|预下载)(?:开放|持续|有效|参与)?(?:时间|期间|日期)|时间范围)")


def _calendar_value(e, token, anchor=None, following=False):
    if not token:
        return None, False
    point = time_value(token)
    if point:
        return point, False
    # Use the year of an explicit boundary, or the local calendar of a contemporaneous
    # official announcement. Never use today's year or the time-of-day of publication.
    pub = instant(e.get("publishedAt"))
    reference = date.fromisoformat(anchor[1][:10]) if anchor else pub.astimezone(TZ).date() if pub else None
    if not reference:
        return None, False
    lower, upper = ((0, 125) if following else (-125, 0)) if anchor else ((-7, 125) if following else (-35, 45))
    candidates = []
    for year in (reference.year - 1, reference.year, reference.year + 1):
        value = time_value(token, year)
        if value and lower <= (date.fromisoformat(value[1][:10]) - reference).days <= upper:
            candidates.append(value)
    return (candidates[0], True) if len(candidates) == 1 else (None, False)


def window_fields(event, match):
    """Normalize one explicitly scoped window; preserve an update condition alongside a date."""
    first, condition, last = match.group("first","condition","last")
    if not first and not condition:
        return None
    explicit_end = time_value(last)
    start, inferred_start = _calendar_value(event, first, explicit_end)
    end, inferred_end = _calendar_value(event, last, start, following=True)
    result = {"originalTimeText": match[0].strip()}
    for side, point, inferred in (("start",start,inferred_start),("end",end,inferred_end)):
        if point:
            put_time(result,side,point)
            if inferred:
                result[side+"TimeConfidence"]="official_rule"
                result["calendarYearBasis"]="年份依据同一活动窗口的完整日期或该官方公告的北京时间发布日期，月份、日期和时刻均取自窗口原文。"
    if condition:
        result["startCondition"]=condition
        result["timeRange"]=condition
        if condition == "即日起" and instant(event.get("publishedAt")) and instant(event.get("lastVerifiedAt")):
            result["startConditionMet"] = instant(event["publishedAt"]) <= instant(event["lastVerifiedAt"])
        if not start:
            result.update(startTimePrecision="relative",startTimeConfidence="official")
        version = VERSION.match(condition)
        if version and not event.get("version"):
            result["version"]=version[1]
    if not start and not end:
        result["timeRange"]=match[0].strip()
    return result


def _scope_rows(body, *, reward=False):
    lines=[line.strip() for line in body.splitlines() if line.strip()]
    for i,line in enumerate(lines):
        if len(line)>700:
            continue
        label=SCOPE_TIME.search(line)
        if not label or OTHER_LABEL.search(line[:label.start()]):
            continue
        prefix=line[:label.start()].strip(STRIP_LABEL)
        heading = line[:label.end()]
        if reward:
            previous = lines[i-1].strip(STRIP_LABEL) if i else ""
            if (re.search(r"祈愿|跃迁|调频|补给时间|概率提升|卡池|招募|预下载", heading) or
                    re.fullmatch(r"[^。!?！？，,]{0,45}(?:祈愿|跃迁|调频|卡池)(?:活动)?", previous)):
                continue
        if SIDE_SUBJECT.search(prefix):
            continue
        if reward and heading.endswith("奖励领取时间"):
            prefix = ""
        elif any(re.search(p, heading) for p in MILESTONE_LABELS.values()):
            continue
        span=line[label.end():].lstrip(STRIP_LABEL).removeprefix("为").lstrip(STRIP_LABEL)
        # Join only adjacent rows directly under an actual time heading, including a
        # standalone separator. Other section headings and explanatory prose end it.
        if not span and i+1<len(lines):
            span=lines[i+1].strip(STRIP_LABEL)
            if i+2<len(lines) and re.fullmatch(DELIMITER,lines[i+2]) and i+3<len(lines):
                span += " " + lines[i+2] + " " + lines[i+3]
        rank=0 if not prefix else 1
        yield rank,span


def _select_point(e, side, candidates):
    unique={point for point,raw,inferred in candidates if point}
    if len(unique)==1:
        point,raw,inferred=next(c for c in candidates if c[0])
        put_time(e,side,point)
        if inferred:
            e[side+"TimeConfidence"]="official_rule"
            e["calendarYearBasis"]="依据该官方公告的同期发布日期确定公告省略的年份。"
        e["originalTimeText"]=" / ".join(dict.fromkeys(filter(None,(e.get("originalTimeText"),raw))))
    elif unique:
        e["reviewRequired"]=True


def _single_boundaries(e, body):
    starts=[];ends=[]
    start_label=r"(?:活动|测试|招募|报名)?(?:开始|开启|开播|直播|开服|上线|重置|开放)(?:时间|日期)"
    end_label=r"(?:(?:本次|本期)?(?:活动|测试|招募|报名|祈愿)?(?:结束|截止|截至)(?:时间|日期)?|有效期(?:截止至|截至|至)|限时奖励(?:截止时间|截止至|截至))"
    for line in labeled_sections(body):
        if len(line)>500 or FOREIGN_ZONE.search(line) or OTHER_LABEL.search(line):
            continue
        for side, label, array in (("start",start_label,starts),("end",end_label,ends)):
            for m in re.finditer(label,line):
                prefix=line[:m.start()].strip(STRIP_LABEL)
                if SIDE_SUBJECT.search(prefix):
                    continue
                if e["eventType"] not in ("shop","claim") and any(re.search(p,line[:m.end()]) for p in MILESTONE_LABELS.values()):
                    continue
                span=line[m.end():].lstrip(STRIP_LABEL).removeprefix("为").removeprefix("至").lstrip(STRIP_LABEL)
                found=re.match(CALENDAR_TOKEN,span)
                if found and len(prefix)<45:
                    point,inferred=_calendar_value(e,found[0],following=side=="end")
                    array.append((point,m[0]+found[0],inferred))
                elif prefix=="":
                    vague=RELATIVE.match(span) or FUZZY.match(span)
                    if vague:
                        e["timeRange"]=e["originalTimeText"]=vague[0]
                        e[side+"TimePrecision"]="relative" if RELATIVE.match(span) else "range"
        subject=r"(?:本次|本期|该)?(?:活动|招募|测试|祈愿)"
        m=re.search(subject+r"(?:将)?于\s*("+DATE_TOKEN+r")\s*(?:正式)?(?:结束|截止|关闭|失效|过期)",line)
        if m and not SIDE_SUBJECT.search(line[:m.start()]):
            point,inferred=_calendar_value(e,m[1],following=True)
            ends.append((point,m[0],inferred))
    _select_point(e,"start",starts);_select_point(e,"end",ends)


def _login_gifts(body):
    from .version_launch import TEST_SERVER
    for match in LOGIN_SPAN.finditer(body):
        prefix = re.split(r"[。！？!?；;\n]", body[max(0, match.start()-60):match.start()])[-1]
        gift = match["gift"].strip()
        if (not gift or re.search(r"概率|抽奖|有机会|参与抽取", gift) or
                re.search(r"预计|可能|暂定|计划|假设", prefix) or
                FOREIGN_ZONE.search(prefix + match[0]) or TEST_SERVER.search(prefix + match[0])):
            continue
        fields = version_fields(match, bounded=True)
        fields.update(reward=gift, sourceText=match[0])
        yield fields


def choose_window(e, body, *, official_window=False):
    original = body
    body=CLOCK_TAG.sub(" ",unicodedata.normalize("NFKC", body))
    body=re.sub(r"(?<=\d)\s+(?=[年月日])", "", body)
    choices=[]
    if e["eventType"]=="banner" and "祈愿时间" in body:
        table=re.sub(r"\s+"," ",body.split("祈愿时间",1)[1][:450])
        match=WINDOW.search(table)
        if match and match.start()<120:
            choices.append((-1,match[0]))
    choices.extend(_scope_rows(body, reward=e["eventType"] == "reward"))
    parsed=[]
    for rank,span in choices:
        if FOREIGN_ZONE.search(span):
            continue
        # A dotted release like 4.9 must never become April 9.
        version_span = VERSION_SPAN.fullmatch(span.rstrip("。！! \t"))
        if version_span:
            parsed.append((rank, version_fields(version_span, bounded=official_window)))
            continue
        match=SCHEDULE_SPAN.match(span.lstrip("（("))
        if match:
            fields=window_fields(e,match)
            if fields:
                parsed.append((rank,fields))
        elif re.match(r"(?:(?:"+DATE_TOKEN+r")?\s*(?:"+CONDITION+r")?\s*)(?:永久开放|永久开启|长期开放)",span):
            condition=re.search(CONDITION,span)
            if condition:
                e.update(startCondition=condition[0],startTimePrecision="relative",startTimeConfidence="official")
                version=VERSION.match(condition[0])
                if version:e["version"]=version[1]
            start=re.match(DATE_TOKEN,span)
            if start:
                value,_=_calendar_value(e,start[0])
                put_time(e,"start",value)
            e["availabilityScope"]="permanent"
            e["permanentContentNote"]=span[:150]
            e["originalTimeText"]=span[:150]
        elif re.fullmatch(r"(\d+(?:\.\d+)+)版本(?:期间(?:持续|限时)?(?:开放|开启|有效)?|持续期间)[。！!\s]*",span):
            e["limitedToVersion"] = VERSION.match(span)[1]
            e["endCondition"] = e["limitedToVersion"] + "版本结束前"
            e["originalTimeText"] = e["timeRange"] = span
            e.update(startTimePrecision="relative",endTimePrecision="relative",startTimeConfidence="official",endTimeConfidence="official")
        elif re.match(r"(?:即日起|自本公告发布之日起|截止|截至|至)",span):
            m=re.match(r"(?:即日起|自本公告发布之日起)?\s*(?:截止至?|截至|至)\s*("+CALENDAR_TOKEN+")",span)
            if m:
                point,inferred=_calendar_value(e,m[1],following=True)
                _select_point(e,"end",[(point,m[0],inferred)])
    if official_window and e["eventType"] == "reward" and not (e.get("endTime") or e.get("endDate")):
        parsed.extend((2, fields) for fields in _login_gifts(original))
    if parsed:
        rank=min(pair[0] for pair in parsed)
        pick=[obj for r,obj in parsed if r==rank]
        signatures={tuple(p.get(k) for k in ("startTime","endTime","startDate","endDate","startCondition","reward"))
                    + (p.get("endCondition") or p.get("timeRange"),) for p in pick}
        if len(signatures)==1:
            fields = pick[0]
            if fields.get("startVersion") and e.get("version") and release_number(e["version"]) != release_number(fields["startVersion"]):
                e["reviewRequired"] = True
            else:
                e.update(fields)
        else:
            e["reviewRequired"]=True
        return
    _single_boundaries(e,body)


def status(event, now):
    if event.get("cancelled"):
        return "cancelled"
    if event.get("conflict") or event.get("reviewRequired"):
        return "conflict"
    today = now.astimezone(TZ).date().isoformat()
    start, end = instant(event.get("startTime")), instant(event.get("endTime"))
    sd, ed = event.get("startDate"), event.get("endDate")
    if event.get("milestoneKind") == "version_launch":
        if event.get("actualOpenConfirmed"):
            return "ended"
        if (start and start > now) or (sd and sd > today):
            return "upcoming"
        if sd == today:
            return "scheduled_today"
        if start or sd:
            return "awaiting_confirmation"
        if event.get("launchRescheduled"):
            return "postponed"
    if (event["eventType"] == "maintenance" or event.get("publicLaunch")) and event.get("actualOpenConfirmed"):
        return "ended"
    if event.get("endedByRule") or (end and end <= now) or (ed and ed < today):
        if event["eventType"] == "maintenance" and not event.get("actualOpenConfirmed"):
            return "awaiting_confirmation"
        return "ended"
    if event.get("versionPeriodUpcoming") or (start and start > now) or (sd and sd > today):
        return "upcoming"
    if ed == today or (sd == today and not event.get("startConditionMet")):
        # A date alone can't establish the exact moment today's boundary was crossed.
        return "unknown"
    started = (event.get("startConditionMet") or
               ((start and start <= now) or (sd and sd < today)) and not event.get("startCondition"))
    if event.get("availabilityScope") == "permanent":
        return "permanent" if started else "unknown"
    if started and (end or ed) or event.get("versionPeriodActive"):
        return "active"
    if (end or ed) and event.get("endTimeConfidence") in ("official","official_rule"):
        return "deadline"
    return "unknown"


def structured_times(e, metadata):
    if not metadata.get("evidenceTimeText"):
        return
    for side in ("start", "end"):
        stamp = metadata.get(side + "Time")
        day = metadata.get(side + "Date")
        if stamp and instant(stamp):
            precision = metadata.get(side + "TimePrecision", "minute")
            if precision in ("hour", "minute", "second"):
                put_time(e, side, (precision, instant(stamp).astimezone(TZ).isoformat()))
        elif day and valid_day(day):
            put_time(e, side, ("day", day))
    e["originalTimeText"] = short(metadata["evidenceTimeText"], 400)


def _prefer_claim_deadline(event, body):
    """A scoped, explicit claim cutoff takes precedence over a broad release interval."""
    if event["eventType"] != "reward" or not event.get("endVersion"):
        return
    if not (event["endTime"] or event["endDate"]):
        ends = []
        for line in labeled_sections(body):
            if FOREIGN_ZONE.search(line):
                continue
            match = re.match(r"【?(?:奖励)?(?:领取|领奖)截止(?:时间|日期)?[】 \t:：]*(" + CALENDAR_TOKEN + ")", line)
            if match:
                point, inferred = _calendar_value(event, match[1], following=True)
                ends.append((point, match[0], inferred))
        _select_point(event, "end", ends)
    if event["endTime"] or event["endDate"]:
        for key in ("startVersion", "endVersion", "endCondition", "limitedToVersion"):
            event.pop(key, None)
        event["timeRange"] = event["startCondition"]
        event["sourceText"] = event["originalTimeText"]


def _clear_parent_window(child):
    for key in ("startCondition", "startConditionMet", "endCondition", "startVersion", "endVersion", "limitedToVersion",
                "calendarYearBasis", "availabilityScope", "endEvidenceState", "permanentContentNote", "reward"):
        child.pop(key, None)


def milestones(main, body):
    for subtype, pattern in MILESTONE_LABELS.items():
        if main["eventType"] == subtype:
            continue
        matches = []
        for original in labeled_sections(body):
            if FOREIGN_ZONE.search(original):
                continue
            line = CLOCK_TAG.sub(" ", unicodedata.normalize("NFKC", original))
            label = re.search(pattern, line)
            if not label:
                continue
            span = line[label.end():].lstrip(STRIP_LABEL).removeprefix("为").removeprefix("至").lstrip(STRIP_LABEL)
            window = SCHEDULE_SPAN.match(span)
            single = re.match(CALENDAR_TOKEN, span)
            if window:
                fields = window_fields(main, window) or {}
                if not (fields.get("endTime") or fields.get("endDate")):
                    continue
            elif single and ("截止" in label[0] or "关闭" in label[0]):
                point, inferred = _calendar_value(main, single[0], following=True)
                if not point:
                    continue
                fields = {"originalTimeText": label[0] + span[:single.end()]}
                put_time(fields, "end", point)
                if inferred:
                    fields["endTimeConfidence"] = "official_rule"
                    fields["calendarYearBasis"] = "采用该官方公告的同期发布日期确定省略的年份。"
            else:
                continue
            matches.append(fields)
        distinct = {(m.get("endTime"), m.get("endDate")) for m in matches}
        if len(distinct) != 1:
            continue
        if main["eventType"] == "reward" and subtype == "claim" and (main["endTime"], main["endDate"]) in distinct:
            continue
        e = dict(main)
        for side in ("start", "end"):
            e[side + "Time"] = e[side + "Date"] = None
            e[side + "TimePrecision"] = e[side + "TimeConfidence"] = "unknown"
        _clear_parent_window(e)
        e.update(assets=[], eventId=main["eventId"] + "-" + subtype, eventType=subtype, priority=2,
                 title=main["title"] + (" · 奖励领取截止" if subtype == "claim" else " · 活动商店关闭"),
                 relatedEvents=[main["eventId"]], timeRange=None, availabilityScope="limited")
        e.update(matches[0])
        e["sourceText"] = e["originalTimeText"]
        main["relatedEvents"].append(e["eventId"])
        yield e


def activity_sections(title, body):
    """Only split explicitly named, separately timed sections of one official article."""
    delimiters = list(re.finditer(r"(?m)^={3,}\s*([^=\n]{1,65}?)\s*={3,}\s*$", body))
    additional = []
    primary = body
    if delimiters:
        primary_sections = []
        storyline = "主线" in title and any("全新主线" in h[1] for h in delimiters)
        for i, marker in enumerate(delimiters):
            name = marker[1]
            section = body[marker.end():delimiters[i+1].start() if i+1<len(delimiters) else len(body)]
            if not SCOPE_TIME.search(section):
                continue
            if storyline and "主线" in name and "开放时间" in section:
                primary_sections.append(section)
            elif storyline and "限时任务" in section and "活动时间" in section:
                additional.append(("reward",name+" · 限时任务奖励",section))
            elif re.search(r"活动商店|兑换商店|领奖窗口|奖励领取", name):
                additional.append(("shop" if "商店" in name else "claim", name, section))
            else:
                names = re.findall(r"「([^」]+)」", name)
                if any(n in title for n in names) or name in title:
                    primary_sections.append(section)
        if len(primary_sections)==1:
            primary = primary_sections[0]
    elif re.match(r"^[▌◆▶\s]*活动时间", body):
        # Some GGZ articles start with the title event and append a named side event.
        for marker in re.finditer(r"\n\s*\n([^\n。！？：:]{2,25})\n\s*\n?(?=活动时间\s*[：:\n])",body):
            name = marker[1].strip()
            if not re.search(r"活动内容|活动时间|注意事项|参与条件|说明|第.{1,3}阶段|[<>=]", name):
                primary = body[:marker.start()]
                additional.append(("activity", name, body[marker.end():]))
                break
    return primary, additional


def scoped_children(parent, extra):
    for kind, name, body in extra:
        sub = dict(parent, eventId=parent["eventId"]+"-"+stable(kind,name)[:10],eventType=kind,priority=2,
                   title=name, description=short(body,210), assets=[], relatedEvents=[parent["eventId"]],
                   startTime=None,endTime=None,startDate=None,endDate=None,reviewRequired=False,
                   startTimeConfidence="unknown",endTimeConfidence="unknown",startTimePrecision="unknown",endTimePrecision="unknown",
                   originalTimeText=None,timeRange=None)
        _clear_parent_window(sub)
        choose_window(sub,body)
        if not sub.get("endTime") and not sub.get("endDate"):
            continue
        sub["sourceText"]=sub["originalTimeText"]
        parent["relatedEvents"].append(sub["eventId"])
        yield sub


CODE_EXPIRY = re.compile(
    r"(?:兑换码|礼包码)\s*(?:(?:的)?(?:使用期限|有效期|失效时间|过期时间|截止时间|到期时间|有效至|截止至?|截至)"
    r"\s*(?:为|截止至?|截至|至|于)?\s*[:：]?\s*(" + CALENDAR_TOKEN + r")|"
    r"(?:将)?于\s*(" + CALENDAR_TOKEN + r")\s*(?:失效|过期|截止))")


def code_expiries(row, body):
    for line in body.splitlines():
        if FOREIGN_ZONE.search(line):
            continue
        line = CLOCK_TAG.sub(" ", unicodedata.normalize("NFKC", line))
        for match in CODE_EXPIRY.finditer(line):
            # The first date of a labelled validity range is not the expiry.
            span = SCHEDULE_SPAN.match(line, match.start(1)) if match[1] else None
            if span and span["first"]:
                fields = window_fields(row, span)
                value = fields.get("endTime") or fields.get("endDate")
                if value:
                    yield (fields["endTimePrecision"], value), line[match.start():span.end()], fields["endTimeConfidence"] == "official_rule"
                continue
            point, inferred = _calendar_value(row, match[1] or match[2], following=True)
            if point:
                yield point, match[0], inferred


def code_deadline(parent, body):
    candidates = list(code_expiries(parent, body))
    if len({point for point, _, _ in candidates}) != 1:
        return None
    point, wording, inferred = candidates[0]
    child = dict(parent,eventId=parent["eventId"]+"-redeem",eventType="claim",priority=2,title=parent["title"]+" · 兑换码使用截止",
                 sourceText=wording,description=wording,originalTimeText=wording,relatedEvents=[parent["eventId"]],assets=[],
                 startTime=None,startDate=None,startTimePrecision="unknown",startTimeConfidence="unknown",endTime=None,endDate=None,
                 upCharacters=[],upEquipment=[],reviewRequired=False,timeRange=None)
    _clear_parent_window(child)
    put_time(child,"end",point)
    if inferred:
        child["endTimeConfidence"]="official_rule"
        child["calendarYearBasis"]="采用本条官方公告的同期发布日期确定省略的年份。"
    parent["relatedEvents"].append(child["eventId"])
    return child


def classify(title):
    return next((kind for kind, pattern in TYPES if re.search(pattern, title, re.I)), None)


def _event_record(common, identity, kind, metadata, version, body):
    return dict(common, eventId=identity, priority=PRIORITY.get(kind, 3), version=metadata.get("version") or version,
             versionName=metadata.get("versionName"), server=metadata.get("server", "CN"), timezone=metadata.get("timezone", "Asia/Shanghai"),
             startTime=None, endTime=None, startDate=None, endDate=None, startTimeConfidence="unknown", endTimeConfidence="unknown",
             startTimePrecision="unknown", endTimePrecision="unknown", originalTimeText=None, timeRange=None, estimationBasis=None,
             isEstimated=False, isStale=False, status="unknown", sourceText=short(body, 350) or common["title"], additionalSources=[],
             relatedEvents=[], parserVersion=PARSER_VERSION, upCharacters=[], upEquipment=[], code=None,
             reviewRequired=False, cancelled=bool(re.search(r"取消(?:公告|通知)|(?:活动|测试)(?:现已|正式)取消", common["title"])))


def _parse_document(raw, now, extra_hosts, keep_release_notice, banner_name=None):
    title, body = short(raw.get("title"), 350), text(raw.get("text"))[:150000]
    game_id, source_id = raw["gameId"], raw["sourceId"]
    url = safe_url(raw.get("url"), extra_hosts)
    metadata = raw.get("metadata") or {}
    preview_title = GIVEAWAY_PREVIEW.fullmatch(title)
    giveaway_preview = (preview_title and not EXCLUDED.search(preview_title[1])
                        and raw.get("sourceTier") in ("P0", "P1", "P2")
                        and not metadata.get("derivedSection")
                        and metadata.get("kind") not in ("homepage", "resource")
                        and metadata.get("timezone", "Asia/Shanghai") == "Asia/Shanghai")
    # An old giveaway-result prefix occasionally remains on an actual official test/launch notice.
    filter_title = re.sub(r"^【已开奖】(?=.*(?:测试招募|测试.{0,3}招募开启|预约开启))", "", title)
    if not url or not title or (EXCLUDED.search(filter_title) and not giveaway_preview):
        return None, []
    if (re.search(r"快闪活动",title) and re.search(r"线下快闪|快闪店|到店",body[:700])) or re.search(r"线下展台|参展指南|漫展活动|展台活动",title) or (
            re.search(r"线下展台|线下市集|线下展会|展台地址",body[:600]) and "线下" in title):
        return None, []
    only_notice = metadata.get("eventType") == "announcement"
    kind = metadata.get("eventType") or classify(title)
    from .cn_banner_details import classify_banner
    kind = classify_banner(raw, kind, body)
    if raw.get("sourceTier") in ("P0", "P1", "P2"):
        from .signal_channels import HEADING, permanent_channel_notice
        # Limited outfit/furniture draws describe a guaranteed drop after a number of pulls.
        if (banner_name and f"「{banner_name}」" in body and "限时上新" in title and "活动时间" in body and
                re.search(r"(?:每进行|最多进行|最多)\d+次[^。\n]{0,48}保底", body)):
            kind = "banner"
        if not kind and HEADING.fullmatch(title):
            kind = "banner"
        if permanent_channel_notice(title, body):
            only_notice, kind = True, None
        if not kind and not only_notice:
            from .banner_windows import short_wish_name
            if short_wish_name(title, body):
                kind = "banner"
    if kind == "livestream" and (re.search(r"回顾|速览|回放|精华|节目总结", title) or
            re.search(r"(?:节目|直播)(?:现已|已经|已)(?:圆满)?结束", body[:250]) or
            (not re.search(r"预告|即将|定档|开播|直播时间", title) and
             not re.search(r"开播时间|直播时间|(?:将|定)于[^。！\n]{1,50}(?:播出|开播|直播|开启)", body[:600]))):
        only_notice,kind=True,None
    if giveaway_preview and kind != "livestream":
        return None, []
    if kind not in PRIORITY:
        kind = None
    if kind == "activity" and re.search(r"线下展|展会|线下场馆|快闪店",body[:400]) and re.search(r"展台|快闪|线下|参展",title):
        return None, []
    if metadata.get("kind") == "resource":
        return None, []
    from .version_launch import TEST_SERVER
    official_window = (raw.get("sourceTier") in ("P0", "P1", "P2") and not metadata.get("derivedSection")
                       and metadata.get("kind") != "homepage" and metadata.get("timezone", "Asia/Shanghai") == "Asia/Shanghai"
                       and not TEST_SERVER.search(title))
    if (not kind or (kind == "activity" and "登录" in title)) and not only_notice and metadata.get("kind") != "homepage":
        if (official_window and not re.search(r"攻略|社区|小程序|周边|前瞻|回顾|一览|总览|汇总|概率|跃迁|祈愿|调频", title)
                and next(_login_gifts(body), None)):
            kind = "reward"
        elif "活动时间" in body[:800] and not re.search("攻略|社区|小程序|周边|招募作者", title):
            kind = "activity"
    if not kind and not keep_release_notice and (metadata.get("kind") in ("homepage", "resource") or not (only_notice or metadata.get("isProgressNotice") or
                        re.search(r"版本新增|更新修复|已知问题|版本游戏优化|资格发放|规则调整|公测PV|每日签到|福利大派送", title, re.I))):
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
    e = _event_record(common, identity, kind, metadata, version_match[1] if version_match else None, body)
    requirement = re.search(r"(?m)^[⭐★☆【\s]*参与条件[⭐★☆】 \t:：]*\n([^\n]{1,240})(?:\n|$)", body)
    if requirement:
        e["conditions"] = requirement[1].strip()
    extra = []
    if giveaway_preview:
        from .templates import official_opening
        e["version"] = preview_title[2]
        official_opening(e, body, require_broadcast=True)
        if not e["startTime"]:
            return None, []
    else:
        if e["timezone"]=="Asia/Shanghai" and metadata.get("kind") != "resource" and kind in ("activity", "banner", "reward", "web", "claim", "shop", "test", "preload", "cycle"):
            primary_text = metadata.get("timeScopeText", body)
            if kind in ("activity","web","reward"):
                primary_text,extra=activity_sections(title,primary_text)
            choose_window(e, primary_text, official_window=official_window and kind in ("activity", "web", "reward"))
        if kind in ("test", "livestream", "preload") and e["timezone"] == "Asia/Shanghai":
            from .templates import official_opening
            official_opening(e, body)
        if kind == "code" and e["timezone"] == "Asia/Shanghai":
            _select_point(e, "end", list(code_expiries(e, body)))
        structured_times(e, metadata)
        if kind == "code":
            if metadata.get("calendarYearBasis") and (e["endTime"] or e["endDate"]):
                e.update(endTimeConfidence="official_rule", calendarYearBasis=metadata["calendarYearBasis"])
            if metadata.get("reviewRequired"):
                e["reviewRequired"] = True
        _prefer_claim_deadline(e, body)
    limited = kind in ("activity","reward","web") and re.search(r"[^\n。]{0,20}限时(?:活动|奖励)(?:期)?结束后[^\n。]{0,160}(?:常时传略|常驻玩法|常驻奖励)[^\n。]{0,100}",body)
    if limited:
        e.update(availabilityScope="limited_rewards",permanentContentNote=limited[0].lstrip("※● "))
    if e.get("availabilityScope") != "permanent" and not (e["endTime"] or e["endDate"] or e.get("endCondition")):
        e["endEvidenceState"] = "not_announced" if re.search(r"(?:活动|测试)?(?:结束|截止)时间(?:尚未公布|待公布|将?另行通知|待定)",body) else "unverified"
    if e["originalTimeText"] and not e.get("reward"):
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
        e["actualOpenConfirmed"] = official_window and bool(re.search(r"(?:维护(?:现已|已经)完成|服务器现已开放)", title))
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
        codes = list(dict.fromkeys(re.findall(r"(?:兑换码|礼包码)\s*[：:]\s*([A-Za-z0-9]{6,32})(?![A-Za-z0-9])", body)))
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
    children.extend(scoped_children(e,extra))
    if kind in ("activity","web","reward"):
        redeem=code_deadline(e,body)
        if redeem:
            children.append(redeem)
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
        children += patch_times(e, body, official_window=official_window)
    if kind == "development" and "公测定档" in body:
        from .templates import public_launch
        release = dict(e,assets=[],eventType="launch",eventId=e["eventId"] + "-launch",priority=0,
                       title=title.split("》",1)[0] + "》公测" if title.startswith("《") else title)
        public_launch(release, body)
        if release.get("publicLaunch"):
            release["relatedEvents"] = [e["eventId"]]
            children.append(release)
    if "系列限时复刻" in title and "女神之影" in body:
        from .templates import birthday_rerun_sections
        reruns=birthday_rerun_sections(e,body)
        if reruns:
            return notice,reruns
    if kind == "banner":
        from .templates import split_warps
        split = split_warps(e, body)
        if split:
            return notice, split
        from .signal_channels import official_channels
        channels = official_channels(e, body)
        if channels:
            return notice, channels
    if metadata.get("derivedSection"):
        e["assets"] = []
        e["parentSourceId"] = metadata.get("parentSourceId")
        return None, [e, *children]
    return notice, [e, *children]


def parse_document(raw, now, extra_hosts=(), *, game_name=None, banner_name=None):
    from .version_launch import version_launch_statements

    metadata = raw.get("metadata") or {}
    releases = []
    if (raw.get("sourceTier") in ("P0", "P1", "P2") and metadata.get("kind") not in ("resource", "homepage")
            and not metadata.get("derivedSection") and metadata.get("timezone", "Asia/Shanghai") == "Asia/Shanghai"):
        releases = version_launch_statements(text(raw.get("title")), text(raw.get("text")), game_name, raw.get("publishedAt"))
    additional_banners = []
    if (raw.get("sourceTier") in ("P0", "P1", "P2") and not metadata.get("derivedSection")
            and metadata.get("kind") not in ("resource", "homepage") and "限时" in (raw.get("text") or "")):
        from .signal_channels import supplementary_channels
        additional_banners = supplementary_channels(raw, game_name)
    notice, events = _parse_document(raw, now, extra_hosts, bool(releases or additional_banners), banner_name)
    from .compound_notice import compound_notice
    notice, events = compound_notice(raw, now, extra_hosts, notice, events)
    for facts in additional_banners if notice else ():
        common = {k: v for k, v in notice.items() if k != "id"}
        key = stable(notice["id"], "banner", facts["title"], facts.get("startCondition"))
        banner = _event_record(common, key, "banner", metadata, facts["version"], "")
        banner.update(facts, eventType="banner", description=facts["sourceText"], assets=[])
        events.append(banner)
    for release in releases if notice else ():
        common = {k: v for k, v in notice.items() if k != "id"}
        key = stable(notice["id"], "version_launch", release["sourceText"])
        milestone = _event_record(common, key, "version", metadata, release["version"], "")
        milestone.update(release, eventType="version", description=release["sourceText"], assets=[], cancelled=False)
        events.append(milestone)
    from .cn_banner_details import refine_banners
    events = refine_banners(raw, notice, events, now)
    # Template-specific children and later corroboration can complete a formerly missing boundary.
    for event in events:
        for side in ("start", "end"):
            supplied = event.get(side + "Time") or event.get(side + "Date") or event.get(side + "Condition")
            if supplied and event.get(side + "TimeConfidence") in ("official", "official_rule"):
                event.pop(side + "EvidenceState", None)
    return notice, events
