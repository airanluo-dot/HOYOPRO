"""Anonymous Chinese official-source adapters. Each source fails independently."""
import hashlib
import http.client
import json
import logging
import os
import re
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from html.parser import HTMLParser
from pathlib import Path

from .version_windows import LOGIN_REWARD, LOGIN_SPAN

CN = timezone(timedelta(hours=8))
MAX_BODY = 12 * 1024 * 1024
ALLOWED = {"hk4e-ann-api.mihoyo.com", "hkrpg-ann-api.mihoyo.com",
           "announcement-api.mihoyo.com", "bbs-api.miyoushe.com", "bbs-api.mihoyo.com",
           "api-takumi-static.mihoyo.com", "act-api-takumi-static.mihoyo.com",
           "hyp-api.mihoyo.com", "wd.mihoyo.com", "www.youtube.com",
           "api-takumi.mihoyo.com", "www.benghuai.com"}
IMAGE_DOMAINS = ("mihoyo.com", "miyoushe.com", "hoyoverse.com", "benghuai.com", "ytimg.com")
LOG = logging.getLogger(__name__)
_limiter = threading.Lock()
_next_call = {}

_retry_deadlines = {}


class HostCooldown(Exception):
    def __init__(self, host, deadline, status):
        super().__init__("遵守上游 Retry-After，延后采集")
        self.host = host
        self.deadline = deadline
        self.status = status


def retry_after_deadline(value, now):
    if not isinstance(value, str) or not value.strip():
        return None
    token = value.strip()
    if re.fullmatch(r"[0-9]+", token):
        # A server may intentionally request a very long hold. Keep the maximum
        # representable deadline rather than silently shortening it to one polling interval.
        digits = token.lstrip("0") or "0"
        if len(digits) > 12:
            return datetime.max.replace(tzinfo=timezone.utc)
        try:
            return now + timedelta(seconds=int(digits))
        except OverflowError:
            return datetime.max.replace(tzinfo=timezone.utc)
    try:
        date = parsedate_to_datetime(token)
        if date.tzinfo is None:
            date = date.replace(tzinfo=timezone.utc)  # HTTP asctime form is GMT.
        return max(now, date.astimezone(timezone.utc))
    except (TypeError, ValueError, OverflowError):
        return None


def _remember_deadline(host, until, status):
    with _limiter:
        old = _retry_deadlines.get(host)
        if old is None or old[0] < until:
            _retry_deadlines[host] = (until, status)
        return _retry_deadlines[host][0]


def set_retry_deadlines(deadlines):
    """Seed persisted host -> aware ISO deadline pairs before starting collection workers."""
    now = datetime.now(timezone.utc)
    for host, raw in deadlines.items():
        if host not in ALLOWED or not isinstance(raw, str):
            continue
        try:
            value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if value.tzinfo is not None and value > now:
                _remember_deadline(host, value.astimezone(timezone.utc), None)
        except (OverflowError, ValueError):
            continue


def _check_deadline(host):
    with _limiter:
        current = _retry_deadlines.get(host)
        if current:
            until, status = current
            if until > datetime.now(timezone.utc):
                raise HostCooldown(host, until, status)
            del _retry_deadlines[host]


def url_at(url, **params):
    return url + ("&" if "?" in url else "?") + urllib.parse.urlencode(params)


def safe_url(url, hosts):
    if not isinstance(url, str):
        return False
    try:
        parsed = urllib.parse.urlsplit(url)
        return (parsed.scheme == "https" and parsed.hostname in hosts and
                parsed.username is None and parsed.password is None and parsed.port in (443, None))
    except ValueError:
        return False


class _OfficialRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not safe_url(newurl, ALLOWED):
            raise ValueError("官方来源重定向超出允许范围")
        _check_deadline(urllib.parse.urlsplit(newurl).hostname)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _disk_cache(key):
    directory = os.environ.get("HOYO_HTTP_CACHE")
    if directory:
        folder = Path(directory)
        folder.mkdir(parents=True, exist_ok=True)
        return folder / (hashlib.sha256(key.encode()).hexdigest() + ".json")
    return None


