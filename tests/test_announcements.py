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

    def test_known_publication_time_unique_channel_and_pairwise_time_window(self):
        site, community = pair(PROGRAM, INTRO)
        for raw in (dict(community, publishedAt=None), dict(community, publishedAt="2026-12-04"),
                    post("website", PROGRAM, INTRO, 10), post("miyoushe", PROGRAM, INTRO, 901)):
            self.assertEqual(len(merge([site, raw])), 2)
        edge = post("miyoushe", PROGRAM, INTRO, 900)
        self.assertEqual(len(merge([site, edge])), 1)
        self.assertEqual(len(merge([site, edge, post("in-game", PROGRAM, INTRO, 600)])), 1)
        self.assertEqual(len(merge([site, edge, post("in-game", PROGRAM, INTRO, 910)])), 3)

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
