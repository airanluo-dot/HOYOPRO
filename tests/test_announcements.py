import unittest
from datetime import datetime, timedelta, timezone

from collector.announcements import merge_announcements
from collector.parser import parse_document, stable
from collector.run import ingest, materialize


START = datetime(2026, 12, 4, 13, tzinfo=timezone.utc)
PROGRAM = "《原神》7.3版本「她所眷爱的世界」前瞻特别节目"
RECAP = PROGRAM + "回顾长图"
SUMMARY = "《原神》7.3版本「她所眷爱的世界」活动汇总"
INTRO = "新版本将于十二月十六日上线。感谢各位旅行者的支持与陪伴，节目已正式公布。"
SCHEDULE = "本期活动将分三个阶段开放。完整日程和各阶段的参与条件已经在公告中公布。"


def post(channel, title, body, seconds=0, game="genshin"):
    origin = "https://www.miyoushe.com/ys/article/" if channel == "miyoushe" else "https://ys.mihoyo.com/news/"
    return {"gameId": game, "id": title + str(seconds), "sourceId": channel, "sourceTier": "P1",
            "url": origin + stable(title, seconds), "publishedAt": (START + timedelta(seconds=seconds)).isoformat(),
            "title": title, "text": body, "metadata": {"eventType": "announcement"}}


def pair(title, core, footer="", *, game="genshin", other_footer="", seconds=0):
    return [post(channel, title, core + ("\n" + tail if tail else ""), seconds + offset, game)
            for channel, tail, offset in (("website", footer, 0), ("miyoushe", other_footer, 10))]


def merge(docs):
    rows = [(dict(parse_document(doc, START.isoformat())[0], isStale=False), doc) for doc in docs]
    return sorted(merge_announcements(rows), key=lambda n: n["id"])


