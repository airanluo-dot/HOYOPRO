import unittest

from collector.parser import parse_document
from collector.sources import relevant
from collector.run import ingest, materialize


NOW = "2026-12-01T10:00:00+08:00"
GAME = "星海示例"
VERSION = "8.1版本「星，新章」"
PUBLISHED = "2026-11-20T19:40:00+08:00"


def parse(title, body, **raw):
    doc = dict(gameId="sample", sourceId="website", sourceTier="P2", id="announcement-7",
               title=title, text=body, publishedAt=PUBLISHED, url="https://www.mihoyo.com/news/sample")
    doc.update(raw)
    return parse_document(doc, NOW, game_name=GAME)


def launches(title, body, **raw):
    return [e for e in parse(title, body, **raw)[1] if e.get("milestoneKind") == "version_launch"]


class VersionLaunch(unittest.TestCase):
    def test_notice_with_independent_launch_and_no_activity_dates(self):
        statement = VERSION + "将于12月2日正式上线，全新伙伴登场！"
        for title in ("福利速递", "致各位玩家的一封信"):
            with self.subTest(title=title):
                self.assertTrue(relevant(title, statement, GAME, PUBLISHED))
                notice, events = parse(title, statement + "\n登录即领好礼。")
                self.assertEqual(notice["title"], title)
                event, = events
                self.assertEqual((event["eventType"], event["milestoneKind"], event["version"], event["versionName"]),
                                 ("version", "version_launch", "8.1", "星，新章"))
                self.assertEqual((event["startDate"], event["startTime"], event["startTimePrecision"]),
                                 ("2026-12-02", None, "day"))
                self.assertEqual(event["startTimeConfidence"], "official_rule")
                self.assertEqual(event["sourceText"], statement)
                self.assertEqual(event["sourceUrl"], notice["sourceUrl"])
                self.assertFalse(event.get("actualOpenConfirmed"))

    def test_explicit_headline_and_repeated_body_make_one_milestone(self):
        title = VERSION+"将于12月2日正式上线！"
        for body in ("敬请期待。", title):
            with self.subTest(body=body):
                release, = launches(title, body)
                self.assertEqual(release["startDate"], "2026-12-02")

    def test_game_identity_time_precision_and_separate_event(self):
        body = "各位玩家，《星海示例》" + VERSION + "将于2026年12月2日10:30（UTC+8）正式上线。\n签到活动时间：2026/12/3 至 2026/12/8"
        _, events = parse("签到活动", body)
        activity, release = events
        self.assertEqual(activity["eventType"], "activity")
        self.assertEqual((activity["startDate"], activity["endDate"]), ("2026-12-03", "2026-12-08"))
        self.assertEqual((release["startTime"], release["startTimePrecision"], release["startTimeConfidence"]),
                         ("2026-12-02T10:30:00+08:00", "minute", "official"))
        self.assertIsNone(release["endDate"])
        self.assertIsNone(release["startDate"])

    def test_postponements_and_actual_opening_have_distinct_meanings(self):
        new, = launches("日程调整", VERSION+"将延期至12月8日上线。")
        self.assertTrue(new["launchRescheduled"])
        self.assertEqual(new["startDate"], "2026-12-08")
        tbd, = launches("日程调整", VERSION+"将延期上线，具体时间另行通知。")
        self.assertTrue(tbd["launchRescheduled"])
        self.assertIsNone(tbd["startDate"])
        self.assertIsNone(tbd["startTime"])
        opened, = launches("《星海示例》"+VERSION+"现已上线！", "欢迎回到星海。")
        self.assertTrue(opened["actualOpenConfirmed"])
        self.assertIsNone(opened["startTime"])
        self.assertIsNone(opened["startDate"])
        dated, = launches("最新公告", VERSION+"已于11月20日上午10点正式开服。")
        self.assertEqual(dated["startTime"], "2026-11-20T10:00:00+08:00")
        self.assertTrue(dated["actualOpenConfirmed"])

    def test_different_publication_windows_in_one_notice_remain_evidence(self):
        report = VERSION+"将于12月2日正式上线。\n"+VERSION+"将于12月3日正式上线。"
        events = launches("最新公告", report)
        self.assertEqual([e["startDate"] for e in events], ["2026-12-02", "2026-12-03"])
        self.assertNotEqual(events[0]["eventId"], events[1]["eventId"])
        self.assertTrue(all(e["sourceText"] in report for e in events))

    def test_prepublication_and_future_opening_require_fresh_verification(self):
        game = dict(id="sample", name=GAME, lifecycle="正式运营", officialUrl="https://www.mihoyo.com/",
                    sources=[{"id": "website"}])
        report = dict(sourceId="website", gameId="sample", ok=True)
        later = "2026-12-02T12:00:00+08:00"
        for published, statement, start in [
            ("2026-12-02T11:00:00+08:00", VERSION+"现已上线！", None),
            (None, VERSION+"已于2026年12月2日11:00正式上线。", "2026-12-02T11:00:00+08:00"),
        ]:
            with self.subTest(statement=statement):
                state = {"format": 1, "sources": {}, "records": {}}
                doc = dict(id="one", gameId="sample", sourceId="website", sourceTier="P2", title="最新公告",
                           text=statement, publishedAt=published, url="https://www.mihoyo.com/news/1")

                def snapshot(at):
                    events = materialize([game], state, at)["events.json"]["events"]
                    return [e for e in events if e.get("milestoneKind") == "version_launch"]

                ingest(state, game, [doc], [report], NOW)
                self.assertEqual(snapshot(NOW), [])
                self.assertEqual(snapshot(later), [])
                ingest(state, game, [doc], [report], later)
                confirmed, = snapshot(later)
                self.assertTrue(confirmed["actualOpenConfirmed"])
                self.assertEqual(confirmed["startTime"], start)
                self.assertIsNone(confirmed["startDate"])

    def test_scope_and_uncertain_language(self):
        for title, statement in [
            ("官方通知", VERSION+"纪念活动将于12月2日正式上线。"),
            ("《外部游戏》联动资讯", VERSION+"将于12月2日正式上线。"),
            ("最新公告", "《外部游戏》"+VERSION+"将于12月2日正式上线。"),
            ("7.9版本活动汇总", VERSION+"将于12月2日正式上线。"),
            ("前瞻直播预告", VERSION+"前瞻特别节目将于12月2日正式开启。"),
            ("版本预下载", VERSION+"将于12月2日开启预下载。"),
            ("维护公告", VERSION+"将于12月2日开启更新维护。"),
            ("最新公告", VERSION+"将于12月2日上线，但仅限测试服。"),
            ("最新公告", VERSION+"已于11月20日22:30正式上线。"),
            ("最新公告", VERSION+"预计将于12月2日上线。"),
            ("最新公告", VERSION+"将于12月2日正式上线？"),
            ("最新公告", VERSION+"将于12月2日10:30（UTC-5）上线。"),
            ("最新公告", VERSION+"于2025年11月2日上线。"),
            ("往期版本回顾", VERSION+"已于2025年11月2日上线。"),
            ("最新公告", VERSION+"延期至12月8日，当前活动延长。"),
            ("最新公告", "下载地址。\n签到时间：12月2日。\n"+VERSION+"将正式上线。"),
        ]:
            with self.subTest(statement=statement):
                self.assertFalse(launches(title, statement))
        self.assertFalse(launches("最新公告", VERSION+"将于12月2日上线。", publishedAt=None))
        self.assertFalse(launches("最新公告", VERSION+"将于2026年12月2日上线。", sourceTier=None))
        self.assertFalse(relevant("攻略合集", VERSION+"将于12月2日上线。", GAME, PUBLISHED))
