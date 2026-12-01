import unittest

from collector.activity_identity import activity_title, same_activity_window


class ActivityIdentityTests(unittest.TestCase):
    def test_category_labels_do_not_supply_the_activity_name(self):
        def key(title, kind="activity"):
            return activity_title({"title": title, "eventType": kind})

        self.assertEqual(key("【公告】晚秋拾光丨参与活动获取3★圣痕等奖励"),
                         key("晚秋拾光丨参与活动获取3★圣痕等奖励"))
        self.assertNotEqual(key("【公告】晚秋拾光"), key("【公告】双核协战"))
        self.assertNotEqual(key("「七圣召唤」热斗模式：奇策竞驰"), key("「七圣召唤」铸境研炼：无量疾战"))
        self.assertNotEqual(key("「同名活动」第一期"), key("「同名活动」第二期"))
        self.assertNotEqual(key("「同名活动」参赛时间"), key("「同名活动」兑换时间"))
        self.assertEqual(key("「奇域拾光季」——《原神》网页活动上线！", "web"),
                         key("「奇域拾光季」网页活动正式开启，参与活动领取限时奖励！", "web"))

    def test_version_start_and_verified_end_identify_one_run(self):
        game = dict(eventType="activity", version="4.7", startCondition="4.7版本更新后",
                    endTime="2026-12-23T03:59:00+08:00", startTimeConfidence="official",
                    endTimeConfidence="official")
        official = dict(game, startDate="2026-11-11")
        self.assertTrue(same_activity_window(game, official))
        for changes in ({"version": "4.8"}, {"endTime": "2026-12-24T03:59:00+08:00"},
                        {"startCondition": "即日起"}, {"endTimeConfidence": "unverified"},
                        {"reviewRequired": True}, {"endTime": None}):
            with self.subTest(changes=changes):
                self.assertFalse(same_activity_window(game, dict(official, **changes)))
        self.assertFalse(same_activity_window(dict(game, startDate="2026-11-12"), official))
        self.assertFalse(same_activity_window(dict(game, eventType="banner"), official))

    def test_entire_version_requires_evidence_from_both_portals(self):
        whole = dict(eventType="activity", limitedToVersion="7.2", endCondition="7.2版本结束前",
                     startTimeConfidence="official", endTimeConfidence="official")
        self.assertTrue(same_activity_window(whole, whole.copy()))
        for changes in ({"limitedToVersion": "7.3"}, {"endCondition": None}, {"startCondition": "即日起"}):
            self.assertFalse(same_activity_window(whole, dict(whole, **changes)))
