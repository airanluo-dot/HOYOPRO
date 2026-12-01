"""Reconcile official banner windows without equating a recurring banner name with a run."""
import copy
import re
import unicodedata
from collections import defaultdict
from datetime import date

from .parser import SCHEDULE_SPAN, instant, safe_url, short, window_fields

FIVE_STARS = re.compile(r"(?:限定\s*)?(?:5|五)星(角色|武器)\s*((?:「[^」\n]{1,80}」[、\s]*)+)")
WEAPON_TYPE = re.compile(r"^(?:单手剑|双手剑|长柄武器|法器|弓)[·•]")
SUMMARY_TITLE = re.compile(r"^(?:《原神》)?\s*(\d+(?:\.\d+)+)版本活动祈愿预告(第[一二三四五六七八九十\d]+期)$")
SHORT_WISH = re.compile(r"(?:「([^」\n]{1,50})」|([^「」：:\n]{1,50}))[：:]\s*"
                        r"((?:「[^」\n]{1,80}」[、\s]*)+)概率\s*UP[！!。]?", re.I)
BOUNDARIES = ("startTime", "startDate", "endTime", "endDate", "startCondition", "version", "phase")
EVIDENCE = ("sourceUrl", "sourceId", "sourceTier", "sourceText", "publishedAt", "lastVerifiedAt",
            "startTimeConfidence", "endTimeConfidence", "startTimePrecision", "endTimePrecision", *BOUNDARIES)
PRECISION = {"day":1, "hour":2, "minute":3, "second":4}


def normalized(value):
    return unicodedata.normalize("NFKC", value).strip()


def promoted_five(text):
    """Use the explicit five-star probability statement. The epithet and element belong to the name."""
    roles = {"角色": set(), "武器": set()}
    for line in text.splitlines():
        if not re.search(r"概率.{0,8}提升", line) or len(line) > 900:
            continue
        for group in FIVE_STARS.finditer(normalized(line)):
            for quoted in re.findall(r"「([^」]+)」", group[2]):
                name = WEAPON_TYPE.sub("", quoted) if group[1] == "武器" else quoted
                roles[group[1]].add(name)
    return roles


def genshin_wish_name(title, body):
    """A shortened UP headline must identify the same named wish and featured items in its body."""
    heading = SHORT_WISH.fullmatch(normalized(title))
    if not heading:
        return None
    name = heading[1] or heading[2]
    if not re.search("「" + re.escape(name) + "」(?:活动)?祈愿", normalized(body)):
        return None
    roles = promoted_five(body)
    names = re.findall(r"「([^」]+)」", heading[3])
    if set(names) == roles["角色"] or {WEAPON_TYPE.sub("", n) for n in names} == roles["武器"]:
        return name
    return None


def summary(raw):
    title = SUMMARY_TITLE.fullmatch(raw["title"].strip())
    if raw.get("gameId") != "genshin" or not title or raw.get("sourceTier") not in ("P0", "P1", "P2"):
        return None
    if not safe_url(raw.get("url")):
        return None
    body = normalized(raw.get("text", ""))
    lines = [line for line in body.splitlines() if re.match(r"^\s*本期活动祈愿时间为", line)]
    if len(lines) != 1:
        return None
    span = re.split(r"本期活动祈愿时间为\s*", lines[0], maxsplit=1)[1]
    match = SCHEDULE_SPAN.match(span)
    if not match:
        return None
    fields = window_fields(raw, match) or {}
    if not fields.get("endTime") or not (fields.get("startTime") or fields.get("startDate")):
        return None
    roster = promoted_five(body[:950])
    if not (roster["角色"] or roster["武器"]):
        return None
    quote = next((line for line in body.splitlines() if FIVE_STARS.search(line) and "概率" in line), "")
    return dict(fields, version=title[1], phase=title[2], roster=roster, gameId="genshin",
                server=(raw.get("metadata") or {}).get("server", "CN"), sourceUrl=raw["url"], sourceId=raw["id"],
                sourceTier=raw["sourceTier"], sourceText=short(lines[0] + " " + quote, 460), publishedAt=raw.get("publishedAt"),
                lastVerifiedAt=raw.get("lastVerifiedAt"), isStale=bool(raw.get("isStale")))


def day(value):
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except (ValueError, TypeError):
        return None


def close_to_open(publication, banner):
    published = day(publication)
    opened = day(banner.get("startTime") or banner.get("startDate"))
    return bool(published and opened and -10 <= (published - opened).days <= 2)


def same_endpoint(a, b, side):
    x, y = a.get(side+"Time"), b.get(side+"Time")
    if x and y:
        return instant(x) == instant(y)
    x, y = day(x or a.get(side+"Date")), day(y or b.get(side+"Date"))
    return bool(x and y and x == y)


