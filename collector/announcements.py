"""Group full-text copies of one announcement across official channels."""
from collections import defaultdict
from datetime import timedelta
import unicodedata
from os.path import commonprefix

from .parser import instant, safe_url


REPOST_WINDOW = timedelta(minutes=15)


def normalized(text):
    return " ".join(unicodedata.normalize("NFKC", text).split())


def paragraphs(text):
    lines = [value for line in text.splitlines() if (value := normalized(line))]
    ends = set()
    offset = 0
    for line in lines:
        offset += len(line)
        ends.add(offset)
        offset += 1
    return " ".join(lines), ends


def compare_bodies(left, right, title):
    a, a_ends = left
    b, b_ends = right
    if not a or not b:
        return None
    if a == b:
        return (a, "", "") if a != title else None

    # Ignore only entire trailing paragraphs. A common opening or a truncated
    # excerpt is insufficient unless both remaining tails are independently attested.
    limit = len(commonprefix((a, b)))
    end = max((n for n in a_ends & b_ends if n <= limit), default=0)
    # Repeated headlines in the body do not make two otherwise identical articles independent.
    core = a[:end].removeprefix(title + " ")
    if len(core) < 24 or core == title:
        return None
    return core, a[end:].strip(), b[end:].strip()


def merge_announcements(rows):
    by_id = {}
    by_title = defaultdict(list)
    covers = {}
    for notice, raw in rows:
        key = notice["id"]
        by_id[key] = notice
        cover = safe_url((raw.get("metadata") or {}).get("articleCover"), media=True)
        if cover:
            covers[key] = cover
        stamp = instant(notice.get("publishedAt"))
        if stamp:
            # Use the full title and body, never the shortened presentation fields.
            title = normalized(raw["title"])
            by_title[notice["gameId"], title].append((stamp, key, raw.get("text") or ""))

    candidates = []
    witnesses = defaultdict(set)
    for (game, title), entries in by_title.items():
        if len(entries) < 2:
            continue
        entries.sort()
        bodies = {key: paragraphs(text) for _, key, text in entries}
        for i, (stamp, key, _) in enumerate(entries):
            source = by_id[key]["adapterId"]
            for later, other, _ in entries[i + 1:]:
                if later - stamp > REPOST_WINDOW:
                    break
                other_source = by_id[other]["adapterId"]
                if source == other_source:
                    continue
                comparison = compare_bodies(bodies[key], bodies[other], title)
                if comparison is None:
                    continue
                core, tail, other_tail = comparison
                evidence = (title, core)
                tails = [(game, adapter, text) for adapter, text in
                         ((source, tail), (other_source, other_tail)) if text]
                for suffix in tails:
                    witnesses[suffix].add(evidence)
                candidates.append((key, other, evidence, tails))

    peers = defaultdict(set)
    for key, other, (title, core), tails in candidates:
        # A second title that reuses the first article's copy is not independent evidence.
        if all(any(t != title and body != core for t, body in witnesses[suffix]) for suffix in tails):
            peers[key].add(other)
            peers[other].add(key)

    # Every copy must match every other copy, with only one from each channel.
    # Keep ambiguous reposts separate instead of joining them by a chain of partial matches.
    for key, neighbors in peers.items():
        group = neighbors | {key}
        if key != min(group) or not all((peers[k] | {k}) == group for k in neighbors):
            continue
        copies = sorted((by_id[k] for k in group), key=lambda n: (
            instant(n["publishedAt"]), n.get("sourceTier") or "", n["id"]))
        first, *others = copies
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
