"""A release statement confirms the patch, not the planned end of maintenance."""
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from collector import sources
from collector.parser import instant
from collector.run import ingest, materialize, validate

GAMES = json.loads((Path(__file__).parents[1] / "config/games.json").read_text())
GAME = next(g for g in GAMES if g["id"] == "genshin")
FEED = next(s for s in GAME["sources"] if s["id"] == "miyoushe")
NOW = "2026-12-16T12:00:00+08:00"
OPEN = "https://www.miyoushe.com/ys/article/80292337"


def article(key, title, body, published="2026-12-14T11:10:10+08:00", **fields):
    return dict(gameId=GAME["id"], id="miyoushe:"+key, sourceId="miyoushe", sourceTier="P1",
                title=title, text=body, publishedAt=published, url="https://www.miyoushe.com/ys/article/"+key, **fields)


SCHEDULE = article("79995848", "版本前瞻特别节目", "《原神》7.3版本「她所眷爱的世界」将于2026年12月16日上线。")
NOTICE = article("80246600", "7.3版本更新维护预告", "〓更新维护信息〓\n2026/12/16 06:00开始，预计5个小时完成。")
PATCH = article("80289972", "「她所眷爱的世界」7.3版本更新说明", "〓更新时间〓\n2026/12/16 06:00开始，预计5个小时完成。",
                "2026-12-16T07:00:12+08:00")
PROOF = article("80292337", "7.3版本游戏问题集中反馈", "7.3版本「她所眷爱的世界」现已开启！旅行者如果遇到问题想反馈，"
                "可以反馈到集中帖内。", "2026-12-16T09:40:29+08:00")


def snapshot(*docs, now=NOW):
    state = {"format": 1, "records": {}, "sources": {}}
    ingest(state, GAME, list(docs), [{"sourceId": "miyoushe", "ok": True}], now)
    result = materialize([GAME], state, now)
    validate(result, [GAME])
    return result


