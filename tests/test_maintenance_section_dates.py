"""A maintenance notice's window is not a release announcement."""
import unittest

from collector.parser import PARSER_VERSION, instant, parse_document, status
from collector.run import ingest, materialize, migrate_records

NOW = "2026-12-14T15:02:26+00:00"
WINDOW = "〓更新维护信息〓\n2026/12/16 06:00开始，预计5个小时完成。"
OTHER_TIMES = "\n〓更新维护补偿范围〓\n2026/12/16 06:00前达到资格。\n12月16日07:00发布更新说明。"
GAME = dict(id="genshin", name="原神", lifecycle="正式运营", officialUrl="https://ys.mihoyo.com/",
            sources=[{"id":"miyoushe"},{"id":"in-game"}])

def doc(source="miyoushe", **overrides):
    base = dict(gameId="genshin", id="miyoushe:80246600", sourceId=source, sourceTier="P1",
                title="7.3版本更新维护预告", text=WINDOW + OTHER_TIMES,
                publishedAt="2026-12-14T11:10:10+08:00",
                url="https://www.miyoushe.com/ys/article/80246600")
    if source == "in-game":
        base.update(id="in-game:22079", sourceTier="P0", publishedAt=None,
                    url="https://hk4e-ann-api.mihoyo.com/common/hk4e_cn/announcement/api/getAnnContent")
    base.update(overrides)
    return base

class MaintenanceSectionDates(unittest.TestCase):
    def test_window_and_confirmation_are_separate(self):
        for source in ("miyoushe", "in-game"):
            with self.subTest(source=source):
                evidence = doc(source)
                if source == "in-game":
                    evidence["text"] = evidence["text"].replace("\n", " ")
                _, events = parse_document(evidence,NOW,game_name="原神")
                event, = events
                self.assertEqual(event["eventType"],"maintenance")
                self.assertEqual(event["startTime"],"2026-12-16T06:00:00+08:00")
                self.assertEqual(event["expectedEndTime"],"2026-12-16T11:00:00+08:00")
                self.assertTrue(event["endIsExpected"])
                self.assertFalse(event["actualOpenConfirmed"])
                self.assertNotIn("endEvidenceState",event)
                for at, expected in [("05:59:59","upcoming"),("06:00:00","active"),
                                     ("07:00:00","active"),("11:00:00","awaiting_confirmation"),
                                     ("12:00:00","awaiting_confirmation")]:
                    self.assertEqual(status(event,instant("2026-12-16T"+at+"+08:00")),expected)

    def test_same_window_from_miyoushe_and_game_is_one_event(self):
        state={"format":1,"records":{},"sources":{}}
        reports=[{"sourceId":id_,"ok":True} for id_ in ("miyoushe","in-game")]
        ingest(state,GAME,[doc(),doc("in-game")],reports,NOW)
        records=materialize([GAME],state,NOW)["games/genshin/schedule.json"]["events"]
        timed=[e for e in records if e["eventType"]=="maintenance"]
        self.assertEqual(len(timed),1)
        self.assertEqual(timed[0]["sourceId"],"in-game:22079")
        self.assertEqual(timed[0]["additionalSources"][0]["sourceId"],"miyoushe:80246600")
        self.assertFalse(timed[0]["actualOpenConfirmed"])

    def test_compensation_news_and_unspecified_end_are_not_reopening_evidence(self):
        for text in (OTHER_TIMES, "〓更新维护信息〓\n2026/12/16 06:00开始，结束时间另行通知。"):
            _, events=parse_document(doc(text=text),NOW,game_name="原神")
            event,=events
            self.assertIsNone(event.get("expectedEndTime"))
            self.assertFalse(event["actualOpenConfirmed"])

    def test_non_official_and_other_servers_do_not_gain_certainty(self):
        for evidence in (doc(sourceTier=None), doc(metadata={"server": "OS"}),
                         doc(metadata={"timezone": "America/New_York"}), doc(title="7.3版本更新维护预告（测试服）"),
                         doc(text=WINDOW.replace("5个小时", "0个小时"))):
            with self.subTest(evidence=evidence):
                _, events = parse_document(evidence, NOW, game_name="原神")
                self.assertFalse(any(e.get("expectedEndTime") for e in events))

    def test_explicit_reopening_and_structured_times_take_precedence(self):
        _, (opened,) = parse_document(doc(title="7.3版本更新维护公告：服务器现已开放"), NOW)
        self.assertTrue(opened["actualOpenConfirmed"])
        self.assertEqual(status(opened, instant(NOW)), "ended")
        revised = {"evidenceTimeText": "预计结束时间调整至12:00", "endTime": "2026-12-16T12:00:00+08:00"}
        _, (event,) = parse_document(doc(metadata=revised), NOW)
        self.assertEqual(event["endTime"], revised["endTime"])
        self.assertNotIn("expectedEndTime", event)

    def test_retained_v1111_announcement_is_reparsed_once_without_a_new_fetch(self):
        state = {"format": 1, "records": {}, "sources": {}}
        ingest(state, GAME, [doc()], [{"sourceId": "miyoushe", "ok": True}], NOW)
        row, = state["records"].values()
        row.update(parserVersion="1.11.1", events=[{"eventType": "maintenance", "startTime": None}])
        self.assertEqual(migrate_records([GAME], state), 1)
        self.assertEqual(migrate_records([GAME], state), 0)
        self.assertEqual(row["parserVersion"], PARSER_VERSION)
        self.assertEqual(row["events"][0]["startTime"], "2026-12-16T06:00:00+08:00")
        self.assertEqual(row["events"][0]["expectedEndTime"], "2026-12-16T11:00:00+08:00")
        self.assertEqual((row["updatedAt"], row["lastVerifiedAt"], row["revisions"]), (NOW, NOW, []))
