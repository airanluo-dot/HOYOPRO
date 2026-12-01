"""Read one publisher-labelled supply table belonging to a single Honkai Impact supply."""
import hashlib
import json
import os
import re
import subprocess
import tempfile
import unicodedata
from datetime import date
from http.client import HTTPException
from pathlib import Path
from urllib.parse import urlsplit

from .banner_windows import same_endpoint
from .calendar_ocr import engine, read_image, recognize, valid_image_url
from .parser import SCHEDULE_SPAN, window_fields


SECTION = re.compile(r"^={3,}([^=\n]+?)={3,}\s*$", re.M)
UPDATE = r"\d{1,2}\.\d{1,2}版本更新后"
DAY = r"(?:20\d{2}年)?\d{1,2}月\d{1,2}日"
CLOCK = r"(?:[01]?\d|2[0-3]):[0-5]\d"
CELL = re.compile(r"补给时间(?P<start>" + UPDATE + r"|" + DAY + r"(?:\(周[一二三四五六日天]\))?" + CLOCK +
                  r")(?P<separator>[~～—–-])?(?P<day>" + DAY + r")\(周(?P<weekday>[一二三四五六日天])\)(?P<clock>" + CLOCK + r")")


def read_table(image, name):
    from PIL import Image, ImageOps

    # This published layout has a time column at left, with the item columns to its right.
    # Other layouts, multi-row tables and missing labels will fail the full-cell check.
    if image.width < 240 or image.height < 100 or not 1.5 < image.width / image.height < 6:
        return []
    column = image.crop((4, 4, image.width // 3 - 4, image.height - 4)).convert("L")
    column = ImageOps.autocontrast(column)
    column.thumbnail((750, 850))
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "column.png"
        readings = []
        column.resize((column.width * 3, column.height * 3), Image.Resampling.LANCZOS).save(path)
        for second in (False, True):
            text = recognize(path, name, second)
            if len(text) > 360:
                return []
            readings.append(text)
        return readings


def table_readings(url):
    directory = os.environ.get("HOYO_HTTP_CACHE")
    immutable_name = re.fullmatch(r"[0-9a-f]{32,64}(?:_\d+)?\.png", Path(urlsplit(url).path).name)
    cache = Path(directory) / ("supply-v1-" + hashlib.sha256(url.encode()).hexdigest() + ".json") if directory and immutable_name else None
    if cache and cache.is_file():
        try:
            readings = json.loads(cache.read_text())
            if isinstance(readings, list) and all(isinstance(r, str) for r in readings):
                return readings
        except (OSError, ValueError):
            pass
    try:
        name = engine()
        if not name:
            return []
        readings = read_table(read_image(url), name)
        if cache:
            cache.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(mode="w", dir=cache.parent, delete=False) as out:
                json.dump(readings, out, ensure_ascii=False)
            os.replace(out.name, cache)
        return readings
    except (OSError, ValueError, RuntimeError, ImportError, HTTPException, subprocess.SubprocessError):
        return []


def supply_table_metadata(game_id, title, parts, positions):
    if game_id != "honkai3" or "补给" not in title or not positions:
        return {}
    body = "".join(parts)
    sections = [m for m in SECTION.finditer(body) if "补给" in m[1]]
    if len(sections) != 1:
        return {}
    section = sections[0]
    next_section = SECTION.search(body, section.end())
    supply = body[section.end(): next_section.start() if next_section else len(body)]
    if re.search(r"补给轮替(?:分为.{1,4}期|时间如下)|第[一1]期[\s\S]*第[二2]期", supply):
        return {}
    # An explicit named supply must agree with the dedicated article title.
    name = re.search(r"「([^」]+)」", section[1])
    if name and name[1] not in title:
        return {}
    candidates = []
    for position, url, _ in positions:
        before, after = "".join(parts[:position]), "".join(parts[position:])
        if not valid_image_url(url) or not re.search(r"(?:^|\n)\s*>>\s*补给信息\s*$", before):
            continue
        if not re.match(r"\s*>>\s*补给规则(?:\s|$)", after):
            continue
        if section.end() > len(before) or SECTION.search(before[section.end():]):
            continue
        candidates.append(url)
    if len(candidates) != 1:
        return {}
    url = candidates[0]
    return {"supplyTable": {"title": title, "section": section[1].strip(), "imageUrl": url,
                            "columnReadings": table_readings(url)}}


def agreed_window(readings, event):
    if len(readings) != 2:
        return None
    matches = [CELL.fullmatch(re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))) for text in readings]
    if not all(matches) or not any(m["separator"] for m in matches):
        return None
    first, second = matches
    if first.group("start","day","weekday","clock") != second.group("start","day","weekday","clock"):
        return None
    # Independent weekday and publication-year checks catch plausible-looking digit errors.
    start = re.sub(r"\(周[一二三四五六日天]\)", " ", first["start"])
    span = SCHEDULE_SPAN.fullmatch(start + " ~ " + first["day"] + " " + first["clock"])
    fields = window_fields(event, span) if span else None
    if not fields or not fields.get("endTime"):
        return None
    end = date.fromisoformat(fields["endTime"][:10])
    if "一二三四五六日"[end.weekday()] != first["weekday"].replace("天", "日"):
        return None
    if not re.fullmatch(UPDATE, first["start"]):
        if not fields.get("startTime") or fields["startTime"] >= fields["endTime"]:
            return None
        start_weekday = re.search(r"\(周([一二三四五六日天])\)", first["start"])
        start_day = date.fromisoformat(fields["startTime"][:10])
        if start_weekday and "一二三四五六日"[start_day.weekday()] != start_weekday[1].replace("天", "日"):
            return None
    quote = "补给时间：" + first["start"] + " ~ " + first["day"] + "（周" + first["weekday"] + "）" + first["clock"]
    return fields, quote


def apply_supply_table(event, raw):
    evidence = (raw.get("metadata") or {}).get("supplyTable")
    if not evidence or not (event["title"] == evidence.get("title") == raw["title"]) or not valid_image_url(evidence.get("imageUrl", "")):
        return
    event["supplyTableImageUrl"] = evidence["imageUrl"]
    result = agreed_window(evidence.get("columnReadings", []), event)
    if not result:
        return
    fields, quote = result
    event.update(windowEvidenceUrl=evidence["imageUrl"], windowEvidenceText=quote)
    # Text and table are two pieces of evidence. A disagreement must remain visible.
    for side in ("start", "end"):
        old = event.get(side + "Time") or event.get(side + "Date")
        new = fields.get(side + "Time") or fields.get(side + "Date")
        if old and new and not same_endpoint(event, fields, side):
            event.update(conflict=True)
            event[side + "TimeConfidence"] = "unverified"
            return
    if (event.get("startCondition") and fields.get("startCondition") and event["startCondition"] != fields["startCondition"]) or (
            event.get("version") and fields.get("startCondition") and fields["startCondition"] != event["version"] + "版本更新后"):
        event.update(conflict=True, startTimeConfidence="unverified")
        return
    # Retain an independently proven, more precise text boundary alongside the table.
    for side in ("start", "end"):
        if (event.get(side + "Time") or event.get(side + "Date")) and not (fields.get(side + "Time") or fields.get(side + "Date")):
            for suffix in ("TimeConfidence", "TimePrecision", "Date"):
                fields.pop(side + suffix, None)
        elif fields.get(side + "Time"):
            event[side + "Date"] = None
    event.update(fields, originalTimeText=quote)
    event.pop("endEvidenceState", None)