def read(url, headers=None, method="GET"):
    """Use validators when upstream supplies them; a network failure never becomes a cache hit."""
    if not safe_url(url, ALLOWED):
        raise ValueError("来源域名未注册")
    hdr = {"User-Agent": "HOYOPRO/1.0 (public game schedule reader)",
           "Accept": "application/json, application/atom+xml, text/html;q=0.8"}
    hdr.update(headers or {})
    cache = _disk_cache(method + url + json.dumps(headers or {}, sort_keys=True))
    old = {}
    if cache and cache.is_file():
        try:
            old = json.loads(cache.read_text("utf-8"))
            hdr.update(old["validators"])
        except (OSError, ValueError, KeyError):
            old = {}
    opener = urllib.request.build_opener(_OfficialRedirect())
    host = urllib.parse.urlparse(url).hostname
    for attempt in range(2):
        _check_deadline(host)
        with _limiter:
            slot = max(time.monotonic(), _next_call.get(host, 0))
            _next_call[host] = slot + 0.16
        time.sleep(max(0, slot - time.monotonic()))
        _check_deadline(host)  # Another worker may have received a limit while this request was queued.
        try:
            request = urllib.request.Request(url, headers=hdr, method=method)
            with opener.open(request, timeout=12) as res:
                data = res.read(MAX_BODY + 1)
                if len(data) > MAX_BODY:
                    raise ValueError("响应超过大小上限")
                value = data.decode("utf-8-sig")
                validators = {}
                for sent, received in (("If-None-Match", "ETag"), ("If-Modified-Since", "Last-Modified")):
                    if res.headers.get(received):
                        validators[sent] = res.headers[received]
            if cache and validators:
                with tempfile.NamedTemporaryFile("w", dir=cache.parent, delete=False, encoding="utf-8") as fh:
                    json.dump({"validators": validators, "body": value}, fh, ensure_ascii=False)
                os.replace(fh.name, cache)
            return value
        except urllib.error.HTTPError as exc:
            if exc.code == 304 and "body" in old:
                exc.close()
                return old["body"]
            retry = exc.headers.get("Retry-After") if exc.headers is not None else None
            if retry is not None:
                target = exc.filename
                until = retry_after_deadline(retry, datetime.now(timezone.utc))
                if until is not None and safe_url(target, ALLOWED):
                    upstream = urllib.parse.urlsplit(target).hostname
                    exc.retry_until = _remember_deadline(upstream, until, exc.code)
                raise
            if exc.code not in (502, 503, 504) or attempt:
                raise
            exc.close()
        except (TimeoutError, urllib.error.URLError):
            if attempt:
                raise
        time.sleep(1)


SOURCE_ERRORS = (ValueError, TypeError, AttributeError, KeyError, OverflowError, OSError,
                 http.client.HTTPException, ET.ParseError)


class _Batch(list):
    """Keep independently verified siblings and report the failure through the normal retry path."""
    error = None

    def collect(self, items, process):
        for item in items:
            try:
                process(item)
            except (HostCooldown, *SOURCE_ERRORS) as exc:
                if isinstance(exc, HostCooldown) or (isinstance(exc, urllib.error.HTTPError) and
                        (exc.code in (401, 403, 429) or exc.headers and exc.headers.get("Retry-After"))):
                    self.error = exc
                    break
                if isinstance(exc, urllib.error.HTTPError):
                    exc.close()
                self.error = self.error or exc
        return self


class ActivityEnded(ValueError):
    pass


def api(url, headers=None):
    payload = json.loads(read(url, headers))
    if (payload.get("retcode") == -500007 and payload.get("message") == "活动已结束"
            and urllib.parse.urlsplit(url).path.startswith("/event/miyolive/")):
        raise ActivityEnded("活动已结束")
    if payload.get("retcode") != 0 or not isinstance(payload.get("data"), dict):
        raise ValueError("官方接口未返回有效数据 (retcode=%s)" % payload.get("retcode"))
    return payload["data"]


def rows(value, field="list"):
    result = value.get(field)
    if not isinstance(result, list):
        raise ValueError("缺少列表字段 " + field)
    return result


class _PlainHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.images = []
        self.image_positions = []
        self.links = []
        self.omit = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ("script", "style"):
            self.omit += 1
        if tag == "br":
            self.parts.append("\n")
        if tag == "img":
            self.images.append(attrs.get("src", ""))
            self.image_positions.append((len(self.parts), attrs.get("src",""), attrs.get("alt","")))
        if tag == "a" and attrs.get("href"):
            self.links.append(attrs["href"])

    def handle_endtag(self, tag):
        if tag in ("p", "div", "h1", "h2", "h3", "li", "tr", "td"):
            self.parts.append("\n")
        if tag in ("script", "style"):
            self.omit = max(0, self.omit - 1)

    def handle_data(self, data):
        if not self.omit:
            self.parts.append(data)

    @property
    def text(self):
        return re.sub(r"\n[ \t]*\n+", "\n", "".join(self.parts)).strip()

    def image_sections(self):
        sections = []
        for position, url, alt in self.image_positions:
            approved = public_images([url])
            if not approved:
                continue
            lines = "".join(self.parts[max(0,position-64):position]).rstrip().splitlines()
            heading = lines[-1].strip().lstrip("▌●•✨＊* ").strip() if lines else ""
            for label in (alt.strip(),heading):
                if 3 <= len(label) <= 90 and re.fullmatch(r"[「【][^」】\n]+[」】].{0,36}",label):
                    sections.append({"heading":label,"url":approved[0]})
                    break
        return sections


def parse_html(raw):
    parser = _PlainHTML()
    # The announcement API escapes inline <t> date markup even inside otherwise real HTML.
    parser.feed(re.sub(r"&lt;(/?t(?:\s+[^<>]*?)?)&gt;", r"<\1>", str(raw or ""), flags=re.I))
    return parser


def public_images(urls):
    result = []
    for value in urls:
        if not isinstance(value, str):
            continue
        url = "https:" + value if value.startswith("//") else value
        try:
            host = urllib.parse.urlsplit(url).hostname or ""
        except ValueError:
            continue
        if any(host == suffix or host.endswith("." + suffix) for suffix in IMAGE_DOMAINS):
            if safe_url(url, {host}) and url not in result:
                result.append(url)
    return result[:12]


def from_unix(n):
    return datetime.fromtimestamp(int(n), CN).isoformat() if n and int(n) > 0 else None


def doc(game, src, key, title, body, url, date=None, images=(), **meta):
    return {"id": src["id"] + ":" + str(key), "gameId": game["id"], "sourceId": src["id"],
            "sourceTier": src["tier"], "title": title.strip(), "text": body.strip(),
            "url": url, "publishedAt": date, "images": public_images(images), "metadata": meta}