def comparable_phase(event, phase):
    if event["server"] != phase["server"] or (event.get("version") and event["version"] != phase["version"]):
        return False
    if event.get("phase") and event["phase"] != phase["phase"]:
        return False
    if same_endpoint(event, phase, "start") or same_endpoint(event, phase, "end"):
        return True
    # An explicit known, disjoint interval is another occurrence even if publication is near.
    old_start = day(event.get("startTime") or event.get("startDate"))
    old_end = day(event.get("endTime") or event.get("endDate"))
    new_start = day(phase.get("startTime") or phase.get("startDate"))
    new_end = day(phase.get("endTime") or phase.get("endDate"))
    if (old_end and new_start and old_end < new_start) or (old_start and new_end and old_start > new_end):
        return False
    return close_to_open(event.get("publishedAt"), phase) or (
        bool(event.get("phase")) and event.get("phase") == phase["phase"] and event.get("version") == phase["version"])


def add_evidence(target, source):
    ref = {k:source.get(k) for k in EVIDENCE}
    known = {(r.get("sourceUrl"), r.get("sourceId")) for r in target["additionalSources"]}
    if (ref["sourceUrl"],ref["sourceId"]) not in known and ref["sourceId"] != target.get("sourceId"):
        target["additionalSources"].append(ref)


def apply_window(target, other):
    for side in ("start", "end"):
        existing = target.get(side+"Time") or target.get(side+"Date")
        supplied = other.get(side+"Time") or other.get(side+"Date")
        if not supplied:
            continue
        if existing and not same_endpoint(target,other,side):
            target["conflict"] = True
            target[side+"TimeConfidence"] = "unverified"
        elif (not existing or (target.get(side+"TimeConfidence") != "unverified" and
                other.get(side+"TimeConfidence") in ("official","official_rule") and
                PRECISION.get(other.get(side+"TimePrecision"),0) > PRECISION.get(target.get(side+"TimePrecision"),0))):
            for field in ("Time", "Date", "TimeConfidence", "TimePrecision"):
                target[side+field] = other.get(side+field)
    for key in ("version", "phase", "startCondition"):
        if not target.get(key) and other.get(key):
            target[key]=other[key]
    for side in ("start","end"):
        if (target.get(side+"Time") or target.get(side+"Date") or target.get(side+"Condition")) and target.get(side+"TimeConfidence") in ("official","official_rule"):
            target.pop(side+"EvidenceState",None)


def add_summary(event, raw, phases):
    if not raw or not phases or "集录祈愿" in event["title"]:
        return
    individual = promoted_five(raw.get("text",""))
    # One featured character banner can be one of the two separate character banners
    # in a combined announcement. The weapon banner's entire featured five-star set must match.
    if bool(individual["角色"]) == bool(individual["武器"]):
        return
    roles = individual["角色"] or individual["武器"]
    if individual["角色"] and len(roles) != 1:
        return
    matches=[]
    for phase in phases:
        matching_roster = roles <= phase["roster"]["角色"] if individual["角色"] else roles == phase["roster"]["武器"]
        if matching_roster and comparable_phase(event,phase):
            matches.append(phase)
    if len({(p["version"],p["phase"]) for p in matches}) != 1:
        return
    # Different official claims about the same roster/phase remain visible as a conflict.
    had_evidence = bool(event.get("originalTimeText"))
    for match in matches:
        add_evidence(event,match)
        apply_window(event,match)
    if matches and not had_evidence:
        event["originalTimeText"]=matches[0]["originalTimeText"]
        event["windowEvidenceUrl"]=matches[0]["sourceUrl"]
        event["windowEvidenceText"]=matches[0]["sourceText"]
        if all(p.get("isStale") for p in matches):
            event["isStale"]=True


def attach_selectable(event, raw):
    """A Chronicled Wish offers a chosen target. Its whole roster is not unconditionally UP."""
    if event["gameId"] != "genshin" or "集录祈愿" not in event["title"] or not raw:
        return
    body=raw.get("text","")
    if "自主选择并定轨" not in body:
        return
    for line in body.splitlines():
        if "限时登场" not in line:
            continue
        for group in FIVE_STARS.finditer(normalized(line)):
            field="selectableCharacters" if group[1]=="角色" else "selectableEquipment"
            event[field]=list(dict.fromkeys(re.findall(r"「([^」]+)」",group[2])))


def identity(e, raw):
    title=normalized(e["title"])
    if e["gameId"]=="genshin":
        matched=re.match(r"^(?:《原神》\s*)?「([^」]+)」(?:活动|集录)?祈愿",title)
        title=matched[1] if matched else genshin_wish_name(title, (raw or {}).get("text", ""))
        if not title: return None
    elif e["gameId"]=="starrail":
        if not re.fullmatch(r"「[^」]+」(?:角色|光锥)跃迁",title):
            return None
    else:
        return None
    chars=tuple(sorted(normalized(n) for n in e.get("upCharacters",[]) if isinstance(n,str)))
    gear=tuple(sorted(normalized(n) for n in e.get("upEquipment",[]) if isinstance(n,str)))
    selection=(tuple(sorted(e.get("selectableCharacters",[]))),tuple(sorted(e.get("selectableEquipment",[]))))
    if not (chars or gear or all(selection)):
        return None
    return (e["gameId"],e["server"],title,chars,gear,selection)


