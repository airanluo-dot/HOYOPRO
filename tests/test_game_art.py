import hashlib
import importlib.util
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPTS=Path(__file__).resolve().parents[1]/'scripts'
sys.path.insert(0,str(SCRIPTS))
import artwork
from game_art_sources import CHANNELS,STOREFRONTS,applicable,launcher_visuals,reveal_visual,storefront_visual
spec=importlib.util.spec_from_file_location('restore_game_art',SCRIPTS/'restore-game-art.py')
migration=importlib.util.module_from_spec(spec);spec.loader.exec_module(migration)


class GamePosters(unittest.TestCase):
    def test_launcher_only_uses_primary_background_with_verified_game_identity(self):
        row={'biz':'hk4e_cn','id':'1Z8W5NHUQb','display':{'name':'原神','language':'zh-cn',
             'background':{'url':'https://launcher-webstatic.mihoyo.com/main.webp'},
             'thumbnail':{'url':'https://launcher-webstatic.mihoyo.com/unrelated.webp'}}}
        data={'retcode':0,'data':{'games':[row]}}
        self.assertTrue(launcher_visuals(data)['genshin']['original'].endswith('/main.webp'))
        row['display']['name']='other'
        self.assertFalse(launcher_visuals(data))
        del row['display']['background'];row['display']['name']='原神'
        self.assertFalse(launcher_visuals(data))

    def test_current_storefront_cover_needs_publisher_bundle_and_first_slot(self):
        track,bundle,name=STOREFRONTS['tears']
        base='https://is1-ssl.mzstatic.com/image/thumb/PurpleSource/123/_U9996_U56fe.png'
        info={'kind':'software','trackId':track,'trackName':name,'bundleId':bundle,'version':'6.2.0',
              'sellerName':'Shanghai miHoYo YingTie Technology Co., Ltd.',
              'currentVersionReleaseDate':'2026-11-05T00:01:44Z','ipadScreenshotUrls':[base+'/360x480bb.jpg']}
        api={'resultCount':1,'results':[info]}
        html=json.dumps({'template':base+'/{w}x{h}{c}.{f}','width':2048,'height':2732},separators=(',',':'))
        chosen=storefront_visual('tears',api,html)
        self.assertEqual(chosen['evidenceVersion'],'6.2.0')
        self.assertTrue(chosen['original'].startswith(base+'/'))
        self.assertEqual(storefront_visual('tears',api,'',chosen)['original'],chosen['original'])
        with self.assertRaises(ValueError):
            storefront_visual('tears',api,'',{**chosen,'original':'https://is1-ssl.mzstatic.com/old/800x600bb.jpg'})
        with self.assertRaises(ValueError):storefront_visual('tears',api,'<div>unrelated activity poster</div>')
        info['sellerName']='another publisher'
        with self.assertRaises(ValueError):storefront_visual('tears',api,html)
        info['sellerName']='Shanghai miHoYo YingTie Technology Co., Ltd.'
        info['ipadScreenshotUrls'].insert(0,'https://is1-ssl.mzstatic.com/image/new-character.jpg/1000x1000bb.jpg')
        with self.assertRaises(ValueError):storefront_visual('tears',api,html)

    def test_development_feed_rejects_character_marketing_and_wrong_channel(self):
        game='varsapura';channel=CHANNELS[game][1];url='https://www.youtube.com/channel/'+channel
        def entry(title,video,author=url):
            return f'<entry><author><uri>{author}</uri></author><yt:videoId>{video}</yt:videoId><title>{title}</title><published>2026-01-01T00:00:00Z</published></entry>'
        feed=f'<feed xmlns="http://www.w3.org/2005/Atom" xmlns:yt="http://www.youtube.com/xml/schemas/2015"><author><uri>{url}</uri></author>'
        examples=entry('Varsapura - Limited Character Trailer','aaaaaaaaaaa')+entry('Varsapura - 31 Minutes Gameplay Demo','bbbbbbbbbbb','https://example.invalid/fan')
        with self.assertRaises(ValueError):reveal_visual(game,feed+examples+'</feed>')
        eligible=reveal_visual(game,feed+examples+entry('Varsapura - 31 Minutes Gameplay Demo','ccccccccccc')+'</feed>')
        self.assertTrue(eligible['source'].endswith('ccccccccccc'))

    def test_reject_previous_version_or_prerelease_poster_after_launch(self):
        self.assertFalse(applicable({'artRole':'official-prerelease-reveal-poster'},{'lifecycle':'正式运营'}))
        art={'artRole':'current-publisher-storefront-cover','evidenceVersion':'13.4.3'}
        self.assertTrue(applicable(art,{'currentVersion':'13.4'}))
        self.assertFalse(applicable(art,{'currentVersion':'13.5'}))

    def test_under_rate_limit_only_recent_certified_matching_bytes_can_be_retained(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp);raw=b'known publisher artwork';(out/'ggz.webp').write_bytes(raw);(out/'ggz-small.webp').write_bytes(raw)
            now=datetime.now(timezone.utc)
            row={'gallerySrc':'assets/ggz.webp','gallerySmall':'assets/ggz-small.webp',
                 'themeArtworkSha256':hashlib.sha256(raw).hexdigest(),'sourceCheckedAt':now.isoformat(),
                 'evidenceUrl':'https://itunes.apple.com/lookup?id=737651307&country=cn'}
            self.assertEqual(artwork.recent_certified('ggz',row,out)['sourceCheckedAt'],now.isoformat())
            row['sourceCheckedAt']=(now-timedelta(days=1)).isoformat()
            self.assertIsNone(artwork.recent_certified('ggz',row,out))
            row['sourceCheckedAt']=now.isoformat();(out/'ggz.webp').write_bytes(b'other')
            self.assertIsNone(artwork.recent_certified('ggz',row,out))

    def test_restore_seeds_only_legacy_records_including_explicit_withholding(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest=Path(tmp);blob=b'tracked-approved-poster';small=b'tracked-small'
            certified={'gallerySrc':'assets/ggz.webp','gallerySmall':'assets/ggz-small.webp',
                       'themeArtworkSha256':hashlib.sha256(blob).hexdigest()}
            tracked={'ggz':certified,'tears':{'gallerySrc':'assets/tears.webp'},'nexus':{'gallerySrc':None}}
            existing={'ggz':{'src':'assets/outdated.webp'},'tears':{'gallerySrc':None,'reason':'withheld'},
                      'nexus':{'gallerySrc':'assets/new.webp'},'origin':{'gallerySrc':'assets/new.webp'}}
            (dest/'games.json').write_text(json.dumps(existing))
            files={'public/assets/games.json':json.dumps(tracked).encode(),'public/assets/ggz.webp':blob,'public/assets/ggz-small.webp':small}
            self.assertEqual(migration.restore(dest,files.__getitem__),1)
            saved=json.loads((dest/'games.json').read_text())
            self.assertEqual(saved['tears'],existing['tears']);self.assertEqual(saved['nexus'],existing['nexus'])
            self.assertEqual(saved['ggz'],certified);self.assertEqual((dest/'ggz.webp').read_bytes(),blob)
            self.assertEqual(migration.restore(dest,lambda path:self.fail('unnecessary second migration')),0)
