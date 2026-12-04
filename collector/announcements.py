"""Identify editions of one announcement across official channels."""
from collections import defaultdict
from datetime import timedelta
from itertools import combinations
from urllib.parse import parse_qsl, urlsplit
import re
import unicodedata

from .parser import TZ, VERSION, instant, safe_url, valid_day


STAMP = re.compile(r"(20\d{2})[年./-](\d{1,2})[月./-](\d{1,2})(?:日)?(?:[ \t]*(\d{1,2}):(\d{2})(?::\d{2})?)?")


def compact(text):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text).casefold())


def landing_pages(links):
    pages = set()
    for link in links:
        # Some game clients wrap the HTTPS destination in an openInBrowser call.
        for url in re.findall(r"""https://[^'")<>\s]+""", link):
            if safe_url(url):
                dest = urlsplit(url)
                query = sorted((k, v) for k, v in parse_qsl(dest.query, keep_blank_values=True)
                               if not k.startswith(("utm_", "mhy_", "auth_", "authkey_"))
                               and k not in ("sign_type", "mode", "win_mode"))
                if dest.path.strip("/"):
                    pages.add((dest.netloc, dest.path, tuple(query), dest.fragment))
    return pages


class Edition:
    def __init__(self, notice, raw):
        self.id = notice["id"]
        self.channel = notice["adapterId"]
        self.published = instant(notice.get("publishedAt"))
        self.day = self.published.astimezone(TZ).date() if self.published else valid_day(notice.get("publishedAt"))
        title = unicodedata.normalize("NFKC", raw["title"])
        self.title = compact(re.sub(r"^【(?:公告|资讯|补给|活动)】", "", title))
        self.suffix = compact(re.split(r"[:丨|]", title, maxsplit=1)[-1])
        text = unicodedata.normalize("NFKC", raw.get("text") or "")
        self.lines = tuple(line for s in text.splitlines() if (line := " ".join(s.split())))
        if self.lines and compact(self.lines[0]) == self.title:
            self.lines = self.lines[1:]
        body = compact("".join(self.lines))
        passages = [body[i:i + 8] for i in range(len(body) - 7)]
        self.grams = set(passages)
        self.opening = set(passages[:len(passages) // 2])
        self.facts = re.sub(r"[^\w%+−<>=≤≥-]", "", STAMP.sub("", " ".join(self.lines)))
        self.number_template = re.sub(r"[+−<>=≤≥-]*\d+%?", "#", self.facts)
        stamps = STAMP.findall(text)
        self.dates = {(int(y), int(m), int(d)) for y, m, d, _, _ in stamps}
        self.times = {(int(y), int(m), int(d), int(h), int(t)) for y, m, d, h, t in stamps if h}
        self.versions = set(VERSION.findall(title))
        meta = raw.get("metadata") or {}
        self.pages = landing_pages(meta.get("officialLinks") or ())
        self.illustrated = bool(raw.get("images"))
        self.body_versions = set(VERSION.findall(text))
        named = re.fullmatch(r"「([^」]+)」(?:网页)?活动(?:说明)?", title)
        self.subject = compact(named[1]) if named else None


def comparable(a, b):
    if not a.lines or not b.lines or a.channel == b.channel:
        return False
    dated = a.day and b.day
    if a.published and b.published:
        if abs(a.published - b.published) > timedelta(days=1):
            return False
    elif dated and a.day != b.day:
        return False
    for left, right in ((a.versions, b.versions), (a.dates, b.dates), (a.times, b.times)):
        if left and right and not (left <= right or right <= left):
            return False
    return a.number_template != b.number_template or a.facts == b.facts


def same_edition(a, b):
    dated = a.day and b.day
    shared_dates = a.dates & b.dates
    if not (dated or shared_dates or a.body_versions & b.body_versions or
            (a.day or b.day) and (a.dates or b.dates)):
        return False
    same_title = a.title == b.title
    corroborated = same_title and (shared_dates or dated and a.versions & b.versions)
    if not same_title:
        short, long = sorted((a.title, b.title), key=len)
        # A complete headline followed by another qualifier identifies a distinct publication.
        if not short or long.startswith(short):
            return False
        same_subject = a.subject and a.subject == b.subject and shared_dates
        # A channel can prefix a headline or insert an editorial label inside it.
        letters = iter(long)
        expanded = len(short) >= 6 and long.endswith(short[-4:]) and (
            short == (a.suffix if a.title == long else b.suffix) or
            short[:4] == long[:4] and all(c in letters for c in short))
        shared_page = short[:4] == long[:4] and a.pages & b.pages and shared_dates
        if not (expanded or same_subject or shared_page):
            return False
        corroborated = same_subject or shared_page
    if a.lines == b.lines:
        return True
    shorter, longer = sorted((a, b), key=lambda e: len(e.grams))
    overlap = len(shorter.grams & longer.grams)
    # An illustrated abstract can be just the opening paragraphs of the full edition.
    if (dated and same_title and shorter.illustrated and len(shorter.grams) >= 24
            and longer.lines[:len(shorter.lines)] == shorter.lines):
        return True
    # Count distinct passages so repeated greetings cannot establish a match.
    minimum_coverage = 0.15 if corroborated and len(a.opening & b.opening) >= 12 else 0.85
    return overlap >= 40 and overlap >= minimum_coverage * len(shorter.grams)


def merge_announcements(rows):
    by_id, covers = {}, {}
    scopes = defaultdict(list)
    for notice, raw in rows:
        key = notice["id"]
        by_id[key] = notice
        meta = raw.get("metadata") or {}
        cover = safe_url(meta.get("articleCover"), media=True)
        if cover:
            covers[key] = cover
        scopes[notice["gameId"], meta.get("server", "CN"), meta.get("timezone", "Asia/Shanghai")].append(Edition(notice, raw))

    peers = defaultdict(set)
    for entries in scopes.values():
        # Repeated channel footers also establish short or image-led reprints.
        candidates, witnesses = [], defaultdict(set)
        for a, b in combinations(entries, 2):
            if not comparable(a, b):
                continue
            if same_edition(a, b):
                peers[a.id].add(b.id)
                peers[b.id].add(a.id)
            if not (a.day and b.day and a.title == b.title):
                continue
            end = next((i for i, (x, y) in enumerate(zip(a.lines, b.lines)) if x != y), min(len(a.lines), len(b.lines)))
            core = a.lines[:end]
            if sum(map(len, core)) >= 24:
                tails = [(e.channel, e.lines[end:]) for e in (a, b) if e.lines[end:]]
                for tail in tails:
                    witnesses[tail].add((a.title, core))
                candidates.append((a, b, core, tails))
        for a, b, core, tails in candidates:
            if all(any(title != a.title and body != core for title, body in witnesses[tail]) for tail in tails):
                peers[a.id].add(b.id)
                peers[b.id].add(a.id)

    # Every copy must match every other copy, with only one from each channel.
    # Keep ambiguous reposts separate instead of joining them by a chain of partial matches.
    for key, neighbors in peers.items():
        group = neighbors | {key}
        if key != min(group) or not all((peers[k] | {k}) == group for k in neighbors):
            continue
        copies = sorted((by_id[k] for k in group), key=lambda n: (
            not bool(n.get("publishedAt")), n.get("displayUntil", 0),
            n.get("publishedAt") or "", n.get("sourceTier") or "", n["id"]))
        first, *others = copies
        if "displayUntil" in first:
            first = dict(first, displayUntil=min(n["displayUntil"] for n in copies))
        source_fields = ("id", "adapterId", "sourceId", "sourceUrl", "publishedAt", "lastVerifiedAt", "isStale")
        images = {}
        for copy in copies:
            cover = covers.get(copy["id"])
            if cover:
                images.setdefault(cover, {"url": cover, "alt": copy["title"], "sourceUrl": copy["sourceUrl"]})
        for copy in copies:
            for asset in copy.get("assets", []):
                images.setdefault(asset["url"], dict(asset, sourceUrl=copy["sourceUrl"]))
        by_id[first["id"]] = dict(
            first, additionalSources=[{field: copy[field] for field in source_fields} for copy in others],
            assets=list(images.values()), isStale=all(copy["isStale"] for copy in copies),
            lastVerifiedAt=max((copy["lastVerifiedAt"] for copy in copies), key=instant))
        for copy in others:
            del by_id[copy["id"]]
    return list(by_id.values())