def art_evidence(covers, markup):
    """Keep publisher covers, body headers and named-section illustrations distinct."""
    evidence = {}
    approved = public_images(covers)
    if len(approved) == 1:
        evidence["articleCover"] = approved[0]
    if markup.image_positions:
        position, url, _ = markup.image_positions[0]
        next_position = markup.image_positions[1][0] if len(markup.image_positions) > 1 else len(markup.parts)
        if not "".join(markup.parts[:position]).strip() and "".join(markup.parts[position:next_position]).strip():
            lead = public_images([url])
            if lead:
                evidence["bodyLeadImage"] = lead[0]
    sections = markup.image_sections()
    if sections:
        evidence["imageSections"] = sections
    return evidence


def rich_image_markup(inserts):
    parser = _PlainHTML()
    for op in inserts:
        value = op.get("insert")
        if isinstance(value, str):
            parser.handle_data(value)
        elif isinstance(value, dict) and value.get("image"):
            image = value["image"]
            url = image.get("url") or image.get("src") if isinstance(image, dict) else image
            if isinstance(url,str):
                parser.handle_starttag("img",[("src",url)])
    return parser


def rich_image_sections(inserts):
    return rich_image_markup(inserts).image_sections()


# Keep publisher material pertinent to calendars. This gate applies to titles (not footers).
EXCLUDE = re.compile(r"米游币|周边|实物奖励|线下打卡|话题活动|助农直播|攻略合集|音乐专辑|原声EP|PV音乐|主题绘画|绘画征集|创作分享|内容创作|展台活动|激励计划|二创活动|助农活动|先行展示|生日祝福|抽奖机会|创作.{0,6}征集|有奖征集|有奖讨论|有奖互动|有奖转发|有奖活动|同人|攻略征集|抽奖活动|生日快乐|账号封禁|公平运营|防沉迷|第三方共享|隐私|概率公示|招聘|投资|财报|商业合作|展览馆|线下活动|获奖名单|开发组座谈|开发者座谈|常用FAQ|常见问题|语音包|礼包上架|实物开箱|壁纸|表情包|官方周边|动态壁纸|音乐专辑|EP[：:]|摄影征集|获奖公示|定制手机|创意工坊|创作者激励|丽都有丽事|二创|《.{0,20}》MV|客户端说明|账号交易|征集大赛")
INCLUDE = re.compile(r"活动|免费|领取|奖励|福利|版本|更新|补给|祈愿|跃迁|调频|召唤|女神之影|扩充|轮替|社区签到|签到|维护|开服|招募|公测|预下载|预载|前瞻|兑换码|资格|测试|预约|上线|开放|开启|复刻|返场|轮换|重置|延期|取消|预告|限时|战斗通行证|作战凭证|网页|发行|结束|实机|首曝|亮相|首支|公示|末日幻影|式舆防卫战|混沌回忆|危局强袭战|深境螺旋|幻想真境剧诗|虚构叙事|gameplay|reveal|release|launch|beta|demo", re.I)


def relevant(title, body="", game_name=None, published=None):
    if EXCLUDE.search(title):
        return False
    if INCLUDE.search(title) or LOGIN_REWARD.search(title):
        return True
    if body:
        from .banner_windows import short_wish_name
        from .signal_channels import permanent_channel_notice
        if short_wish_name(title, body) or permanent_channel_notice(title, body) or LOGIN_SPAN.search(body):
            return True
    from .version_launch import version_launch_statements
    return bool(body and version_launch_statements(title, body, game_name, published))


def notices(game, src):
    code = src["code"]
    def endpoint(method):
        return url_at(src["url"] + method, game=code, game_biz=code + "_cn",
                      lang="zh-cn", bundle_id=code + "_cn", platform="pc",
                      region=src["region"], level=60, channel_id=1)
    listing = api(endpoint("getAnnList"))
    categories = {str(item["ann_id"]): item for group in rows(listing)
                  for item in rows(group) if item.get("ann_id")}
    content_url = endpoint("getAnnContent")
    response = api(content_url)
    output = _Batch()

    def detail(item):
        key = str(item.get("ann_id") or "")
        title = parse_html(item.get("title") or item.get("subtitle")).text
        body = parse_html(item.get("content"))
        if not key or not relevant(title, body.text, game.get("name")):
            return
        if not body.text and not body.images:
            return
        info = categories.get(key, {})
        # getAnnContent is public without an account; the anonymous list is a smaller display subset.
        canonical = content_url + "#:~:text=" + urllib.parse.quote(title)
        output.append(doc(game, src, key, title, body.text, canonical,
                          images=[item.get("banner")] + body.images,
                          **art_evidence([item.get("banner")], body),
                          announcementId=key, category=info.get("type_label"),
                          visibilityStart=info.get("start_time"), visibilityEnd=info.get("end_time"),
                          officialLinks=body.links[:12]))

    return output.collect(rows(response) + rows(response, "pic_list"), detail)