class PatchOpening(unittest.TestCase):
    def test_each_registered_game_is_isolated_with_and_without_proof(self):
        # Exercise the shared logic with synthetic notices, including games not yet live.
        for parity in (0, 1):
            state = {"format": 1, "records": {}, "sources": {}}
            for index, game in enumerate(GAMES):
                docs = [article("schedule", "版本公告", f'《{game["name"]}》8.1版本将于2026年12月16日上线。'),
                        article("notice", "8.1版本更新维护预告", NOTICE["text"]),
                        article("patch", "8.1版本更新说明", PATCH["text"])]
                if index % 2 == parity:
                    docs.append(article("proof", "官方公告", "8.1版本现已开启！", PROOF["publishedAt"]))
                ingest(state, game, [dict(d, gameId=game["id"]) for d in docs], [{"sourceId": "miyoushe", "ok": True}], NOW)
            files = materialize(GAMES, state, NOW)
            validate(files, GAMES)
            for index, game in enumerate(GAMES):
                opened = index % 2 == parity
                with self.subTest(game=game["id"], opened=opened):
                    events = files[f'games/{game["id"]}/index.json']["events"]
                    window, = [e for e in events if e["eventType"] == "maintenance"]
                    launch, = [e for e in events if e.get("milestoneKind") == "version_launch"]
                    self.assertEqual(window["status"], "ended" if opened else "awaiting_confirmation")
                    self.assertEqual(launch["status"], "ended" if opened else "scheduled_today")
                    self.assertEqual(window["actualOpenConfirmed"], opened)
                    self.assertIsNone(launch["startTime"])

    def test_verified_customer_service_post_confirms_both_before_estimate(self):
        uid = "75276557"
        item = {"post": {"uid": uid, "game_id": 2, "post_id": "80292337", "subject": PROOF["title"],
                         "structured_content": json.dumps([{"insert": PROOF["text"]}]), "created_at": 1797385229},
                "user": {"uid": uid, "certification": {"type": 1, "label": "原神1号客服娘"}}}
        self.assertEqual(FEED["authors"][uid], item["user"]["certification"]["label"])
        feed = dict(FEED, authors={uid: FEED["authors"][uid]})
        with patch.object(sources, "api", side_effect=[{"list": []}]*3 + [{"list": [item]}]):
            proof, = sources.miyoushe(GAME, feed)
        self.assertEqual((proof["url"], proof["publishedAt"]), (OPEN, PROOF["publishedAt"]))
        result = snapshot(SCHEDULE, NOTICE, PATCH, proof, now="2026-12-16T09:41:00+08:00")
        events = result["events.json"]["events"]
        launch, = [e for e in events if e.get("milestoneKind") == "version_launch"]
        window, = [e for e in events if e["eventType"] == "maintenance"]
        for event in (launch, window):
            self.assertEqual((event["status"], event["actualOpenConfirmed"], event["actualOpenSourceUrl"]),
                             ("ended", True, OPEN))
        self.assertEqual((launch["startDate"], launch["startTime"]), ("2026-12-16", None))
        self.assertEqual(window["expectedEndTime"], "2026-12-16T11:00:00+08:00")
        self.assertIsNone(window["endTime"])
        self.assertEqual(window["openingNoticeUntil"], instant("2026-12-17T04:00:00+08:00").timestamp() * 1000)
        self.assertEqual({s["sourceId"] for s in [window, *window["additionalSources"]]}, {NOTICE["id"], PATCH["id"]})
        self.assertFalse(result["games/genshin/schedule.json"]["events"])
        self.assertFalse(result["overview.json"]["ending"])
        self.assertEqual([window["eventId"]], next(e for e in events if e["sourceId"] == PATCH["id"]
                                                   and e["eventType"] == "version")["relatedEvents"])

    def test_elapsed_estimate_or_unrelated_claims_are_not_openings(self):
        for extra in ([], [dict(PROOF, sourceTier="P3")], [dict(PROOF, metadata={"server": "OS"})],
                      [dict(PROOF, title="测试服7.3版本游戏问题集中反馈")],
                      [dict(PROOF, publishedAt="2026-12-16T13:00:00+08:00")],
                      [dict(PROOF, text="7.3版本更新后，部分设备存在已知问题。")],
                      [article("other", "版本公告", "7.2版本现已开启！")]):
            with self.subTest(extra=extra):
                events = snapshot(NOTICE, PATCH, SCHEDULE, *extra)["events.json"]["events"]
                window, = [e for e in events if e["eventType"] == "maintenance"]
                launch, = [e for e in events if e.get("milestoneKind") == "version_launch" and e["server"] == "CN" and e["version"] == "7.3"]
                self.assertEqual((window["status"], launch["status"]), ("awaiting_confirmation", "scheduled_today"))
                self.assertFalse(window["actualOpenConfirmed"])
                self.assertNotIn("actualOpenSourceUrl", window)
                self.assertNotIn("openingNoticeUntil", window)

    def test_separate_windows_and_no_duplicate_parent(self):
        other = article("later", "7.3版本更新维护预告", "【更新时间】2026/12/16 15:00 开始，预计需要2个小时")
        events = snapshot(PATCH, NOTICE, PROOF, other)["events.json"]["events"]
        windows = [e for e in events if e["eventType"] == "maintenance"]
        self.assertEqual([(w["startTime"][11:16], w["status"]) for w in windows], [("06:00", "ended"), ("15:00", "upcoming")])

    def test_a_later_repost_does_not_revive_the_notice(self):
        repost = article("repost", PROOF["title"], PROOF["text"], "2026-12-17T08:00:00+08:00")
        events = snapshot(NOTICE, SCHEDULE, repost, PROOF, now="2026-12-17T09:00:00+08:00")["events.json"]["events"]
        window, = [e for e in events if e["eventType"] == "maintenance"]
        self.assertEqual(window["actualOpenSourceUrl"], OPEN)
        self.assertEqual(window["openingNoticeUntil"], instant("2026-12-17T04:00:00+08:00").timestamp() * 1000)

    def test_actual_time_and_daily_reset_are_independent_of_collection(self):
        notice = article("preview", "8.1版本更新维护预告", "【更新时间】2026/12/15 23:00开始，预计5个小时")
        proof = article("live", "官方公告", "8.1版本已于2026年12月16日03:25正式开服。", "2026-12-16T03:30:00+08:00")
        for now in ("2026-12-16T03:31:00+08:00", NOW):
            events = snapshot(notice, proof, now=now)["events.json"]["events"]
            window, = [e for e in events if e["eventType"] == "maintenance"]
            self.assertEqual(window["status"], "ended")
            self.assertEqual(window["endTime"], "2026-12-16T03:25:00+08:00")
            self.assertEqual(window["endTimePrecision"], "minute")
            self.assertEqual(window["openingNoticeUntil"], instant("2026-12-16T04:00:00+08:00").timestamp() * 1000)

    def test_explicit_windows_are_plans_and_server_scopes_stay_separate(self):
        notices = [
            article("b", "V13.5版本更新维护通知", "【维护时间】2026年12月16日09:00~2026年12月16日14:00\n【维护范围】B服"),
            article("cn", "V13.5版本更新维护通知", "【维护时间】2026年12月16日09:00~2026年12月16日16:00\n【维护范围】国服、混服"),
            article("short", "9.2版本维护通知、新活动预告", ">>维护时间\n12月16日06:00~11:00"),
            article("future", "6.3版本更新丨12月17日08:00停服更新公告", "我们将于12月17日（周四）08:00至13:00进行停服更新维护，待维护完毕后重新开启。"),
        ]
        events = snapshot(*notices, now="2026-12-17T13:00:01+08:00")["events.json"]["events"]
        windows = [e for e in events if e["eventType"] == "maintenance"]
        self.assertEqual(len(windows), 4)
        self.assertEqual({(e["server"], e["expectedEndTime"][11:16]) for e in windows},
                         {("B服", "14:00"), ("国服、混服", "16:00"), ("CN", "11:00"), ("CN", "13:00")})
        self.assertTrue(all(e["status"] == "awaiting_confirmation" and e["endIsExpected"] for e in windows))
