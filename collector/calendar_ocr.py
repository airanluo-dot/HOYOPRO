"""Read calendar poster images; agreement on a date never establishes the event it belongs to."""
import gzip
import hashlib
import io
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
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
