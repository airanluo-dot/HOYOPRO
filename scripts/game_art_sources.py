"""Select a publisher's primary game visual; event posts and promotional slides are separate."""
import json
import re
import xml.etree.ElementTree as ET
from datetime import datetime
from urllib.parse import urlsplit

LAUNCHER = 'https://hyp-api.mihoyo.com/hyp/hyp-connect/api/getGames?launcher_id=jGHBHlcOq1&language=zh-cn'
LAUNCHER_GAMES = {
    'hk4e_cn':('genshin','原神'), 'hkrpg_cn':('starrail','崩坏：星穹铁道'),
    'nap_cn':('zzz','绝区零'), 'bh3_cn':('honkai3','崩坏3'),
    'abc_cn':('nexus','崩坏：因缘精灵'), 'hyg_cn':('petit','星布谷地')
}
STOREFRONTS = {
    'ggz':(737651307,'com.miHoYo.HSoDv2CN','崩坏学园2'),
    'tears':(1507310279,'com.miHoYo.wd','未定事件簿')
}
CHANNELS = {'origin':('Nodusfall','UCOz-noNqSkUIj-bYo77jc1g'),
            'varsapura':('Varsapura','UC0S7mjW7Rjh2TYFJouHduBg')}
SITES = {'genshin':'https://ys.mihoyo.com/', 'starrail':'https://sr.mihoyo.com/',
         'zzz':'https://zzz.mihoyo.com/', 'honkai3':'https://bh3.mihoyo.com/',
         'nexus':'https://yyjl.mihoyo.com/', 'petit':'https://planet.mihoyo.com/',
         'ggz':'https://www.benghuai.com/', 'tears':'https://wd.mihoyo.com/',
         'origin':'https://nodusfall.mihoyo.com/', 'varsapura':'https://www.youtube.com/@Varsapura'}


def launcher_visuals(payload):
    if payload.get('retcode') != 0:
        raise ValueError('official launcher response unavailable')
    out={}
    for row in payload['data']['games']:
        known=LAUNCHER_GAMES.get(row.get('biz'))
        if not known:continue
        gid,name=known
        display=row.get('display',{})
        if display.get('name')!=name or display.get('language') not in ('zh-cn','zh-CN'):
            continue
        url=(display.get('background') or {}).get('url')
        if not url or urlsplit(url).hostname!='launcher-webstatic.mihoyo.com':continue
        out[gid]={'source':SITES[gid],'original':url,'hasText':gid in ('petit','nexus'),
                  'artRole':'official-launcher-background','evidenceUrl':LAUNCHER,
                  'evidenceField':'games[biz='+row['biz']+'].display.background.url',
                  'evidenceGameId':row['id'],'evidenceLocale':'zh-cn'}
    return out


def storefront_visual(game, listing, html, prior=None):
    """Bind App Store screenshot slot #1 to its high-res original in the official listing HTML.

    Both supported games publish an evidenced game-level cover in that slot. Only accept
    their cover filenames, never fill it with another shot from the feature/offer carousel.
    """
    track,bundle,name=STOREFRONTS[game]
    if listing.get('resultCount') != 1:raise ValueError('expected a single regional app listing')
    row=listing['results'][0]
    if not (row.get('trackId')==track and row.get('bundleId')==bundle and row.get('trackName')==name and
            row.get('sellerName')=='Shanghai miHoYo YingTie Technology Co., Ltd.' and row.get('kind')=='software'):
        raise ValueError('publisher, title or bundle identity changed')
    version=row.get('version','')
    if not re.fullmatch(r'\d+(?:\.\d+){1,3}',version) or not row.get('currentVersionReleaseDate'):
        raise ValueError('missing released app version')
    art=[]
    for slot in ('screenshotUrls','ipadScreenshotUrls'):
        shots=row.get(slot) or []
        if not shots:continue
        base=shots[0].rsplit('/',1)[0]
        if not re.fullmatch(r'is[0-9]+-ssl\.mzstatic\.com',urlsplit(base).hostname or ''):continue
        name=base.rsplit('/',1)[-1]
        # Source package conventions for the primary poster (1 = first / 首图 = cover).
        if not re.fullmatch(r'(?:1-(?:x|6p|pad)|_U9996_U56fe|首图)\.(?:png|jpg)',name,re.I):continue
        template=re.search(re.escape(base)+r'/\{w\}x\{h\}\{c\}\.\{f\}","width":(\d+),"height":(\d+)',html)
        if template:
            w,h=map(int,template.groups())
        elif (prior and prior.get('artRole')=='current-publisher-storefront-cover'
              and prior.get('evidenceGameId')==bundle and prior.get('evidenceField')==slot+'[0]'
              and prior.get('original','').rsplit('/',1)[0]==base):
            size=re.fullmatch(r'(\d+)x(\d+)bb\.jpg',prior['original'].rsplit('/',1)[-1])
            if not size:continue
            w,h=map(int,size.groups())
        else:continue
        if min(w,h)<600 or max(w,h)>15000:continue
        art.append((w/h,base,w,h,slot))
    if not art:raise ValueError('cannot verify the current publisher cover in both official responses')
    _,base,width,height,slot=max(art)
    # The publicly embedded Artwork template specifies bounding-box ("bb") scaling, without cropping.
    scale=min(1,2400/max(width,height))
    url=base+'/%dx%dbb.jpg' % (round(width*scale),round(height*scale))
    return {'source':'https://apps.apple.com/cn/app/id'+str(track),'original':url,'hasText':True,
            'artRole':'current-publisher-storefront-cover','evidenceUrl':'https://itunes.apple.com/lookup?id=%d&country=cn'%track,
            'evidenceField':slot+'[0]','evidenceVersion':version,'evidenceGameId':bundle,
            'evidenceReleaseDate':row['currentVersionReleaseDate'],'evidenceLocale':'zh-cn'}


