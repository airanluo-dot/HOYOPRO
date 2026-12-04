import unittest

from collector.editorial import bind_event_art
from collector.run import ingest, materialize, validate


NOW = "2026-12-04T08:00:00+00:00"
PUBLISHED = "2026-12-04T12:00:00+08:00"
GAME = {"id":"sample", "name":"示例游戏", "lifecycle":"正式运营", "officialUrl":"https://www.mihoyo.com/"}
TITLE = "8.1版本「新篇，启程」"
TRAILER = "https://upload-bbs.miyoushe.com/version.jpg"
PREVIEW = "https://upload-bbs.miyoushe.com/show.jpg"


def doc(key, title, body, channel="website", cover=None, **fields):
    raw = dict(id=key, gameId=GAME["id"], sourceId=channel, sourceTier="P1", title=title, text=body,
               url="https://www.mihoyo.com/news/"+key, publishedAt=PUBLISHED,
               metadata={"articleCover":cover} if cover else {}, images=[cover] if cover else [])
    return dict(raw, **fields)


def snapshot(docs, games=(GAME,)):
    state = {"format":1, "records":{}, "sources":{}}
    for game in games:
        sources = {d["sourceId"] for d in docs if d["gameId"] == game["id"]}
        ingest(state, game, docs, [{"sourceId":s, "ok":True} for s in sources], NOW)
    files = materialize(games, state, NOW)
    validate(files, games)
    return files


class EditorialFusion(unittest.TestCase):
    def test_mirror_with_more_subsections_keeps_its_own_artwork_scope(self):
        raw = doc("birthday", "岁悦同欢", "庆典下设两个活动。", metadata={"bodyLeadImage":TRAILER})
        primary = {"title":raw["title"], "eventType":"activity"}
        donor = [dict(primary), {"title":"「生日礼物」活动", "eventType":"reward"}]
        bind_event_art(raw, donor)
        recipient = dict(primary, editorialAssets=[])
        bind_event_art(raw, [recipient], mirror_events=donor)
        self.assertEqual(recipient["editorialAssets"], [])
        raw["metadata"]["imageSections"] = [{"heading":"「生日礼物」活动", "url":TRAILER}]
        child = dict(donor[1], editorialAssets=[])
        bind_event_art(raw, [child], mirror_events=donor)
        self.assertEqual(child["editorialAssets"][0]["method"], "named_section")
        foreign = dict(child, server="JP", editorialAssets=[])
        bind_event_art(raw, [foreign], mirror_events=donor)
        self.assertEqual(foreign["editorialAssets"], [])

    def test_combine_precise_date_version_name_and_art_across_distinct_official_stories(self):
        date = doc("date", "维护安排", "8.1版本将于2026年12月16日10:00上线。")
        preview = doc("show", "《示例游戏》"+TITLE+"前瞻特别节目", TITLE+"将于2026年12月16日上线。", "miyoushe", PREVIEW)
        for title in ("《示例游戏》8.1版本PV：「新篇，启程」", "8.1版本PV | 新篇，启程", TITLE+"主视觉海报"):
            with self.subTest(title=title):
                trailer = doc("trailer", title, "本期宣传片。", "miyoushe", TRAILER)
                files = snapshot([date, preview, trailer])
                launch, = [e for e in files["events.json"]["events"] if e.get("milestoneKind") == "version_launch"]
                self.assertEqual((launch["title"], launch["sourceUrl"], launch["startTime"]),
                                 (TITLE+"上线", date["url"], "2026-12-16T10:00:00+08:00"))
                self.assertEqual({(a["method"], a["sourceUrl"], a["url"]) for a in launch["editorialAssets"]},
                                 {("version_poster", trailer["url"], TRAILER),
                                  ("version_preview_cover", preview["url"], PREVIEW)})
                self.assertIsNone(launch["endTime"])

    def test_unrelated_sections_regions_games_and_expired_posters_stay_separate(self):
        release = doc("date", "「签到」活动", TITLE+"将于2026年12月16日上线。")
        titles = ["《示例游戏》8.1版本皮肤PV：「新篇，启程」", "8.0版本PV：「新篇，启程」",
                  "8.1版本PV：「启程」", TITLE+"活动总览", "《其他游戏》8.1版本PV：「新篇，启程」",
                  TITLE+"前瞻特别节目"]
        other_game = dict(GAME, id="another", name="另一游戏")
        poster = doc("foreign", "8.1版本PV | 新篇，启程", "预告片。", "miyoushe", TRAILER)
        files = snapshot([release, *(doc(str(i), title, "见图。", cover=TRAILER) for i,title in enumerate(titles)),
                          dict(poster, gameId="another"), dict(poster, id="old", publishedAt="2026-09-01T00:00:00Z"),
                          dict(poster, metadata={"articleCover":TRAILER,"server":"JP"}),
                          dict(poster, id="unverified", sourceTier="P3")], (GAME, other_game))
        launch, = [e for e in files["events.json"]["events"] if e.get("milestoneKind") == "version_launch"]
        self.assertEqual(launch["editorialAssets"], [])

    def test_reprint_supplies_its_cover_even_if_only_the_other_copy_yields_a_dated_event(self):
        title = "「擂台」活动"
        body = "活动时间：2026/12/03 10:00 至 2026/12/09 18:00。"
        text = doc("source", title, body, sourceTier="P0")
        image = doc("image", title, body, "miyoushe", TRAILER,
                    metadata={"eventType":"announcement","articleCover":TRAILER})
        files = snapshot([text, image])
        notice, = files["games/sample/announcements.json"]["announcements"]
        self.assertEqual(notice["sourceUrl"], text["url"])
        self.assertEqual(notice["assets"], [{"url":TRAILER,"sourceUrl":image["url"],"alt":title}])
        event, = files["events.json"]["events"]
        self.assertEqual((event["sourceUrl"], event["endTime"]), (text["url"], "2026-12-09T18:00:00+08:00"))
        self.assertEqual(event["editorialAssets"], [{"url":TRAILER, "method":"publisher_cover",
                                                     "sourceUrl":image["url"], "evidence":title}])

    def test_matching_activity_can_fill_an_agreed_condition(self):
        title = "8.1版本「擂台」活动"
        body = "活动时间：2026/12/03 10:00 至 2026/12/09 18:00。"
        primary = doc("main", title, "活动时间：2026年12月3日至2026年12月9日。", sourceTier="P0")
        extra = doc("extra", title, body+"\n参与条件\n等级达到十级。", "miyoushe", TRAILER)
        event, = snapshot([primary, extra])["events.json"]["events"]
        self.assertEqual(event["conditions"], "等级达到十级。")
        self.assertEqual(event["endTime"], "2026-12-09T18:00:00+08:00")
        self.assertEqual(event["editorialAssets"][0]["sourceUrl"], extra["url"])
        other = doc("other", title, body+"\n参与条件\n等级达到十五级。", "in-game")
        event, = snapshot([primary, extra, other])["events.json"]["events"]
        self.assertFalse(event.get("conditions"))