def cms(game, src):
    from .supply_table import supply_table_metadata
    params = {"iChanId": src["channel"], "iPageSize": 40, "iPage": 1,
              "sLangKey": "zh-cn", "isPreview": 0}
    if src.get("appId"):
        params["iAppId"] = src["appId"]
    feed = api(url_at(src["url"], **params))
    output = _Batch()

    def detail(item):
        title = parse_html(item.get("sTitle")).text
        body = parse_html(item.get("sContent") or item.get("sIntro"))
        publication = (item.get("dtStartTime") or "") + "+08:00"
        if not relevant(title, body.text, game.get("name"), publication):
            return
        key = str(item["iInfoId"])
        ext = json.loads(item.get("sExt") or "{}")
        images = [media.get("url") for group in ext.values() if isinstance(group, list)
                  for media in group if isinstance(media, dict) and
                  not str(media.get("url", "")).lower().endswith((".mp4", ".webm"))]
        canonical = src["article"].format(id=key)
        # Public CMS listing time is publication/display time only.
        published = item.get("dtStartTime")
        if published:
            published = datetime.strptime(published, "%Y-%m-%d %H:%M:%S").replace(tzinfo=CN)
            if published > datetime.now(CN):
                return
            published = published.isoformat()
        output.append(doc(game, src, key, title, body.text, canonical, published,
                          images + body.images, category=item.get("sCategoryName"),
                          **art_evidence([pic.get("url") for name in src.get("coverFields", ("news-poster","news-banner"))
                                          for pic in (ext.get(name) or []) if isinstance(pic,dict)],body),
                          **supply_table_metadata(title,body.parts,body.image_positions),
                          officialLinks=body.links[:12]))

    return output.collect(rows(feed), detail)


def verified(item, src, uid):
    post, author = item.get("post") or {}, item.get("user") or {}
    cert = author.get("certification") or {}
    return (str(author.get("uid")) == uid == str(post.get("uid")) and
            post.get("game_id") == src["gid"] and cert.get("type") == 1 and
            cert.get("label") == src["authors"][uid] and not post.get("is_deleted"))


def room_links(body):
    if "/bbs/event/live/" not in body:
        return []
    return re.findall(r'https://webstatic\.mihoyo\.com/bbs/event/live/[a-zA-Z0-9_./?&%#=-]+', unescape(body))


def pinned_code(game, src, post):
    """An issuer may explicitly direct readers to a pinned reply during a redemption window."""
    from .parser import SCHEDULE_SPAN, code_expiries, instant, window_fields

    def window(record, body):
        deadlines = list(code_expiries(record, body))
        if len(deadlines) == 1 and (span := SCHEDULE_SPAN.search(deadlines[0][1])) and span["first"]:
            return window_fields(record, span)
        return {}

    period = window(post, post["text"])
    start, end = instant(period.get("startTime")), instant(period.get("endTime"))
    now = datetime.now(CN)
    if not start or not end or not start <= now < end:
        return
    uid, key = post["metadata"]["uid"], post["id"].split(":", 1)[1]
    data = api(url_at("https://bbs-api.miyoushe.com/post/wapi/getPostReplies", post_id=key, size=20, order_type=1))
    pin = str(data["pin_reply_id"])
    if str(data["post_owner_uid"]) != uid:
        raise ValueError("发码帖作者不符")
    if pin in ("", "0"):
        return
    item = next((r for r in rows(data) if str(r["reply"]["reply_id"]) == pin), None)
    if (not item or not pin.isdigit() or item.get("is_lz") is not True or str(item["reply"]["post_id"]) != key
            or not verified(dict(post=item["reply"], user=item.get("user")), src, uid)):
        raise ValueError("发码置顶回复归属无法核实")
    reply = item["reply"]
    inserts = reply.get("struct_content") or []
    if isinstance(inserts, str):
        inserts = json.loads(inserts)
    body = "".join(op["insert"] for op in inserts if isinstance(op.get("insert"), str)).strip() or reply["content"]
    published = from_unix(reply["created_at"])
    confirmed = window({"publishedAt": published}, body)
    codes = re.findall(r"(?m)^[ \t]*(?:兑换码|礼包码)[：:][ \t]*([A-Za-z0-9]{6,32})[ \t]*$", body)
    if (not published or instant(published) > now or len(codes) != 1 or codes[0].isdigit() or
            any(confirmed.get(k) != period[k] for k in ("startTime", "endTime"))):
        raise ValueError("官号置顶兑换码或有效期未与原帖核实")
    return doc(game, src, key+"-reply-"+pin, "兑换码 · "+codes[0], body,
               post["url"]+"#:~:text="+codes[0], published, eventType="code", code=codes[0], uid=uid,
               expiresEvidenceUrl=post["url"], evidenceTimeText=period["originalTimeText"], **period)


