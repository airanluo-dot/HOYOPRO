"""Build responsive local WebP assets from official public game artwork."""
import argparse
import io
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from PIL import Image, ImageOps

LAUNCHER = 'https://hyp-api.mihoyo.com/hyp/hyp-connect/api/getGames?launcher_id=jGHBHlcOq1&language=zh-cn'
GAMES = {'hk4e_cn':'genshin', 'hkrpg_cn':'starrail', 'nap_cn':'zzz', 'bh3_cn':'honkai3', 'abc_cn':'nexus', 'hyg_cn':'petit'}
SITES = {'genshin':'https://ys.mihoyo.com/', 'starrail':'https://sr.mihoyo.com/', 'zzz':'https://zzz.mihoyo.com/', 'honkai3':'https://bh3.mihoyo.com/', 'nexus':'https://hna.mihoyo.com/', 'petit':'https://planet.mihoyo.com/'}
HOSTS = {'hyp-api.mihoyo.com','launcher-webstatic.mihoyo.com','wd.mihoyo.com','uploadstatic.mihoyo.com','fastcdn.mihoyo.com','static-event.benghuai.com','i.ytimg.com'}


def fetch(url, limit):
    addr = urlparse(url)
    if addr.scheme != 'https' or addr.hostname not in HOSTS:
        raise ValueError('unexpected artwork host')
    with urlopen(Request(url, headers={'User-Agent':'HoyoProgress/1.0'}), timeout=20) as response:
        if urlparse(response.url).hostname not in HOSTS:
            raise ValueError('unexpected redirect')
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError('artwork exceeds byte budget')
    return data


def official_art():
    entries = {
        'ggz': ('https://www.benghuai.com/', 'https://static-event.benghuai.com/new_mihoyo_homepage/images/download/cg/origin/2024-03-05.jpg', False),
        'origin': ('https://www.youtube.com/watch?v=-Po_n2PrOT4', 'https://i.ytimg.com/vi/-Po_n2PrOT4/maxresdefault.jpg', True),
        'varsapura': ('https://www.youtube.com/watch?v=4NccLyRQQZY', 'https://i.ytimg.com/vi/4NccLyRQQZY/maxresdefault.jpg', True),
    }
    try:
        official = json.loads(fetch(LAUNCHER, 2_000_000))
        for item in official['data']['games']:
            game = GAMES.get(item['biz'])
            if game and item['display']['background']['url']:
                entries[game] = (SITES[game], item['display']['background']['url'], game in ('petit','nexus'))
    except (OSError, KeyError, ValueError) as exc:
        print(f'Launcher artwork unavailable: {exc}', file=sys.stderr)
    try:
        html = fetch('https://wd.mihoyo.com/', 2_000_000).decode().replace('\\u002F', '/')
        cover = re.search(r'\bkvCover:"(https://[^"<>]+)"', html)
        if cover:
            entries['tears'] = ('https://wd.mihoyo.com/', cover.group(1), False)
    except (OSError, ValueError) as exc:
        print(f'Tears artwork unavailable: {exc}', file=sys.stderr)
    return entries


def update(output):
    output.mkdir(parents=True, exist_ok=True)
    manifest = output / 'games.json'
    previous = json.loads(manifest.read_text()) if manifest.exists() else {}
    entries = official_art()
    def convert(item):
        game, (source, image_url, has_text) = item
        large, small = output / f'{game}.webp', output / f'{game}-small.webp'
        if previous.get(game, {}).get('original') == image_url and large.exists() and small.exists():
            return game, previous[game]
        try:
            payload = fetch(image_url, 15_000_000)
            with Image.open(io.BytesIO(payload)) as image:
                if image.width * image.height > 25_000_000 or image.width < 400 or image.height < 200:
                    raise ValueError('unsupported artwork dimensions')
                rgb = ImageOps.exif_transpose(image).convert('RGB')
                for path, width in ((large, 1920), (small, 800)):
                    scaled = ImageOps.contain(rgb, (min(width, rgb.width), rgb.height), Image.Resampling.LANCZOS)
                    temp = path.with_suffix('.tmp'); scaled.save(temp, format='WEBP', quality=85, method=4); temp.replace(path)
            return game, {'src':'assets/'+large.name, 'small':'assets/'+small.name, 'source':source, 'original':image_url, 'hasText':has_text}
        except (OSError, ValueError) as exc:
            print(f'{game}: retaining prior artwork ({exc})', file=sys.stderr)
            return game, previous.get(game)
    with ThreadPoolExecutor(max_workers=3) as pool:
        for game, result in pool.map(convert, entries.items()):
            if result:
                previous[game] = result
    temp = manifest.with_suffix('.tmp'); temp.write_text(json.dumps(previous, ensure_ascii=False, indent=2, sort_keys=True)+'\n'); temp.replace(manifest)
    print(f'{len(previous)} games have official artwork')

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path('public/assets'))
    update(parser.parse_args().output)