class AnnouncementReprints(unittest.TestCase):
    def test_six_reprints_keep_three_complete_titles_and_both_source_links(self):
        footer = "一段渠道附注。\n另一段附注。"
        shows = pair(PROGRAM, INTRO, footer) + pair(RECAP, INTRO, footer)
        self.assertEqual(len(merge(shows)), 4)  # Different titles with identical copy are one witness.
        with_headlines = [dict(row, text=row["title"] + "\n" + row["text"]) for row in shows]
        self.assertEqual(len(merge(with_headlines)), 4)
        docs = shows + pair(SUMMARY, SCHEDULE, footer)
        notices = merge(docs)
        self.assertEqual({n["title"] for n in notices}, {PROGRAM, RECAP, SUMMARY})
        self.assertEqual(len(notices), 3)
        for n in notices:
            other, = n["additionalSources"]
            self.assertEqual((n["adapterId"], other["adapterId"]), ("website", "miyoushe"))
            self.assertNotEqual(n["sourceUrl"], other["sourceUrl"])
        self.assertEqual(merge(reversed(docs)), notices)

    def test_new_footer_learned_from_independent_articles_for_this_game_and_channel(self):
        old, new = "沿着群山前进。", "在星空下相会。\n新的第二段。"
        known = pair(PROGRAM, INTRO, old) + pair(SUMMARY, SCHEDULE, old)
        first_new = pair("新公告一", INTRO, new)
        self.assertEqual(len(merge(known + first_new)), 4)
        for unrelated in (pair("另一游戏", SCHEDULE, new, game="zzz"),
                          pair("另一渠道", SCHEDULE, other_footer=new),
                          pair("新公告一", SCHEDULE, new, seconds=3600)):
            self.assertEqual(len(merge(first_new + unrelated)), 4)
        second_new = pair("新公告二", SCHEDULE, new)
        self.assertEqual(len(merge(known + first_new + second_new)), 4)
        two_channels = pair(PROGRAM, INTRO, old, other_footer=new) + pair(SUMMARY, SCHEDULE, old, other_footer=new)
        self.assertEqual(len(merge(two_channels)), 2)
        # A unique correction immediately before a recognized footer must survive.
        corrected = pair("单独更正", INTRO, "本期奖励领取截止时间提前一天。\n" + new)
        self.assertEqual(len(merge(first_new + second_new + corrected)), 4)

    def test_full_body_and_paragraph_boundaries(self):
        opening = INTRO * 9
        cases = [
            (opening + "\n奖励限 1 份。\n签名", opening + "\n奖励限 2 份。\n签名"),
            (opening, opening + "同段追加的条件"),
            ("", ""),
            (PROGRAM, PROGRAM),
        ]
        for left, right in cases:
            with self.subTest(right=right):
                self.assertEqual(len(merge([post("website", PROGRAM, left), post("miyoushe", PROGRAM, right)])), 2)
        # Both presentation titles truncate to the same string.
        long_title = "本期前瞻特别节目" * 55
        self.assertEqual(len(merge([post("website", long_title + "上", INTRO),
                                    post("miyoushe", long_title + "下", INTRO)])), 2)

    def test_only_unambiguous_editions_from_different_channels_within_a_day(self):
        site, community = pair(PROGRAM, INTRO)
        for raw in (dict(community, publishedAt=None), dict(community, publishedAt="2026-12-01"),
                    post("website", PROGRAM, INTRO, 10), post("miyoushe", PROGRAM, INTRO, 86401)):
            self.assertEqual(len(merge([site, raw])), 2)
        self.assertEqual(len(merge([site, dict(community, publishedAt="2026-12-04")])), 1)
        edge = post("miyoushe", PROGRAM, INTRO, 86400)
        self.assertEqual(len(merge([site, edge, post("in-game", PROGRAM, INTRO, 3600)])), 1)
        # One publication bridges two dates that cannot all belong to the same edition.
        self.assertEqual(len(merge([site, edge, post("in-game", PROGRAM, INTRO, 86401)])), 3)

    def test_channel_edits_and_undated_client_copy_match_only_the_correct_round(self):
        title = "「群岛」探索活动说明"
        body = INTRO + "\n2026/12/06 12:00 至 2026/12/20 16:00\n" + SCHEDULE + "\n完成三座小岛的探索后，可领取奖励。"
        site = post("website", title, body)
        community = post("miyoushe", title, body.replace(SCHEDULE, "参与入口已开放。\n" + SCHEDULE), 3600)
        client = dict(post("in-game", title, body.replace("16:00", "16:00:00"), 7200), publishedAt=None)
        earlier = post("website", title, body.replace("12/06", "11/06").replace("12/20", "11/20"), -30 * 86400)
        notices = merge([earlier, site, community, client])
        self.assertEqual(len(notices), 2)
        notice, = [n for n in notices if n["sourceUrl"] == site["url"]]
        self.assertEqual({s["sourceUrl"] for s in notice["additionalSources"]}, {client["url"], community["url"]})
        for change in (dict(client, text=client["text"].replace("16:00", "15:00")),
                       dict(client, metadata=dict(client["metadata"], server="other"))):
            self.assertEqual(len(merge([site, change])), 2)
        limited = body + "\n每人最多领取 2 份。"
        self.assertEqual(len(merge([dict(site, text=limited), dict(community, text=limited.replace("2 份", "3 份"))])), 2)

    def test_shared_dates_and_a_long_channel_footer_do_not_identify_an_article(self):
        footer = "\n参与游戏内活动的玩家，领取奖励前请核对账号和区服，详情可前往官方网站或客服中心查询。" + SCHEDULE
        left = "本次挑战将陆续开放若干场地，通关后可以参加下一阶段。" * 7
        right = "维修工作预计在当天下午完成，随后重新开放商店购买。" * 7
        docs = [post(channel, "本周安排", body + "\n2026/12/20 16:00" + footer)
                for channel, body in (("website", left), ("miyoushe", right))]
        self.assertEqual(len(merge(docs)), 2)

    def test_renamed_editions_need_independent_evidence_for_the_subject(self):
        body = INTRO + SCHEDULE + "探索时间为2026年12月6日至2026年12月20日。"
        site = post("website", "远航探索计划今日启动", body)
        client = dict(post("in-game", "远航探索计划开启，登上未知岛屿", body, 100), publishedAt=None)
        page = "https://act.mihoyo.com/events/explore/index.html?id=12"
        site["metadata"]["officialLinks"] = [page + "&utm_source=site"]
        client["metadata"]["officialLinks"] = ["javascript:openInBrowser('" + page + "&utm_source=game')"]
        self.assertEqual(len(merge([site, client])), 1)
        client["metadata"]["officialLinks"] = [page.replace("id=12", "id=13")]
        self.assertEqual(len(merge([site, client])), 2)

    def test_snapshot_preserves_sources_uses_first_publication_expiry_and_rechecks_edits(self):
        game = {"id": "genshin", "name": "原神", "lifecycle": "正式运营", "officialUrl": "https://ys.mihoyo.com/"}
        site, community = pair(PROGRAM, INTRO)
        state = {"format": 1, "sources": {}, "records": {}}
        checked = (START + timedelta(minutes=1)).isoformat()
        for raw in (site, community):
            ingest(state, game, [raw], [{"sourceId": raw["sourceId"], "ok": True}], checked)
        ingest(state, game, [], [{"sourceId": "website", "ok": False}], checked)
        files = materialize([game], state, checked)
        notice, = files["games/genshin/announcements.json"]["announcements"]
        self.assertEqual(files["games/genshin/index.json"]["announcements"], [notice])
        self.assertEqual(files["overview.json"]["games"][0]["latestAnnouncement"], notice)
        self.assertEqual(notice["sourceUrl"], site["url"])
        self.assertEqual(notice["additionalSources"][0]["sourceUrl"], community["url"])
        self.assertFalse(notice["isStale"])
        self.assertEqual(len(state["records"]), 2)
        expiry = START + timedelta(weeks=9)
        for delta, count in ((timedelta(), 1), (timedelta(milliseconds=1), 0)):
            at_boundary = materialize([game], state, (expiry + delta).isoformat())
            self.assertEqual(len(at_boundary["games/genshin/announcements.json"]["announcements"]), count)
        community["text"] += "\n更正：奖励领取时间提前一天。"
        ingest(state, game, [community], [{"sourceId": "miyoushe", "ok": True}], checked)
        self.assertEqual(len(materialize([game], state, checked)["games/genshin/index.json"]["announcements"]), 2)
