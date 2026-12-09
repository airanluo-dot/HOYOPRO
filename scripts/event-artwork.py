"""Cache official event illustrations with explicit identity and choose a legible aspect ratio."""
import hashlib
import json
import math
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import sleep
from urllib.error import HTTPError, URLError
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from collector.calendar_ocr import read_image, valid_image_url
from PIL import Image, ImageOps
from palette import themed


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


def run():
    output = Path('public/assets')
    path = output/'events.json'
    previous = json.loads(path.read_text()) if path.exists() else {}
    events = json.loads(Path('public/data/v1/events.json').read_bytes())['events']
    candidates, for_event = {}, {}
    for event in events:
        if event.get('status') not in ('active','upcoming') or event.get('isStale'):
            continue
        eid = event['eventId']
        for asset in event.get('editorialAssets', []):
            url = asset['url']
            if not valid_image_url(url) or not asset.get('sourceUrl') or not asset.get('evidence'):
                continue
            urls = for_event.setdefault(eid, {})
            rank = int(asset.get('method') == 'version_preview_cover')
            if url in urls:
                urls[url] = min(rank, urls[url])
                continue
            urls[url] = rank
            group = candidates.setdefault(url, {'source':asset['sourceUrl'],'eventIds':[]})
            group['eventIds'].append(eid)

    def convert(item):
        url, group = item
        stem = 'event-'+hashlib.sha256(url.encode()).hexdigest()[:16]
        large, small = stem+'.webp', stem+'-small.webp'
        entry = dict(src='assets/'+large,small='assets/'+small,source=group['source'],
                     hasText=True,eventIds=sorted(group['eventIds']),preferredFor=[])
        try:
            if url in previous and all((output/f).is_file() for f in (large,small)):
                with Image.open(output/large) as image:
                    entry.update(width=image.width,height=image.height)
                return url, themed(dict(previous[url], **entry), output/large)
            img = download_poster(url)
            if min(img.size) < 64:
                return url,None
            with TemporaryDirectory(dir=output) as staging:
                for name,width,height in ((large,1600,2200),(small,800,1400)):
                    thumb=ImageOps.contain(img,(min(img.width,width),min(img.height,height)),Image.Resampling.LANCZOS)
                    thumb.save(Path(staging)/name,format='WEBP',quality=84,method=4)
                    if name==large:
                        entry.update(width=thumb.width,height=thumb.height)
                entry=themed(entry,Path(staging)/large)
                for name in (large,small):
                    (Path(staging)/name).replace(output/name)
            return url,entry
        except (OSError,ValueError) as exc:
            detail = f'HTTP {exc.code}' if isinstance(exc, HTTPError) else type(exc).__name__
            print(f"Event image unavailable ({', '.join(group['eventIds'])}): {detail}")
            return url,None

    with ThreadPoolExecutor(max_workers=3) as pool:
        entries={url:entry for url,entry in pool.map(convert,candidates.items()) if entry}
    def suitability(url, ranks):
        width,height=entries[url]['width'],entries[url]['height']
        return (min(width,height)<200, ranks[url], abs(math.log((width/height)/(16/9))), -width)
    for eid,urls in for_event.items():
        available=[u for u in urls if u in entries]
        if available:
            entries[min(available,key=lambda url: suitability(url, urls))]['preferredFor'].append(eid)
    tmp=path.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(entries,ensure_ascii=False,indent=2,sort_keys=True)+'\n')
    tmp.replace(path)
    keep={Path(e[k]).name for e in entries.values() for k in ('src','small')}
    for image in output.glob('event-*.webp'):
        if image.name not in keep:
            image.unlink()
    print(f'{len(entries)} verified event images ready for {sum(len(e["preferredFor"]) for e in entries.values())} events')

if __name__=='__main__':
    run()