def miyoushe(game, src):
    from .supply_table import supply_table_metadata
    categories = {}
    for category in (1, 2, 3):
        index = api(url_at(src["url"], gids=src["gid"], type=category, page_size=50))
        for item in rows(index):
            categories.setdefault(str(item["post"]["post_id"]), []).append(category)
    output = _Batch()

    def author(uid):
        next_offset = None
        for page in range(2):
            endpoint = url_at("https://bbs-api.miyoushe.com/post/wapi/userPost", uid=uid, size=50)
            data = api(url_at(endpoint, offset=next_offset) if next_offset else endpoint)
            items = rows(data)
            if page == 0 and not any(verified(item, src, uid) for item in items):
                raise ValueError("官方账号身份或游戏归属无法核实")

            def article(item):
                if not verified(item, src, uid):
                    return
                post = item["post"]
                key, title = str(post["post_id"]), post["subject"]
                inserts = post.get("structured_content") or []
                if isinstance(inserts, str):
                    inserts = json.loads(inserts)
                body = "".join(op["insert"] for op in inserts if isinstance(op.get("insert"), str)).strip()
                body = body or post.get("content", "")
                published = from_unix(post.get("created_at"))
                links = [op["attributes"]["link"] for op in inserts if isinstance(op.get("attributes"), dict)
                         and isinstance(op["attributes"].get("link"), str)]
                for op in inserts:
                    obj = op.get("insert")
                    if isinstance(obj, dict):
                        for card in (obj.get("link_card"), obj.get("link"), obj.get("card")):
                            if isinstance(card, dict):
                                links.extend(card[k] for k in ("link", "url", "app_path", "href") if isinstance(card.get(k), str))
                            elif isinstance(card, str):
                                links.append(card)
                # Retain room hints in plain text, HTML and cards beyond the link display limit.
                for url in links[12:] + room_links(body):
                    if "/bbs/event/live/" in url and url not in links[:12]:
                        links.insert(0, url)
                if not (relevant(title, body, game.get("name"), published) or
                        any("/bbs/event/live/" in link for link in links)):
                    return
                canonical = "https://www.miyoushe.com/%s/article/%s" % (src["slug"], key)
                markup = rich_image_markup(inserts)
                output.append(doc(game, src, key, title, body, canonical,
                                  published, [post.get("cover")] + (post.get("images") or []),
                                  **art_evidence([post.get("cover")],markup),
                                  **supply_table_metadata(title,markup.parts,markup.image_positions),
                                  categories=categories.get(key, []), uid=uid, officialLinks=links[:12],
                                  revisedAt=from_unix(post.get("updated_at"))))

            output.collect(items, article)
            following = str(data.get("next_offset") or "")
            if data.get("is_last") or not items or not following or following == next_offset:
                break
            next_offset = following
    output.collect(src["authors"], author)
    if not output.error:
        def supplement(post):
            if code := pinned_code(game, src, post):
                output.append(code)
        invitations = [p for p in output if re.search(r"评论区[^。\n]{0,20}(?:兑换码|礼包码)", p["text"])]
        output.collect(invitations, supplement)
    return output


def launcher(game, src):
    endpoint = url_at(src["url"], launcher_id="jGHBHlcOq1")
    packages = rows(api(endpoint), "game_packages")
    package = next((p for p in packages if p.get("game", {}).get("biz") == src["biz"]), None)
    if not package:
        raise ValueError("启动器缺少对应国服资源项")
    out = []
    for field in ("main", "pre_download"):
        version = ((package.get(field) or {}).get("major") or {}).get("version")
        if version:
            label = "预下载资源" if field == "pre_download" else "正式渠道资源"
            out.append(doc(game, src, field, game["name"] + "启动器" + label,
                           "PC 国服%s版本 %s。" % (label, version), endpoint,
                           kind="resource", resourceVersion=version, resourceType=field, platform="PC"))
    return out


def youtube(game, src):
    feed = ET.fromstring(read(src["url"]))
    a, yt, m = "{http://www.w3.org/2005/Atom}", "{http://www.youtube.com/xml/schemas/2015}", "{http://search.yahoo.com/mrss/}"
    # Feed text may strip the channel's UC prefix; the author URI is unambiguous.
    expected = "https://www.youtube.com/channel/" + src["channel"]
    if feed.findtext(a + "author/" + a + "uri") != expected:
        raise ValueError("视频频道归属无法核实")
    out = []
    for item in feed.findall(a + "entry"):
        title = item.findtext(a + "title") or ""
        video = item.findtext(yt + "videoId") or ""
        if (not relevant(title) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", video)
                or item.findtext(a + "author/" + a + "uri") != expected):
            continue
        thumb = item.find(m + "group/" + m + "thumbnail")
        desc = (item.findtext(m + "group/" + m + "description") or "").split("\n\n")[0]
        out.append(doc(game, src, video, title, desc, "https://www.youtube.com/watch?v=" + video,
                       item.findtext(a + "published"), [thumb.get("url")] if thumb is not None else [],
                       kind="video", language="en", server="global"))
    return out


