"""Separate named subjects with their own evidence inside official announcements."""
import re
import unicodedata

from .parser import CLOCK_TAG, FOREIGN_ZONE, SCHEDULE_SPAN, TZ, VERSION, _parse_document, code_expiries, instant, short, stable


RECRUIT_TITLE = re.compile(r"「([^」\n]{1,24}测试)」招募(?:正式)?开启[!！。]?$")
RECRUIT_WINDOW = re.compile(
    r"(?m)^[▌【 \t]*(?:测试)?招募时间[】 \t:：]*\n?"
    r"(?P<first>[^\n]+)(?:\n(?P<second>[^\n]+))?"
)
CODE_LINE = re.compile(
    r"(?m)^[✨⭐★* \t]*(?:(?:公测|版本)?前瞻(?:特别)?)?(?:兑换码|礼包码)[ \t]*[：:][ \t]*"
    r"(?P<code>[A-Za-z0-9]{6,32})(?:[，,]\s*兑换可得(?P<reward>[^\n。；;]{1,100})|"
    r"[（(](?P<items>[^\n（）()]{1,100})[）)])?[。 \t]*$"
)
CODE_EXPIRY = re.compile(r"^[*※ \t]*(?:本次)?(?:兑换码|礼包码)(?:有效期|使用期限|有效至|将于)[^\n]{1,120}$")
CODE_BLOCK = re.compile(
    r"(?m)^[*※ \t]*(?:本次|本期)?(?:前瞻(?:特别)?节目|直播)?(?:兑换码|礼包码)"
    r"(?:[（(][^）)\n]{1,60}[）)])?[：:][ \t]*\n"
    r"(?P<codes>(?:[ \t]*[A-Za-z0-9]{6,32}[ \t]*\n){1,12})(?P<expiry>[^\n]{1,140})$")
PRELOAD_CONFIRM = re.compile(r"《[^》\n]{1,40}》预下载现已开启")
PROMO_NAME = re.compile(r"官网活动页(?:面)?参与「([^」\n]{2,40})」活动")
ACTIVITY_WINDOW = re.compile(r"(?m)^[✨⭐★* ▌【\t]*活动时间[】 \t：:]+([^\n]+)")


def _section(raw, now, extra_hosts, kind, title, body, identity=None, **fields):
    # Structured dates or classifications on the parent belong to its own subject.
    metadata = {k: v for k, v in (raw.get("metadata") or {}).items() if k in ("server", "timezone")}
    metadata.update(eventType=kind, **fields)
    scoped = dict(raw, title=title, text=body, metadata=metadata)
    if identity:
        scoped.update(id=stable(raw["id"], kind, identity), images=[])
    notice, events = _parse_document(scoped, now, extra_hosts, False)
    event = events[0] if events else None
    if event:
        event["sourceId"] = str(raw["id"])
        event["sourceText"] = short(body, 400)
    return notice, event


def poster_event(row):
    proof, raw = row["posterCode"], row["raw"]
    code, number = proof["code"], proof["version"]
    body = "兑换码：" + code + "\n" + proof["wording"]
    _, event = _section(raw, row["lastVerifiedAt"], (), "code", number + "版本前瞻兑换码 · " + code,
                        body, code, code=code, version=number)
    if event:
        event.update(assets=[{"url": proof["image"], "alt": "官方兑换码长图"}], expiresEvidenceUrl=raw["url"],
                     firstDiscoveredAt=row["firstDiscoveredAt"], updatedAt=row["updatedAt"],
                     revisionHistory=row["revisions"])
    return event


def _recruitment(raw, now, extra_hosts):
    title, body = raw["title"], raw.get("text") or ""
    name = RECRUIT_TITLE.search(title)
    if not name or f"「{name[1]}」" not in body:
        return None, None
    matches = list(RECRUIT_WINDOW.finditer(body))
    if len(matches) != 1:
        return None, None
    match = matches[0]
    first, second = match["first"].strip(), (match["second"] or "").strip()
    if re.match(r"开始时间[：:]", first) and re.match(r"截止时间[：:]", second):
        end = match.end("second")
    elif SCHEDULE_SPAN.fullmatch(CLOCK_TAG.sub(" ", unicodedata.normalize("NFKC", first)).strip()):
        end = match.end("first")
    else:
        return None, None
    excerpt = body[match.start():end].strip()
    if FOREIGN_ZONE.search(excerpt):
        return None, None
    notice, event = _section(raw, now, extra_hosts, "test", title, excerpt)
    if not event or event.get("reviewRequired") or not all(event[k + "Time"] or event[k + "Date"] for k in ("start", "end")):
        return None, None
    event.update(title="「" + name[1] + "」招募", milestoneKind="test_recruitment")
    notice["description"] = short(body, 210)
    return notice, event


