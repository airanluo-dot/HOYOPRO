"""Build game-level responsive WebP assets from official publisher sources."""
import argparse
import base64
import gzip
import hashlib
import io
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from PIL import Image, ImageOps
from game_art_sources import LAUNCHER, LAUNCHER_GAMES, SITES, applicable, candidates
from palette import themed

HOSTS={'hyp-api.mihoyo.com','launcher-webstatic.mihoyo.com','www.youtube.com','i.ytimg.com',
       'itunes.apple.com','apps.apple.com'}


def approved(url):
    addr=urlsplit(url)
    return (addr.scheme=='https' and not addr.username and not addr.password and addr.port in (None,443) and
            (addr.hostname in HOSTS or re.fullmatch(r'is[0-9]+-ssl\.mzstatic\.com',addr.hostname or '')))


class DescriptorCache:
    """Limit repeated catalog requests, keeping the actual verification time of each response."""
    def __init__(self,directory):
        self.directory=directory
        self.times={}
        directory.mkdir(parents=True,exist_ok=True)

    def path(self,url):
        return self.directory/(hashlib.sha256(url.encode()).hexdigest()+'.json.gz')

    def store(self,url,body,when):
        entry={'url':url,'checkedAt':when,'body':base64.b64encode(body).decode()}
        target=self.path(url)
        temp=target.with_suffix('.tmp')
        temp.write_bytes(gzip.compress(json.dumps(entry).encode(),mtime=0))
        temp.replace(target)

    def read(self,url,limit):
        old=None
        last=None
        now=datetime.now(timezone.utc)
        try:
            obj=json.loads(gzip.decompress(self.path(url).read_bytes()))
            if obj['url']==url:
                last=datetime.fromisoformat(obj['checkedAt'])
                old=base64.b64decode(obj['body'],validate=True)
                if len(old)>limit or last.tzinfo is None or last>now:old=None
        except (OSError,KeyError,ValueError,TypeError):pass
        if old is not None and (now-last).total_seconds()<3600:
            self.times[url]=last.isoformat()
            return old
        try:
            payload=fetch(url,limit)
        except OSError:
            if old is None or (now-last).total_seconds()>6*3600:raise
            self.times[url]=last.isoformat()
            return old
        self.times[url]=now.isoformat()
        self.store(url,payload,self.times[url])
        return payload


class PublisherRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        if not approved(newurl):raise ValueError('unexpected artwork redirect')
        return super().redirect_request(req,fp,code,msg,headers,newurl)


def fetch(url,limit):
    if not approved(url):raise ValueError('unexpected artwork source')
    request=Request(url,headers={'User-Agent':'HOYOPRO/1.0'})
    with build_opener(PublisherRedirect()).open(request,timeout=20) as response:
        payload=response.read(limit+1)
    if len(payload)>limit:raise ValueError('artwork exceeds byte budget')
    return payload


def unavailable(game,previous):
    # Never license an unverified replacement, promotional tile, or stale video as current game artwork.
    return {'source':SITES[game],'artRole':'unverified','src':'','small':'','gallerySrc':None,'gallerySmall':None,
            'previousOriginal':previous.get('original') or previous.get('previousOriginal')}


def recent_certified(game,previous,output):
    """Serve recent, unchanged verified bytes on a transient transport failure only."""
    try:
        age=(datetime.now(timezone.utc)-datetime.fromisoformat(previous['sourceCheckedAt'])).total_seconds()
    except (KeyError,TypeError,ValueError):return None
    if not (0<=age<=6*3600 and previous.get('gallerySrc')=='assets/'+game+'.webp' and
            previous.get('gallerySmall')=='assets/'+game+'-small.webp' and previous.get('evidenceUrl')):
        return None
    large=output/(game+'.webp')
    if not (large.is_file() and (output/(game+'-small.webp')).is_file()):return None
    if hashlib.sha256(large.read_bytes()).hexdigest()!=previous.get('themeArtworkSha256'):return None
    return {**previous,'verification':'retained-recent-verification'}