def ggz(game, src):
    def get(url):
        payload = json.loads(read(url, method="POST"))
        if payload.get("retcode") != 1 or not isinstance(payload.get("data"), dict):
            raise ValueError("崩坏学园2公告结构异常")
        return payload["data"]
    listing = get(src["url"])
    ids = {}
    for navigation, key in enumerate(("new", "version", "gach", "event"), 1):
        for item in rows(listing, key)[:14]:
            if str(item.get("id", "")).isdigit():
                ids.setdefault(str(item["id"]), navigation)
    output = _Batch()

    def detail(pair):
        key, navigation = pair
        item = get(url_at("https://www.benghuai.com/news/getNoticeByID", id=key))
        if str(item.get("id")) != key:
            raise ValueError("崩坏学园2公告正文编号不符")
        title = item["title"].strip()
        category = {"1": "activity", "2": "banner", "3": "version"}.get(str(item.get("type")))
        if not category or EXCLUDE.search(title):
            return
        if re.search("维护", title):
            category = "maintenance"
        published = datetime.strptime(item["time"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=CN)
        if published > datetime.now(CN):
            return
        body = parse_html(item.get("text"))
        meta = {"eventType": category}
        if category == "version" and not re.search(r"V?\d+\.\d+[【「][^】」]+[】」]版本更新内容", title):
            meta.update(eventType="announcement", isProgressNotice=True)
        # Read the labelled game window, never the notice.time furnishing its context year.
        match = re.search(r"(?:活动|祈愿|开启)时间[】〗：:\s]*(\d{1,2})月(\d{1,2})日\s*(\d{1,2}):(\d{2})\s*[～~—–-]\s*(\d{1,2})月(\d{1,2})日\s*(\d{1,2}):(\d{2})", body.text)
        if match:
            nums = list(map(int, match.groups()))
            try:
                windows = []
                for chunk in (nums[:4], nums[4:]):
                    month, day, hour, minute = chunk
                    if hour > 24 or minute > 59 or (hour == 24 and minute):
                        raise ValueError("时间格式")
                    year = windows[0].year if windows else published.year
                    if windows and month < nums[0]:
                        year += 1
                    if not windows and published.month == 12 and month == 1:
                        year += 1
                    stamp = datetime(year, month, day, min(hour, 23), minute, tzinfo=CN)
                    windows.append(stamp + (timedelta(hours=1) if hour == 24 else timedelta()))
                if (abs((windows[0] - published).days) <= 40 and
                        windows[0] < windows[1] < windows[0] + timedelta(days=120)):
                    meta.update(startTime=windows[0].isoformat(), endTime=windows[1].isoformat(),
                                evidenceTimeText=match.group(0))
            except ValueError:
                pass
        tables = re.search(r"本期UP装备.{0,2000}?(<table\b.*?</table>)", item.get("text", ""), re.I | re.S)
        if tables:
            meta["upEquipment"] = [parse_html(cell).text for cell in re.findall(
                r"<td\b[^>]*>(.*?)</td>", tables[1], re.I | re.S) if parse_html(cell).text]
        link = url_at("https://www.benghuai.com/news/", para="%s_%s" % (navigation, key))
        output.append(doc(game, src, key, title, body.text, link, published.isoformat(),
                          [item.get("banner_src_url")] + body.images,
                          **art_evidence([item.get("banner_src_url")], body), **meta))

    return output.collect(ids.items(), detail)


def livestream(game, src, prior, report=None):
    from .broadcast import confirmed_deadline, demand, expiry_for, room_id, version
    from .parser import instant

    report = report if report is not None else {}
    publisher = src["author"]
    official = next(x for x in game["sources"] if x["type"] == "miyoushe")
    now = datetime.now(CN)
    history = game.get("_liveHistory", ())
    # Prefer the current edition. A removed link remains a discovery hint only.
    current = {row["id"]: row for row in (*history, *prior) if row["gameId"] == game["id"]}
    posts = [row for row in current.values() if row["sourceId"] == official["id"]
             and row["metadata"].get("uid") == publisher]
    if publisher not in official["authors"] or not any(
            row["gameId"] == game["id"] and row["sourceId"] == official["id"]
            and row["metadata"].get("uid") == publisher for row in prior):
        raise ValueError("缺少对应游戏的认证官号资料")
    posts.extend(row for row in current.values() if row["sourceId"] in game.get("_liveFeeds", ()))
    posts.sort(key=lambda r: r.get("publishedAt") or "", reverse=True)
    expected, pending = demand(posts, now)
    acts, verified, retired = {}, {}, set()
    output = _Batch()

    def add(url):
        act = room_id(url)
        if act:
            acts.setdefault(act, url)

    def navigation_item(item):
        path = item.get("app_path")
        if not isinstance(path, str) or not path.strip():
            raise ValueError("官方导航入口结构异常")
        add(path)
        if re.search(r"前瞻直播|直播兑换码", item.get("name") or "") and not room_id(path):
            raise ValueError("无法识别官方直播导航链接")

    try:
        home = api(url_at("https://bbs-api.mihoyo.com/apihub/api/home/new", gids=official["gid"]),
                   {"x-rpc-client_type": "2"})
        output.collect(rows(home, "navigator"), navigation_item)
    except (HostCooldown, *SOURCE_ERRORS) as exc:
        # Discovery and the room API use different hosts. Preserve any valid direct links.
        output.error = exc
    output.collect((url for row in posts for url in row["metadata"].get("officialLinks", []) + room_links(row["text"])), add)
    for room in game.get("_verifiedRooms", ()):
        if instant(room.get("begin")) and now - instant(room["begin"]) <= timedelta(weeks=9):
            add(room["url"])
    previous = [r for r in history if r["gameId"] == game["id"] and r["sourceId"] == src["id"]]
    output.collect(sorted(previous, key=lambda r: r.get("publishedAt") or "", reverse=True), lambda r: add(r["url"]))

    def fetch(pair):
        act, url = pair
        headers = {"x-rpc-act_id": act}
        try:
            info = api("https://api-takumi.mihoyo.com/event/miyolive/index", headers)
            live, streamer = info.get("live"), info.get("streamer")
            if not live or not streamer or str(streamer.get("aid")) != publisher:
                raise ValueError("直播间发布者身份无法核实")
            biz = game.get("_liveBiz") or next((s["code"] for s in game["sources"] if s.get("code")), None)
            if biz and info.get("game", biz) != biz:
                raise ValueError("直播间游戏归属不符")
            title = live["title"].strip()
            if not title:
                raise ValueError("直播间缺少标题")
            number = version(title)
            begin = datetime.strptime(live["start"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=CN)
            verified[act] = dict(url=url, version=number, begin=begin.isoformat(), ended=live.get("is_end") is True)
            payload = api(url_at(src["url"], version=live.get("code_ver", "")), headers)
        except ActivityEnded:
            retired.add(act)
            return
        expiry = expiry_for(posts, number, begin)

        def redeem(entry):
            released = from_unix(entry.get("to_get_time"))
            if released and instant(released) > now:
                return
            code = entry["code"].strip()
            if not code:
                if begin > now:
                    return
                raise ValueError("兑换码字段为空")
            if len(code) > 64 or re.search(r"[<>\r\n]", code):
                raise ValueError("兑换码格式异常")
            reward = parse_html(entry.get("title")).text
            body = "兑换码：" + code + "\n奖励：" + reward
            meta = {"eventType": "code", "code": code, "reward": reward, "version": number,
                    "server": "CN", "officialLinks": [url], "evidenceTimeText": None, **expiry}
            if meta["evidenceTimeText"]:
                body += "\n" + meta["evidenceTimeText"]
            if released:
                meta.update(startTime=released, startTimePrecision="second")
                if not meta["evidenceTimeText"]:
                    meta["evidenceTimeText"] = "to_get_time=" + str(entry["to_get_time"])
            output.append(doc(game, src, act + "-" + code, title + "兑换码 · " + code, body,
                              url, released, [entry.get("img")], **meta))

        output.collect(rows(payload, "code_list"), redeem)

    output.collect(list(acts.items())[:3], fetch)
    report["verifiedRooms"] = list(verified.values())
    if retired:
        current_posts = [p for p in prior if p in posts]
        def retain(row):
            if room_id(row["url"]) in retired and confirmed_deadline(row["metadata"], current_posts, now):
                expected.discard(row["metadata"]["version"])
                report.setdefault("retainedCodes", []).append(row["id"])
        output.collect(previous, retain)
    if expected - {r["version"] for r in verified.values()} and not output.error:
        output.error = ValueError("官号已公布直播或有效兑换期限，未核实对应直播间入口")
    if not output:
        if output.error:
            raise output.error
        reason = "官号与官方导航当前无直播入口"
        if pending or any(instant(r["begin"]) > now for r in verified.values()):
            reason = "已预告直播，入口或兑换码尚未开放"
        elif retired and not verified:
            reason = "直播活动已结束，兑换期限以官方公告为准"
        elif acts:
            reason = ("直播活动已结束，暂无公开兑换码" if all(r["ended"] for r in verified.values())
                      else "已核实的官方直播间未返回已公开兑换码")
        report.update(allowEmpty=True, emptyReason=reason)
    return output


def local_sections(game, documents):
    """Split compound publisher announcements only at explicitly labelled sections."""
    extra = []
    for row in documents:
        title, body, meta = row["title"], row["text"], row["metadata"]
        if "补给" in title and re.search(r"补给规则|补给信息|补给时间|补给轮替|保护规则|必定获得", body) and not re.search(r"活动攻略|维护|版本更新", title):
            meta["eventType"] = "banner"
            # Supply tables may be only an image. Do not borrow the following training event's deadline.
            meta["timeScopeText"] = re.split(r"(?:^|\n)={3,}\s*(?:养成活动|体验关卡|主题活动)", body, maxsplit=1)[0]
            if "仅限" not in title:
                collaborator = re.search(r"必定获得S级协同者「([^」]+)」", meta["timeScopeText"])
                if collaborator:
                    meta["upCharacters"] = [collaborator[1]]
        if "女神之影" in title:
            rates = re.search(r"女神之影中([^。\n]+?)(?:获得)?概率提升", body)
            if rates:
                meta["upCharacters"] = re.findall(r"[\u3400-\u9fff·]{1,12}(?:SSS|SSR|SR|R)【[^】\n]+】",rates[1])
        headings = re.finditer(r"(?:^|\n)[✨＊*]\s*(「[^」]+」活动限定(?:SSR|SSS)开放获取[＆&]概率UP)\s*\n([^✨]+)",body)
        for section in headings:
            heading, description = section[1], section[2].strip()
            rate = re.search(r"活动思绪[：:]\s*(?:活动思绪)?([\u3400-\u9fff·]{1,12}(?:生日)?(?:SSR|SSS)【[^】]+】)概率提升", description)
            if not rate or "启示" not in description or "活动时间" not in description:
                continue
            child = dict(row)
            child.update(id=row["id"] + ":birthday-banner", title=heading, text=description,
                         metadata={"eventType":"banner","upCharacters":[rate[1]],"derivedSection":True,
                                   "parentSourceId":row["id"],"timeScopeText":description})
            if meta.get("imageSections"):
                child["metadata"]["imageSections"] = meta["imageSections"]
            extra.append(child)
    return documents + extra


def annotate(game, documents):
    """Dates & lifecycle are attached only to explicit publication statements."""
    for row in documents:
        title, body, meta = row["title"], row["text"], row["metadata"]
        pub = row.get("publishedAt")
        if not pub:
            continue
        try:
            publisher_time = datetime.fromisoformat(pub.replace("Z", "+00:00"))
        except ValueError:
            continue
        if not publisher_time.tzinfo:
            continue
        if publisher_time > datetime.now(CN):
            continue
        # Exclude preview-specific surfaces and side campaigns when detecting a live version.
        live_version = re.fullmatch(r"(?:《[^》]+》)?\s*(\d+\.\d+)版本「([^」]+)」(?:现已上线|已开启|现已开启)[！!。]?", title)
        welcome_version = re.search(r"欢迎来到(\d+\.\d+)版本[—\s]*「([^」]+)」", body[:350]) if "版本更新公告" in title else None
        matched = live_version or welcome_version
        if matched:
            meta.update(currentVersion=matched[1], currentVersionName=matched[2], versionEffectiveAt=pub)
        if game["lifecycle"] in ("正式运营", "停止运营"):
            continue
        if re.fullmatch(r"(?:《[^》]+》)?[「『][^」』]+测试[」』](?:现已|正式|现已正式)开启[！!。]?", title):
            meta.update(lifecycle="测试中", lifecycleEvidence=title, lifecycleEffectiveAt=pub)
        elif re.search(r"[「『][^」』]+测试[」』](?:顺利|正式|现已)结束", title):
            meta.update(lifecycle="已公开", lifecycleEvidence=title, lifecycleEffectiveAt=pub)
        elif "预约开启" in title or "预订开启" in title:
            meta.update(lifecycle="预约中", lifecycleEvidence=title, lifecycleEffectiveAt=pub)
        elif re.fullmatch(r"(?:公测定档PV\s*[|丨]\s*)?《[^》]+》(\d{1,2})月(\d{1,2})日全球上线[！!。]?",title):
            parts = re.search(r"(\d{1,2})月(\d{1,2})日",title)
            # The exact date announcement may omit the year. Require another official launch
            # announcement explicitly naming that same year before completing a date.
            year = publisher_time.year
            year_source = next((p for p in documents if p["id"] != row["id"] and
                                re.search(r"公测定档\s*" + str(year) + r"(?:年|冬季|夏季|秋季|春季)", p["text"])), None)
            if year_source:
                try:
                    day = datetime(year,int(parts[1]),int(parts[2]),tzinfo=CN)
                except ValueError:
                    continue
                if publisher_time.date() <= day.date() <= (publisher_time + timedelta(days=185)).date():
                    meta.update(eventType="launch", startDate=day.date().isoformat(), evidenceTimeText=title,
                                lifecycle="即将上线", lifecycleEvidence=title, lifecycleEffectiveAt=pub,
                                yearEvidenceUrl=year_source["url"])
        elif game.get("name") and re.fullmatch(
                r"《" + re.escape(game["name"]) + r"》(?:全平台|全球|全平台全球)?"
                r"(?:公测(?:现已|正式|现已正式)(?:开启|上线)|(?:现已|正式|现已正式)上线)[！!。]?", title):
            meta.update(lifecycle="正式运营", lifecycleEvidence=title, lifecycleEffectiveAt=pub, eventType="launch")
        elif "科隆游戏展正式亮相" in title:
            meta.update(eventType="development", lifecycle="已公开", lifecycleEvidence=title, lifecycleEffectiveAt=pub)
        elif meta.get("kind") == "video" and re.search(r"gameplay demo|first\s+reveal\s+trailer",title,re.I):
            meta.update(eventType="development", isProgressNotice=True)


ADAPTERS = {"ggz": ggz, "notices": notices, "miyoushe": miyoushe, "cms": cms, "launcher": launcher, "youtube": youtube}


def collect_game(game):
    documents, statuses = [], []
    for src in game["sources"]:
        status = {"gameId": game["id"], "sourceId": src["id"], "sourceTier": src["tier"],
                  "url": src["url"], "ok": False, "count": 0, "error": None}
        try:
            if src["type"] == "livestream":
                if not any(s["sourceId"] == feed["id"] and s["ok"] for s in statuses
                           for feed in game["sources"] if feed["type"] == "miyoushe"):
                    raise ValueError("官号采集失败，未核实直播入口")
                result = livestream(game, src, documents, status)
            else:
                result = ADAPTERS[src["type"]](game, src)
            failure = getattr(result, "error", None)
            result = local_sections(game, list({row["id"]: row for row in result}.values()))
            documents.extend(result)
            if failure:
                if result:
                    status.update(partial=True, count=len(result))
                raise failure
            status.update(ok=True, count=len(result))
        except HostCooldown as exc:
            status.update(error=str(exc), retryHost=exc.host, retryAfterUntil=exc.deadline.isoformat())
            if exc.status is not None:
                status["httpStatus"] = exc.status
        except urllib.error.HTTPError as exc:
            status.update(error="HTTP %d" % exc.code, httpStatus=exc.code)
            if safe_url(exc.filename, ALLOWED):
                status["retryHost"] = urllib.parse.urlsplit(exc.filename).hostname
                if exc.__dict__.get("retry_until") is not None:
                    status["retryAfterUntil"] = exc.retry_until.isoformat()
            if exc.fp is not None:
                exc.close()
        except SOURCE_ERRORS as exc:
            status["error"] = "%s: %s" % (type(exc).__name__, str(exc)[:200])
            LOG.warning("%s / %s: %s", game["id"], src["id"], status["error"])
        status["checkedAt"] = datetime.now(CN).isoformat(timespec="seconds")
        statuses.append(status)
    annotate(game, documents)
    return documents, statuses