def reveal_visual(game, xml):
    title,channel=CHANNELS[game]; root=ET.fromstring(xml)
    atom='{http://www.w3.org/2005/Atom}'; yt='{http://www.youtube.com/xml/schemas/2015}'
    author='https://www.youtube.com/channel/'+channel
    if root.findtext(atom+'author/'+atom+'uri')!=author:raise ValueError('unexpected video channel')
    eligible=[]
    for item in root.findall(atom+'entry'):
        headline=item.findtext(atom+'title') or '';video=item.findtext(yt+'videoId') or ''
        if item.findtext(atom+'author/'+atom+'uri')!=author or not re.fullmatch(r'[A-Za-z0-9_-]{11}',video):continue
        # Game reveal/demo only. A new character banner or an episodic event trailer isn't game artwork.
        clean=' '.join(headline.split())
        if not re.match(re.escape(title)+r'\s*(?:[-–:]\s*)?(?:first reveal trailer|(?:\d+ minutes? )?gameplay demo|official reveal trailer)\b',clean,re.I):continue
        published=item.findtext(atom+'published')
        try:moment=datetime.fromisoformat(published.replace('Z','+00:00'))
        except (AttributeError,TypeError,ValueError):continue
        eligible.append((moment,video,headline,published))
    if not eligible:raise ValueError('no publisher-confirmed game reveal/demo in the public feed')
    _,video,headline,published=max(eligible)
    return {'source':'https://www.youtube.com/watch?v='+video,'original':'https://i.ytimg.com/vi/'+video+'/maxresdefault.jpg',
            'hasText':True,'artRole':'official-prerelease-reveal-poster','evidenceGameId':channel,
            'evidenceUrl':'https://www.youtube.com/feeds/videos.xml?channel_id='+channel,
            'evidenceField':'entry/yt:videoId','evidenceTitle':headline,'evidencePublishedAt':published}


def applicable(entry,game):
    if entry.get('artRole')=='official-prerelease-reveal-poster':
        return game.get('lifecycle') not in ('正式运营','停止运营')
    if entry.get('artRole')=='current-publisher-storefront-cover' and game.get('currentVersion'):
        release=str(game['currentVersion']).split('.')[:2]
        return release==str(entry.get('evidenceVersion','')).split('.')[:2]
    return True


def candidates(fetch, warn, prior=None):
    result={}
    try:result.update(launcher_visuals(json.loads(fetch(LAUNCHER,2_000_000))))
    except (OSError,KeyError,TypeError,ValueError) as exc:warn('launcher',exc)
    for game,(track,_,_) in STOREFRONTS.items():
        try:
            listing=json.loads(fetch('https://itunes.apple.com/lookup?id=%d&country=cn'%track,2_000_000))
            # The immutable first-image asset ID still points to the same HD rendition.
            # The live lookup verifies that it remains in the publisher's current first slot.
            cached=(prior or {}).get(game)
            if cached:
                try:
                    result[game]=storefront_visual(game,listing,'',cached)
                    result[game]['templateCheckedAt']=cached.get('templateCheckedAt') or cached.get('sourceCheckedAt')
                    continue
                except ValueError:pass
            html=fetch('https://apps.apple.com/cn/app/id%d'%track,4_500_000).decode()
            result[game]=storefront_visual(game,listing,html)
        except (OSError,KeyError,TypeError,ValueError) as exc:warn(game,exc)
    for game,(_,channel) in CHANNELS.items():
        try:
            xml=fetch('https://www.youtube.com/feeds/videos.xml?channel_id='+channel,1_000_000)
            result[game]=reveal_visual(game,xml)
        except (OSError,KeyError,TypeError,ValueError,ET.ParseError) as exc:warn(game,exc)
    return result