def update(output,evidence_cache=None):
    output.mkdir(parents=True,exist_ok=True)
    path=output/'games.json'
    previous=json.loads(path.read_text()) if path.exists() else {}
    transient=set()
    def warn(game,exc):
        if isinstance(exc,OSError) and getattr(exc,'code',None) in (None,429,500,502,503,504):
            transient.update((g[0] for g in LAUNCHER_GAMES.values()) if game=='launcher' else [game])
        print(f'{game}: game artwork not verified ({exc})',file=sys.stderr)
    cache=DescriptorCache(evidence_cache or (output.parent/'state/game-art-http'))
    catalogue=output.parent/'data/v1/games.json'
    games={g['id']:g for g in json.loads(catalogue.read_text())['games']} if catalogue.is_file() else {}
    choices=candidates(cache.read,warn,previous)
    for item in choices.values():
        required=[item['evidenceUrl']]
        if item['artRole']=='current-publisher-storefront-cover' and item['source'] in cache.times:
            item['templateCheckedAt']=cache.times[item['source']]
            required.append(item['source'])
        item['sourceCheckedAt']=min(cache.times[url] for url in required)

    def convert(game):
        candidate=choices.get(game)
        prior=previous.get(game,{})
        if candidate is None:
            retained=recent_certified(game,prior,output) if game in transient else None
            return game,(retained if retained and applicable(retained,games.get(game,{})) else unavailable(game,prior))
        if not applicable(candidate,games.get(game,{})):
            return game,unavailable(game,prior)
        large,small=output/f'{game}.webp',output/f'{game}-small.webp'
        entry={**candidate,'src':'assets/'+large.name,'small':'assets/'+small.name}
        entry.update(gallerySrc=entry['src'],gallerySmall=entry['small'])
        try:
            if prior.get('original')==entry['original'] and large.is_file() and small.is_file():
                # Existing file bytes may predate the provenance fields; renew exclusively from today's match.
                for key in ('theme','themeAlgorithm','themeArtworkSha256'):
                    if key in prior:entry[key]=prior[key]
                with Image.open(large) as picture:entry['width'],entry['height']=picture.size
                return game,themed(entry,large)
            with Image.open(io.BytesIO(fetch(entry['original'],18_000_000))) as source:
                if source.width*source.height>25_000_000 or min(source.size)<400:
                    raise ValueError('unusable game poster dimensions')
                rgb=ImageOps.exif_transpose(source).convert('RGB')
            with TemporaryDirectory(dir=output) as temp:
                for dest,maximum in ((large,1920),(small,800)):
                    scaled=rgb.copy();scaled.thumbnail((maximum,maximum),Image.Resampling.LANCZOS)
                    scaled.save(Path(temp)/dest.name,format='WEBP',quality=85,method=4)
                    if dest==large:entry['width'],entry['height']=scaled.size
                entry=themed(entry,Path(temp)/large.name)
                for dest in (large,small):(Path(temp)/dest.name).replace(dest)
            return game,entry
        except (OSError,ValueError) as exc:
            warn(game,exc);return game,unavailable(game,prior)

    with ThreadPoolExecutor(max_workers=3) as pool:entries=dict(pool.map(convert,SITES))
    temp=path.with_suffix('.json.tmp')
    temp.write_text(json.dumps(entries,ensure_ascii=False,indent=2,sort_keys=True)+'\n')
    temp.replace(path)
    print('%d/10 game-level posters verified' % sum(bool(v.get('gallerySrc')) for v in entries.values()))


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__);cli.add_argument('--output',type=Path,default=Path('public/assets'))
    cli.add_argument('--evidence-cache',type=Path,default=Path('state/game-art-http'))
    args=cli.parse_args();update(args.output,args.evidence_cache)
