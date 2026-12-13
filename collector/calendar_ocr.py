"""Read calendar poster images; agreement on a date never establishes the event it belongs to."""
import gzip
import hashlib
import io
import json
import re
import shutil
import subprocess
import tempfile
from http.client import HTTPException
from pathlib import Path
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .parser import instant, news_display_until

CANDIDATE = re.compile(r'活动日历|活动一览|活动速递|活动日程|版本日历|活动速览|日程表|活动时刻表|版本日程')
DATE = re.compile(r'(?:20\d{2}[./年-])?\d{1,2}\s*[月./-]\s*\d{1,2}(?:日)?(?:\s+\d{1,2}[:：]\d{2})?')
MEDIA = {'upload-bbs.miyoushe.com','fastcdn.mihoyo.com','sdk-webstatic.mihoyo.com','webstatic.mihoyo.com','uploadstatic.mihoyo.com','launcher-webstatic.mihoyo.com','i1.ytimg.com','i2.ytimg.com','i3.ytimg.com','i4.ytimg.com','i.ytimg.com','act-webstatic.mihoyo.com','fastcdn.hoyoverse.com'}


def valid_image_url(url):
    try:
        u = urlsplit(url)
        return u.scheme == 'https' and u.hostname in MEDIA and not u.username and not u.password and u.port in (None,443)
    except ValueError:
        return False


class MediaRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not valid_image_url(newurl):
            raise ValueError('image redirect outside official CDN')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def read_image(url):
    from PIL import Image
    if not valid_image_url(url):
        raise ValueError('unknown image host')
    with build_opener(MediaRedirect()).open(Request(url, headers={'User-Agent':'HOYOPRO/1.0'}), timeout=12) as response:
        data = response.read(12_000_001)
    if len(data) > 12_000_000:
        raise ValueError('image too large')
    with Image.open(io.BytesIO(data)) as image:
        if image.width * image.height > 28_000_000:
            raise ValueError('image dimensions exceed budget')
        return image.convert('RGB')


def download_poster(url):
    for delay in (1, 3, None):
        try:
            return read_image(url)
        except HTTPError as exc:
            retry_after = exc.headers is not None and exc.headers.get('Retry-After') is not None
            if delay is None or retry_after or exc.code not in (408, 500, 502, 503, 504):
                raise
            exc.close()
        except (URLError, TimeoutError, ConnectionError):
            if delay is None:
                raise
        sleep(delay)


def engine():
    if shutil.which('tesseract'):
        langs = subprocess.run(['tesseract','--list-langs'], capture_output=True, text=True, timeout=8)
        if 'chi_sim' in langs.stdout.split():
            return 'tesseract'
    try:
        import Vision  # optional macOS framework binding
        return 'vision'
    except ImportError:
        return None


def recognize(path, name, second_pass):
    if name == 'tesseract':
        mode = '11' if second_pass else '6'
        return subprocess.run(['tesseract',str(path),'stdout','-l','chi_sim+eng','--psm',mode], capture_output=True, text=True, check=True, timeout=40).stdout
    import Foundation
    import Vision
    req = Vision.VNRecognizeTextRequest.alloc().init()
    req.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
    req.setRecognitionLanguages_(['zh-Hans','en-US'])
    req.setUsesLanguageCorrection_(not second_pass)
    data = Foundation.NSData.dataWithContentsOfFile_(str(path.resolve()))
    handle = Vision.VNImageRequestHandler.alloc().initWithData_options_(data, Foundation.NSDictionary.dictionary())
    ok, error = handle.performRequests_error_([req], None)
    if not ok:
        raise ValueError(str(error))
    return '\n'.join(item.topCandidates_(1)[0].string() for item in req.results() if item.topCandidates_(1))


def dates(text):
    return {re.sub(r'\s+', '', d).replace('：',':') for d in DATE.findall(text)}


def agreed_code(readings, deadline):
    """Require the same labelled card, article deadline and unambiguous token in two passes."""
    tokens = re.compile(r"(?<![A-Za-z0-9])[A-Z0-9]{6,32}(?![A-Za-z0-9])")
    sets = [{s for s in tokens.findall(text) if re.search("[A-Z]", s) and re.search("[0-9]", s)}
            for text in readings]
    agreed = {s for group in sets for s in group if sum(s in other for other in sets) >= 2}
    if len(agreed) != 1:
        return None
    code, = agreed
    text = "\n".join(readings)
    date = rf"(?<!\d)0?{deadline.month}\s*[月./-]\s*0?{deadline.day}(?!\d)"
    if (not re.search(date, text) or deadline.strftime("%H:%M:%S") not in text or
            not any("兑换码" in line and code in line for line in readings)):
        return None
    return code