def same_preload_confirmation(a, b):
    proof = a.get("preloadConfirmationText")
    if not proof or proof != b.get("preloadConfirmationText") or a.get("sourceId") == b.get("sourceId"):
        return False
    if any(a.get(k) != b.get(k) for k in ("gameId", "server", "version", "eventType")) or a["eventType"] != "preload":
        return False
    if any(e.get("reviewRequired") or e.get("conflict") for e in (a, b)):
        return False
    for side in ("start", "end"):
        left = a.get(side + "Time") or a.get(side + "Date")
        right = b.get(side + "Time") or b.get(side + "Date")
        if left and right and left != right:
            return False
    dates = [instant(e.get("publishedAt")) for e in (a, b)]
    return all(dates) and dates[0].astimezone(TZ).date() == dates[1].astimezone(TZ).date()


def compound_notice(raw, now, extra_hosts, notice, events):
    meta = raw.get("metadata") or {}
    if (raw.get("sourceTier") not in ("P0", "P1", "P2") or meta.get("derivedSection") or
            meta.get("kind") in ("resource", "homepage") or meta.get("timezone", "Asia/Shanghai") != "Asia/Shanghai"):
        return notice, events
    title, body = raw.get("title") or "", raw.get("text") or ""
    if RECRUIT_TITLE.search(title) and meta.get("eventType") in (None, "test"):
        recruitment_notice, recruitment = _recruitment(raw, now, extra_hosts)
        if recruitment:
            notice = recruitment_notice
            events = [recruitment] + [e for e in events if e["eventId"] != recruitment["eventId"]]

    if "兑换码" in body or "礼包码" in body:
        known = {code for event in events for code in (event.get("codes") or [])}
        version = VERSION.search(title)
        if version and "前瞻" in title:
            for block in CODE_BLOCK.finditer(body):
                expiry = list(code_expiries(raw, block["expiry"]))
                if len(expiry) != 1:
                    continue
                for code in block["codes"].split():
                    if code in known or code.isdigit():
                        continue
                    _, event = _section(raw, now, extra_hosts, "code", version[1]+"版本前瞻兑换码 · "+code,
                                        "兑换码："+code+"\n"+expiry[0][1], code, code=code, version=version[1])
                    if event and instant(event["publishedAt"]) and instant(event["publishedAt"]) <= instant(now):
                        event.update(startCondition="官方已公布兑换码", startConditionMet=True,
                                     startTimePrecision="relative", startTimeConfidence="official",
                                     expiresEvidenceUrl=event["sourceUrl"])
                        events.append(event)
                        known.add(code)
        for match in CODE_LINE.finditer(body):
            code = match["code"]
            reward = (match["reward"] or match["items"] or "").strip()
            if code in known or (not reward and (code.isdigit() or not notice)):
                continue
            excerpt = match[0].strip()
            next_line = body[match.end():].lstrip("\r\n").split("\n", 1)[0]
            if CODE_EXPIRY.fullmatch(next_line):
                excerpt += "\n" + next_line
            _, event = _section(raw, now, extra_hosts, "code", "兑换码 · " + code,
                                excerpt, code, code=code, reward=reward)
            if event:
                events.append(event)
                known.add(code)

    confirmation = PRELOAD_CONFIRM.search(body[:400])
    preloads = [e for e in events if e["eventType"] == "preload"]
    if len(preloads) != 1 or not confirmation:
        return notice, events
    preload, statement = preloads[0], confirmation[0]
    if title.rstrip("！!。") == statement:
        preload["preloadConfirmationText"] = statement
    elif ("预下载" in title and re.search(r"大放送|实物(?:奖品|赠礼)", title) and "实物奖品" in body and
          "预下载时间" not in body):
        names = set(PROMO_NAME.findall(body))
        windows = list(ACTIVITY_WINDOW.finditer(body))
        if len(names) == len(windows) == 1:
            name, window = names.pop(), windows[0]
            _, promo = _section(raw, now, extra_hosts, "web", "「" + name + "」网页活动",
                                window[0] + "\n" + PROMO_NAME.search(body)[0], name)
            if promo and not promo.get("reviewRequired") and (promo["endTime"] or promo["endDate"]):
                # Keep independently stated preload boundaries in the rest of the notice.
                remaining = body[:window.start()] + body[window.end():]
                _, confirmed = _section(raw, now, extra_hosts, "preload", statement, remaining)
                if confirmed:
                    confirmed["preloadConfirmationText"] = statement
                    confirmed["sourceText"] = statement + (" · " + confirmed["originalTimeText"] if confirmed.get("originalTimeText") else "")
                    events = [confirmed if e is preload else e for e in events] + [promo]
    return notice, events
