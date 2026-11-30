"""Build a small local image set for the current editorial selection."""
import json
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from collector.calendar_ocr import read_image, valid_image_url
from PIL import Image, ImageOps
from palette import themed


def run():
    output = Path('public/assets')
    path = output/'events.json'
    previous = json.loads(path.read_text()) if path.exists() else {}
    overview = json.loads(Path('public/data/v1/overview.json').read_bytes())
    chosen = {}
    for event in overview['featured'][:12]:
        for asset in event.get('assets', []):
            if valid_image_url(asset['url']):
                chosen[asset['url']] = event['sourceUrl']
                break
    def convert(item):
        url, source = item
        ident = hashlib.sha256(url.encode()).hexdigest()[:16]
        large = 'event-'+ident+'.webp'
        small = 'event-'+ident+'-small.webp'
        if url in previous and all((output/f).is_file() for f in (large,small)):
            return url, themed(dict(previous[url], source=source), output/large)
        try:
            img = read_image(url)
            # A tall illustrated timetable needs a complete view. Keep its natural aspect ratio.
            with TemporaryDirectory(dir=output) as staging:
                for f,w,h in ((large,1600,2200),(small,800,1400)):
                    thumb = ImageOps.contain(img,(min(img.width,w),min(img.height,h)),Image.Resampling.LANCZOS)
                    thumb.save(Path(staging)/f,format='WEBP',quality=84,method=4)
                entry = themed(dict(src='assets/'+large,small='assets/'+small,source=source,hasText=True),
                               Path(staging)/large)
                for f in (large,small):
                    (Path(staging)/f).replace(output/f)
            return url,entry
        except (OSError,ValueError) as exc:
            print('Event image skipped:',type(exc).__name__)
            return url,None
    with ThreadPoolExecutor(max_workers=3) as pool:
        entries = {k:v for k,v in pool.map(convert,chosen.items()) if v}
    tmp = path.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(entries,ensure_ascii=False,indent=2,sort_keys=True)+'\n')
    tmp.replace(path)
    keep = {Path(v[k]).name for v in entries.values() for k in ('src','small')}
    for image in output.glob('event-*.webp'):
        if image.name not in keep:
            image.unlink()
    print(f'{len(entries)} editorial images ready')

if __name__ == '__main__':
    run()
