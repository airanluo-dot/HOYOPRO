import unittest

from collector.parser import parse_document
from collector.sources import relevant

NOW = "2026-12-02T00:27:49+08:00"


def parse(title, body, published="2026-11-20T19:40:00+08:00", game="zzz", name="绝区零"):
    raw = dict(gameId=game, id="test", sourceId="website", sourceTier="P2", url="https://zzz.mihoyo.com/test",
               title=title, text=body, publishedAt=published)
    return parse_document(raw, NOW, game_name=name)


class SignalSearch(unittest.TestCase):
    def test_channel_formats_follow_evidence_under_an_unregistered_game(self):
        note = "8.6版本更新后，S级邦布[甲]将永久加入邦布频段。"
        self.assertTrue(relevant("「新伙伴」上新说明", note, "样例游戏"))
        _, (preview,) = parse("8.6版本福利速递", "1月1日后，《样例游戏》代理人「乙」将加入限时调频。",
                              game="unregistered", name="样例游戏")
        self.assertEqual((preview["gameId"], preview["availableCharacters"]), ("unregistered", ["乙"]))
        self.assertIsNone(preview["startTime"])
        _, (pool,) = parse("「无名星」音擎频段", "限定S级音擎[丙]的获取概率提升！",
                           game="unregistered", name="样例游戏")
        self.assertEqual((pool["title"], pool["upEquipment"]), ("「无名星」音擎频段", ["丙"]))

    def test_individual_windows_rosters_and_trial_footer(self):
        _, events = parse("8.1版本限时频段（下期）",
            "本期代理人与音擎调频活动时间为：8.1版本更新后 ~ 2027/1/12 14:59\n"
            "「星灯」调频活动\n活动期间，限定S级代理人[甲(火·异常)]、[乙]的调频获取概率将大幅提升！\n"
            "※ 本频段的保底继承。\n"
            "「星音」调频活动\n调频时间：2026/12/11 12:00 ~ 2027/1/10 11:59\n"
            "限定S级音擎[丙]的调频获取概率将大幅提升！\n"
            "【台前试镜 - 试玩关卡】活动\n活动时间：2026/12/2 09:00 ~ 2026/12/3 18:00\n试玩角色[丁]")
        first, second = events
        self.assertEqual(first["title"], "「星灯」调频活动")
        self.assertEqual(first["upCharacters"], ["甲(火·异常)", "乙"])
        self.assertEqual((first["startCondition"], first["startTime"], first["endTime"]),
                         ("8.1版本更新后", None, "2027-01-12T14:59:00+08:00"))
        self.assertEqual(second["upEquipment"], ["丙"])
        self.assertEqual(second["upCharacters"], [])
        self.assertEqual((second["startTime"], second["endTime"]),
                         ("2026-12-11T12:00:00+08:00", "2027-01-10T11:59:00+08:00"))
        self.assertEqual(first["phase"], "下期")
        self.assertIn("星音", second["sourceText"])
        self.assertIn("2027/1/10", second["originalTimeText"])

    def test_summary_is_not_a_named_pool_or_implied_up(self):
        _, (summary,) = parse("8.1版本限时频段",
            "本期调频活动时间为：8.1版本更新后 ~ 2027/1/12 14:59。\n"
            "活动期间，限定S级代理人[甲]、[乙]的调频获取概率将大幅提升！\n"
            "活动期间，限定S级音擎[丙]、[丁]的调频获取概率将大幅提升！")
        self.assertTrue(summary["bannerSummary"])
        self.assertEqual((summary["upCharacters"],summary["upEquipment"]), (["甲","乙"],["丙","丁"]))
        _, (roundup,) = parse("8.1版本内容一览（上期）", "S级代理人[甲]、[乙]与S级音擎[丙]、[丁]加入限时频段~")
        self.assertTrue(roundup["bannerSummary"])
        self.assertEqual((roundup["availableCharacters"], roundup["availableEquipment"]), (["甲","乙"],["丙","丁"]))
        self.assertEqual(roundup["upCharacters"], [])
        self.assertEqual(roundup["phase"], "上期")
        self.assertIsNone(roundup["startTime"])

    def test_preview_keeps_date_lower_bound_and_acquisition_separate(self):
        _, (preview,) = parse("8.1版本福利速递", "参与活动免费领取邦布「乙」。\n"
            "1月1日后，《绝区零》x 《乙》联动代理人「丙」也将加入「限时调频」。")
        self.assertTrue(preview["bannerPreview"] and preview["bannerAnnounced"])
        self.assertEqual(preview["availableCharacters"], ["丙"])
        self.assertEqual((preview["startCondition"], preview["startAfterDate"]), ("1月1日后", "2027-01-01"))
        self.assertIsNone(preview["startDate"])
        self.assertIsNone(preview["endTime"])
        self.assertEqual(preview["upCharacters"], [])
        _, (other,) = parse("8.1版本福利", "1月1日后参与活动领取奖励，代理人「丙」也将加入「限时调频」。")
        self.assertNotIn("startAfterDate", other)
        for text in ("1月1日后，《其他游戏》联动代理人「甲」将加入限时调频。", "代理人「甲」将加入限时调频？"):
            _, unrelated = parse("8.1版本福利", text)
            self.assertFalse([e for e in unrelated if e["eventType"] == "banner"])

    def test_only_an_explicit_bangboo_channel_window_is_a_banner(self):
        title = "「搭档」上新说明"
        body = "8.1版本更新后，S级邦布[梦布]将永久加入邦布频段。"
        self.assertTrue(relevant(title, body, "绝区零"))
        notice, events = parse(title, body)
        self.assertEqual(notice["eventType"], "announcement")
        self.assertFalse(events)
        _, (limited,) = parse("8.1版本限时频段",
            "本期调频活动时间为：2026/12/11 12:00 ~ 2027/1/10 11:59\n"
            "「额外搭档」邦布频段\n活动期间，限定S级邦布[云布]的调频获取概率将大幅提升！")
        self.assertEqual(limited["upBangboo"], ["云布"])
        self.assertEqual(limited["upCharacters"], [])
        self.assertEqual(limited["upEquipment"], [])
        _, freebies = parse("8.1版本福利速递","活动期间登录领取限定代理人「甲」，免费领取邦布「乙」。")
        self.assertFalse([e for e in freebies if e["eventType"] == "banner"])
