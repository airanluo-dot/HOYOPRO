"""Retained documents, evidence-level image links, and version-only expiration."""
import copy
import unittest
from datetime import datetime, timezone
from collector.editorial import bind_event_art
from collector.parser import PARSER_VERSION, instant, status
from collector.run import ingest, migrate_records, resolve_version_window
from collector.sources import art_evidence, parse_html, rich_image_markup, rich_image_sections


class EvidenceTests(unittest.TestCase):
    def test_indexing_existing_art_is_not_an_upstream_notice_revision(self):
        state={'format':1,'records':{},'sources':{}}
        game={'id':'genshin','officialUrl':'https://ys.mihoyo.com'}
        url='https://sdk-webstatic.mihoyo.com/one.png'
        post={'gameId':'genshin','sourceId':'in-game','sourceTier':'P0','id':'01','title':'「示例」活动说明',
              'text':'活动时间：2026/11/10 10:00 至 2026/11/20 16:00','url':'https://ys.mihoyo.com/notice','images':[url],'metadata':{}}
        report={'sourceId':'in-game','gameId':'genshin','ok':True}
        before='2026-11-25T08:00:00+00:00';later='2026-11-30T08:00:00+00:00'
        ingest(state,game,[post],[report],before)
        previous_hash=next(iter(state['records'].values()))['hash']
        ingest(state,game,[dict(post,metadata={'articleCover':url})],[report],later)
        row=next(iter(state['records'].values()))
        self.assertEqual((row['updatedAt'],row['lastVerifiedAt'],row['sourceHash']),(before,later,previous_hash))
        self.assertEqual(row['archive'],[]);self.assertEqual(row['revisions'],[])

    def test_migrate_archived_row_without_reverifying_it(self):
        state={'format':1,'records':{},'sources':{}}
        game={'id':'starrail','name':'崩坏：星穹铁道','officialUrl':'https://sr.mihoyo.com/'}
        checked='2026-11-30T08:00:00+00:00'
        doc={'id':'fixture','gameId':'starrail','sourceId':'miyoushe','sourceTier':'P1','title':'「示例」活动说明','url':'https://www.miyoushe.com/sr/article/1','publishedAt':checked,'text':'▌限时活动期\n2026/09/28 4.6版本更新后 - 2026/11/11 03:59','images':[]}
        ingest(state,game,[doc],[{'sourceId':'miyoushe','ok':True,'gameId':'starrail'}],checked)
        row=next(iter(state['records'].values()));row['parserVersion']='legacy';row['events'][0]['endTime']=None
        checks=copy.deepcopy(state['sources']);self.assertEqual(migrate_records([game],state),1)
        self.assertEqual(migrate_records([game],state),0);self.assertEqual(row['parserVersion'],PARSER_VERSION)
        self.assertEqual(row['events'][0]['endTime'],'2026-11-11T03:59:00+08:00');self.assertEqual(row['lastVerifiedAt'],checked)
        self.assertEqual(row['updatedAt'],checked);self.assertEqual(state['sources'],checks)

    def test_version_window_uses_release_order_without_fabricating_an_instant(self):
        e={'eventType':'activity','limitedToVersion':'4.9','endCondition':'4.9版本结束前'}
        game={'currentVersion':'4.10','versionSourceUrl':'https://sr.mihoyo.com/news/1'}
        now=datetime.now(timezone.utc);resolve_version_window(e,game,now)
        self.assertTrue(e['endedByRule']);self.assertEqual(e['status'],'ended');self.assertIsNone(e.get('endTime'))
        self.assertEqual(e['endConditionSourceUrl'],game['versionSourceUrl'])
        d={'eventType':'activity','endTime':'2026-12-01T09:10:00+08:00','endTimeConfidence':'official'}
        self.assertEqual(status(d,instant('2026-11-30T09:00:00+08:00')),'deadline')

    def test_multi_pool_art_is_identified_by_its_own_heading(self):
        url='https://sdk-webstatic.mihoyo.com/';src='https://www.miyoushe.com/zzz/article/1'
        names=['「A」调频活动','「B」调频活动'];images=[url+'a.png',url+'b.png']
        parser=parse_html(''.join('<p>'+title+'</p><p><img src="'+image+'"></p><p>活动说明。</p>' for title,image in zip(names,images)))
        raw={'title':'限时频段（下期）','url':src,'metadata':{'articleCover':images[0],'imageSections':parser.image_sections()}}
        ev=[{'title':name} for name in names]+[{'title':'「C」调频活动'}];bind_event_art(raw,ev)
        self.assertEqual([e['editorialAssets'][0]['url'] for e in ev[:2]],images);self.assertEqual(ev[2]['editorialAssets'],[])
        raw['metadata']['imageSections'][1]['url']=images[0];bind_event_art(raw,ev);self.assertTrue(all(not e['editorialAssets'] for e in ev))
        self.assertEqual(rich_image_sections([{'insert':'「主题」调频活动\n'},{'insert':{'image':images[1]}}])[0]['url'],images[1])

    def test_bonus_cover_is_not_a_release_poster(self):
        raw={'title':'公测定档：启程礼遇抢先看','url':'https://planet.mihoyo.com','metadata':{'articleCover':'https://fastcdn.mihoyo.com/example.webp'}}
        event={'title':raw['title'],'publicLaunch':True};bind_event_art(raw,[event]);self.assertEqual(event['editorialAssets'],[])

    def test_body_header_for_a_dedicated_activity_and_section_only_for_children(self):
        url = "https://upload-bbs.miyoushe.com/header.jpg"
        other = "https://upload-bbs.miyoushe.com/section.jpg"
        markup = rich_image_markup([{"insert":"\n"}, {"insert":{"image":url}}, {"insert":"活动说明。\n"}])
        meta = art_evidence([], markup)
        self.assertEqual(meta, {"bodyLeadImage":url})
        doc = {"title":"轮替女神之影更新", "url":"https://www.miyoushe.com/wd/article/1", "metadata":meta}
        event = {"title":doc["title"], "eventType":"banner"}
        bind_event_art(doc,[event])
        self.assertEqual(event["editorialAssets"][0]["method"], "body_lead")
        self.assertNotIn("bodyLeadImage", art_evidence([], parse_html('规则<p><img src="'+url+'"></p>')))
        section = {"title":"「生日礼物」活动", "eventType":"activity"}
        for title in ("生日活动预告", "3.4版本内容一览"):
            doc["title"]=title
            bind_event_art(doc,[section])
            self.assertEqual(section["editorialAssets"], [])
            doc["metadata"]=art_evidence([], parse_html('<img src="'+url+'"><p>✨「生日礼物」活动</p><img src="'+other+'">'))
            bind_event_art(doc,[section])
            self.assertEqual(section["editorialAssets"][0]["url"], other)
            doc["metadata"]=meta