def same_run(a,b):
    if any(a.get(k) and b.get(k) and a[k]!=b[k] for k in ("version","phase")):
        return False
    a_start=instant(a.get("startTime")); a_end=instant(a.get("endTime"))
    b_start=instant(b.get("startTime")); b_end=instant(b.get("endTime"))
    if (a_end and b_start and a_end <= b_start) or (b_end and a_start and b_end <= a_start):
        return False
    shared_phase = a.get("version") and a["version"]==b.get("version") and a.get("phase") and a["phase"]==b.get("phase")
    common_end, common_start = same_endpoint(a,b,"end"),same_endpoint(a,b,"start")
    same_condition = a.get("startCondition") and a["startCondition"]==b.get("startCondition")
    if a["adapterId"] == b["adapterId"]:
        # Separate Star Rail phase bulletins repeat a version-long warp. A second post
        # from the same portal needs both boundaries, not merely a nearby publication.
        if (a["gameId"] != "starrail" or a["sourceId"] == b["sourceId"] or not a.get("version")
                or a["version"] != b.get("version") or not a_end or a_end != b_end):
            return False
        if (a.get("startCondition") and b.get("startCondition") and not same_condition) or any(
            e.get(side + "TimeConfidence") not in ("official", "official_rule")
            for e in (a, b) for side in ("start", "end")
        ):
            return False
        if (a.get("startTime") or a.get("startDate")) and (b.get("startTime") or b.get("startDate")):
            return common_start
        return bool(same_condition)
    if shared_phase or (common_end and (common_start or same_condition or a.get("version") and a["version"]==b.get("version"))):
        return True
    if common_start and a.get("endTime") and b.get("endTime"):
        # Same exact starting instant and roster can establish the identity even when end times disagree.
        return bool(a.get("startTime") and b.get("startTime") and (a.get("version")==b.get("version") or same_condition))
    if (a.get("endTime") or a.get("endDate")) and (b.get("endTime") or b.get("endDate")):
        return False
    return (close_to_open(a.get("publishedAt"),b) or close_to_open(b.get("publishedAt"),a))


def absorb(lead, witness):
    add_evidence(lead,witness)
    for source in witness["additionalSources"]:
        add_evidence(lead,source)
    apply_window(lead,witness)
    for asset in witness.get("editorialAssets", []):
        # These bindings were verified by bind_event_art against this exact witness.
        # Unqualified announcement images and generic game artwork are never promoted.
        if asset not in lead.setdefault("editorialAssets", []):
            lead["editorialAssets"].append(copy.deepcopy(asset))
    for key in ("selectableCharacters", "selectableEquipment", "choicePoolItems"):
        if witness.get(key) and not lead.get(key):
            lead[key]=list(witness[key])
    if witness.get("conflict") or witness.get("reviewRequired"):
        lead["conflict"]=True
    lead["isStale"]=lead["isStale"] and witness["isStale"]
    checked = [v for v in (lead.get("lastVerifiedAt"),witness.get("lastVerifiedAt")) if instant(v)]
    if checked:
        lead["lastVerifiedAt"]=max(checked,key=instant)


def reconcile_banners(events, raw_documents):
    """Return a per-game event list; leave notices and the caller's source evidence unmodified."""
    rows=list(raw_documents)
    by_source={raw["id"]:raw for raw in rows}
    phases=[p for raw in rows if raw.get("gameId")=="genshin" and (p:=summary(raw))]
    grouped=defaultdict(list)
    out=[]
    for original in events:
        if original["eventType"]!="banner" or original["gameId"] not in ("genshin","starrail"):
            out.append(original)
            continue
        event=copy.deepcopy(original)
        raw=by_source.get(event["sourceId"])
        attach_selectable(event,raw)
        key=identity(event,raw)
        if not key:
            out.append(event)
            continue
        if event["gameId"]=="genshin":
            add_summary(event,raw,phases)
        grouped[key].append(event)
    for members in grouped.values():
        clusters=[]
        # Establish dated occurrences first; ambiguous undated notices are never assigned to the first match.
        for event in sorted(members,key=lambda e:(not bool(e.get("endTime") or e.get("endDate")),e.get("sourceTier") or "P9",e["eventId"])):
            compatible=[]
            for group in clusters:
                if any(other.get(k) and event.get(k) and other[k]!=event[k] for other in group for k in ("version","phase")):
                    continue
                dated=any(other.get("endTime") or other.get("endDate") for other in group)
                # Each undated witness must independently match the same dated occurrence.
                if all(same_run(other,event) for other in group
                       if not dated or other.get("endTime") or other.get("endDate") or other["adapterId"] == event["adapterId"]):
                    compatible.append(group)
            if len(compatible)==1:
                compatible[0].append(event)
            else:
                clusters.append([event])
        for group in clusters:
            group.sort(key=lambda e:(e.get("sourceTier") or "P9",e["eventId"]))
            lead=group[0]
            for witness in group[1:]:
                absorb(lead,witness)
            out.append(lead)
    return out
