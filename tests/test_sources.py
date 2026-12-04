import io
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from collector import sources


class OfficialSourcesTest(unittest.TestCase):
    def test_registry_and_retrieval_urls(self):
        config = Path(__file__).resolve().parents[1] / "config" / "games.json"
        games = json.loads(config.read_text())
        ids = [g["id"] for g in games]
        established = "genshin starrail zzz honkai3 tears ggz nexus petit origin varsapura".split()
        self.assertEqual([gid for gid in ids if gid in established], established)
        self.assertEqual(len(ids), len(set(ids)))
        for game in games:
            self.assertTrue(game["sources"])
            self.assertEqual(len(game["sources"]), len({s["id"] for s in game["sources"]}))
            for src in game["sources"]:
                self.assertTrue(sources.safe_url(src["url"], sources.ALLOWED))

    def test_html_preserves_date_markup_and_removes_executable_text(self):
        parsed = sources.parse_html('<p>活动时间：</p><script>ignore()</script><p>&lt;t class="t_lc"&gt;2026/11/30 10:00&lt;/t&gt;</p>')
        self.assertEqual(parsed.text, "活动时间：\n2026/11/30 10:00")

    def test_author_requires_id_game_and_server_certification(self):
        source = {"gid": 2, "authors": {"7": "原神官方账号"}}
        value = {"post": {"uid": "7", "game_id": 2},
                 "user": {"uid": "7", "certification": {"type": 1, "label": "原神官方账号"}}}
        self.assertTrue(sources.verified(value, source, "7"))
        value["post"]["uid"] = "8"
        self.assertFalse(sources.verified(value, source, "7"))
        value["post"]["uid"] = "7"
        value["user"]["certification"]["type"] = 0
        self.assertFalse(sources.verified(value, source, "7"))

    def test_allowlist_rejects_lookalikes_and_external_redirects(self):
        for url in ("https://miyoushe.com.invalid/image", "https://www.youtube.com@invalid.example/",
                    "http://www.youtube.com/", "https://www.youtube.com:444/"):
            self.assertFalse(sources.safe_url(url, sources.ALLOWED))
        self.assertEqual(sources.public_images(["https://evil.example/test.jpg",
                             "https://fastcdn.mihoyo.com/a.jpg"]), ["https://fastcdn.mihoyo.com/a.jpg"])

    def test_announcement_visibility_is_never_an_event_window(self):
        source = {"id":"in-game","tier":"P0","code":"abc","region":"cn","url":"https://example/"}
        listing = {"list":[{"list":[{"ann_id":91,"start_time":"2020-01-01","end_time":"2030-01-01"}]}]}
        content = {"list":[{"ann_id":91,"title":"新版本活动","content":"官方尚未公布活动时间"}],"pic_list":[]}
        with patch.object(sources, "api", side_effect=[listing, content]):
            row, = sources.notices({"id":"sample"}, source)
        self.assertIsNone(row["publishedAt"])
        self.assertNotIn("endTime", row["metadata"])
        self.assertEqual(row["metadata"]["visibilityEnd"], "2030-01-01")

    def test_ggz_24_hour_boundary_and_equipment_table(self):
        src = {"id":"website","tier":"P2","url":"https://www.benghuai.com/news/getNotice"}
        item = {"id":"4","type":"2","title":"本期魔女祈愿","time":"2025-12-29 10:00:00",
                "text":"<p>本期UP装备:</p><table><tr><td>测试装备</td></tr></table><p>活动时间：12月30日 12:15 ~ 1月5日 24:00</p>"}
        responses = [{"retcode":1,"data":{"new":[{"id":"4"}],"version":[],"gach":[],"event":[]}},
                     {"retcode":1,"data":item}]
        with patch.object(sources, "read", side_effect=[json.dumps(r) for r in responses]):
            row, = sources.ggz({"id":"ggz"},src)
        self.assertEqual(row["metadata"]["startTime"],"2025-12-30T12:15:00+08:00")
        self.assertEqual(row["metadata"]["endTime"],"2026-01-06T00:00:00+08:00")
        self.assertEqual(row["metadata"]["upEquipment"],["测试装备"])

    def test_package_version_and_preload_are_observations(self):
        src = {"id":"launcher","tier":"P2","biz":"abc_cn","url":"https://example/"}
        package = {"game":{"biz":"abc_cn"},"main":{"major":{"version":"1.0"}},"pre_download":{"major":{"version":"2.0"}}}
        with patch.object(sources, "api", return_value={"game_packages":[package]}):
            docs = sources.launcher({"id":"example","name":"示例"},src)
        self.assertEqual([d["metadata"]["resourceVersion"] for d in docs],["1.0","2.0"])
        self.assertTrue(all("currentVersion" not in d["metadata"] and
                            "startTime" not in d["metadata"] for d in docs))

    def test_teaser_does_not_promote_version(self):
        raw = {"gameId":"zzz","title":"3.4版本「长日终尽」预下载开启&更新通知","text":"3.4新版本即将上线",
               "publishedAt":"2025-01-01T12:00:00+08:00","metadata":{}}
        sources.annotate({"lifecycle":"正式运营"},[raw])
        self.assertNotIn("currentVersion",raw["metadata"])

    def test_secondary_training_activity_cannot_supply_banner_time(self):
        row = {"id":"miyoushe:sample","title":"终端迭代丨神之键主题补给限时开启！",
               "text":"=====主题补给=====\n>>补给信息\n=====养成活动：终端验收=====\n【开放时间】2026年12月1日12:00",
               "metadata":{}}
        result, = sources.local_sections({"id":"honkai3"},[row])
        self.assertEqual(result["metadata"]["eventType"],"banner")
        self.assertNotIn("12月1日",result["metadata"]["timeScopeText"])

    def test_birthday_announcement_embeds_separate_banner(self):
        row = {"id":"publisher:one","title":"生日活动预告","metadata":{},
               "text":"✨「样例」活动限定SSR开放获取&概率UP\n▶活动时间：2026年11月1日11:00-12月1日04:00\n使用【女神之泪】启示。\n-活动思绪：活动思绪夏彦生日SSR【样例卡】概率提升\n✨故事活动预告\n活动时间：12月2日"}
        parent, banner = sources.local_sections({"id":"tears"},[row])
        self.assertEqual(parent["id"],"publisher:one")
        self.assertEqual(banner["metadata"]["upCharacters"],["夏彦生日SSR【样例卡】"])
        self.assertNotIn("12月2日",banner["metadata"]["timeScopeText"])