def poster_code(url, deadline):
    # Issuers often put the redemption card at the foot of a long recap. Bound OCR
    # cost and require exact agreement across the original and high-contrast reads.
    im = download_poster(url)
    width, height = im.size
    panel = im.crop((0, max(0, height - width * 3 // 2), width, height)).convert("L")
    panel.thumbnail((1600, 2400))
    readings = []
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "code.png"
        for scale in (1, .75):
            gray = panel if scale == 1 else panel.resize(tuple(round(n * scale) for n in panel.size))
            for contrast in (False, True):
                image = gray.point(lambda v: 0 if v >= 160 else 255) if contrast else gray
                image.save(path)
                readings.append(recognize(path, "tesseract", contrast))
    return agreed_code(readings, deadline)


def recover_poster_codes(registry, state, now):
    """Historical fallback only. A poster alone cannot make a code redeemable."""
    from .broadcast import recap, version
    from .parser import code_expiries
    feeds = {(g["id"], s["id"]) for g in registry if any(a.get("type") == "livestream" for a in g["sources"])
             for s in g["sources"] if s.get("type") == "cms"}
    known = {(e["gameId"], e.get("version")) for row in state["records"].values()
             for e in row["events"] if e.get("code")}
    for row in state["records"].values():
        raw = row["raw"]
        if ((raw["gameId"], raw["sourceId"]) not in feeds or "posterCode" in row or not raw.get("images")
                or now.timestamp() * 1000 > news_display_until(row) or not recap(raw)):
            continue
        number = version(raw["title"])
        if not number or (raw["gameId"], number) in known:
            continue
        evidence = list(code_expiries(raw, raw["text"]))
        if len(evidence) != 1 or evidence[0][0][0] != "second":
            continue
        deadline = instant(evidence[0][0][1])
        url = raw["images"][-1]
        if not deadline or deadline > now or not valid_image_url(url):
            continue
        try:
            if engine() != "tesseract":
                continue
            code = poster_code(url, deadline)
        except (ImportError, ValueError, OSError, HTTPException, subprocess.SubprocessError) as exc:
            print("Poster OCR deferred:", type(exc).__name__)
            continue
        # Cached on the source row, automatically invalidated on a content change.
        row["posterCode"] = dict(code=code, image=url, wording=evidence[0][1], version=number) if code else None
        if code:
            known.add((raw["gameId"], number))


def run(state_dir=Path('state'), api=Path('public/data/v1'), budget=4):
    state = json.loads(gzip.decompress((state_dir/'records.json.gz').read_bytes()))
    previous = state_dir/'calendar-ocr.json'
    cached = json.loads(previous.read_text()) if previous.exists() else {}
    name = engine()
    records = []
    head = json.loads((api/'status.json').read_bytes())
    generated = instant(head['generatedAt']).timestamp() * 1000
    docs = [r['raw'] for r in state['records'].values() if CANDIDATE.search(r['raw']['title']) and generated <= news_display_until(r)]
    docs.sort(key=lambda r:r.get('publishedAt') or '', reverse=True)
    for doc in docs[:30]:
        for url in doc.get('images', [])[:8]:
            if not valid_image_url(url):
                continue
            key = hashlib.sha256(('v1:'+url).encode()).hexdigest()
            if key not in cached and budget and name:
                budget -= 1
                try:
                    from PIL import ImageOps
                    im = read_image(url)
                    im.thumbnail((2000,6500))
                    with tempfile.TemporaryDirectory() as tmp:
                        path = Path(tmp)/'calendar.png'
                        im.save(path)
                        first = recognize(path,name,False)
                        ImageOps.autocontrast(im.convert('L')).save(path)
                        second = recognize(path,name,True)
                    cached[key] = {'engine':name,'agreedDateText':sorted(dates(first) & dates(second))[:60], 'text':first[:8000]}
                except Exception as exc:
                    print('OCR deferred:', type(exc).__name__)
            audit = cached.get(key,{})
            records.append({'gameId':doc['gameId'],'title':doc['title'],'sourceUrl':doc['url'],'imageUrl':url,
                            'state':'needs_event_confirmation' if key in cached else 'awaiting_ocr',
                            'agreedDateText':audit.get('agreedDateText',[])})
    keep = {hashlib.sha256(('v1:'+r['imageUrl']).encode()).hexdigest() for r in records}
    saved = {k:v for k,v in cached.items() if k in keep}
    previous.write_text(json.dumps(saved,ensure_ascii=False))
    report = {k:head[k] for k in ('schemaVersion','snapshotId','generatedAt','lastVerifiedAt')}
    report.update(engine=name,images=records)
    (api/'calendar-images.json').write_text(json.dumps(report,ensure_ascii=False))
    print(f'{len(records)} calendar image references; {len(saved)} recognized; current OCR engine {name}')

if __name__ == '__main__':
    run()