class HTTPBackoffTest(unittest.TestCase):
    def setUp(self):
        for mapping in (sources._retry_deadlines, sources._next_call):
            context = patch.dict(mapping, {}, clear=True)
            context.start()
            self.addCleanup(context.stop)
        env = patch.dict(sources.os.environ, {"HOYO_HTTP_CACHE": ""})
        env.start()
        self.addCleanup(env.stop)

    def test_http_date_and_delta_deadline(self):
        now = sources.datetime(2030, 1, 1, tzinfo=sources.timezone.utc)
        self.assertEqual(sources.retry_after_deadline("300", now), now + sources.timedelta(minutes=5))
        self.assertEqual(sources.retry_after_deadline("Tue, 01 Jan 2030 00:05:00 GMT", now),
                         now + sources.timedelta(minutes=5))
        self.assertEqual(sources.retry_after_deadline("Sat, 06 Nov 1994 08:49:37 GMT", now), now)
        self.assertIsNone(sources.retry_after_deadline("unavailable", now))

    def test_throttled_source_short_circuits_other_adapters_on_same_host(self):
        from email.message import Message
        host = "api-takumi-static.mihoyo.com"
        url = "https://" + host + "/site"
        hdr = Message()
        hdr["retry-after"] = "3600"
        exc = sources.urllib.error.HTTPError(url, 503, "Service unavailable", hdr, io.BytesIO())
        game = {"id":"sample","lifecycle":"已公开","sources":[
            {"id":"website1","tier":"P2","type":"cms","channel":1,"url":url},
            {"id":"website2","tier":"P2","type":"cms","channel":2,"url":url}]}
        start = sources.datetime.now(sources.timezone.utc)
        with patch.object(sources.urllib.request, "build_opener") as opener:
            opener.return_value.open.side_effect = exc
            _, statuses = sources.collect_game(game)
            self.assertEqual(opener.return_value.open.call_count, 1)
        first, following = statuses
        self.assertEqual((first["ok"],first["httpStatus"],first["retryHost"]),(False,503,host))
        self.assertEqual(first["retryAfterUntil"],following["retryAfterUntil"])
        self.assertGreaterEqual(sources.datetime.fromisoformat(first["retryAfterUntil"]),
                                start + sources.timedelta(hours=1))
        self.assertEqual(following["httpStatus"],503)

    def test_seed_blocks_redirects_and_does_not_invent_http_response(self):
        host = "www.youtube.com"
        deadline = (sources.datetime.now(sources.timezone.utc) + sources.timedelta(minutes=10)).isoformat()
        sources.set_retry_deadlines({host:deadline,"unregistered.invalid":deadline,
                                     "wd.mihoyo.com":"not-a-date"})
        self.assertEqual(list(sources._retry_deadlines),[host])
        url = "https://" + host + "/feed"
        with self.assertRaises(sources.HostCooldown):
            sources._OfficialRedirect().redirect_request(None,None,302,"",{},url)
        with patch.object(sources.urllib.request,"build_opener") as opener:
            _, reports = sources.collect_game({"id":"sample","lifecycle":"已公开","sources":[
                {"id":"channel","tier":"P3","type":"youtube","url":url}]})
            opener.return_value.open.assert_not_called()
        self.assertEqual(reports[0]["retryAfterUntil"],deadline)
        self.assertNotIn("httpStatus",reports[0])

    def test_429_without_header_and_malformed_explicit_retry_after_are_never_retried(self):
        url = "https://wd.mihoyo.com/sample"
        for code, headers in [(429,{}), (503,{"Retry-After":"tomorrow"})]:
            with self.subTest(code=code), patch.object(sources.urllib.request,"build_opener") as opener:
                opener.return_value.open.side_effect = sources.urllib.error.HTTPError(url,code,"busy",headers,io.BytesIO())
                with self.assertRaises(sources.urllib.error.HTTPError):
                    sources.read(url)
                self.assertEqual(opener.return_value.open.call_count,1)
                self.assertFalse(sources._retry_deadlines)
