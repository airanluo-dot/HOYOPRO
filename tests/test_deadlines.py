"""Regression coverage for announcement windows that mix version conditions, dates and distinct subjects."""
import unittest

from collector.parser import instant, parse_document, status, time_value
from collector.run import ingest, materialize

CHECKED = "2026-11-30T09:00:00+00:00"


def parse(title, body, *, game="starrail", published="2026-09-27T11:00:16+08:00", metadata=None):
    raw = dict(id="notice",gameId=game,sourceTier="P1",sourceId="miyoushe",title=title,text=body,
               url="https://www.miyoushe.com/sr/article/78445058",publishedAt=published,
               metadata=metadata or {},images=[])
    return parse_document(raw,CHECKED)


class GiveawayPreviewRegressions(unittest.TestCase):
    # Title and opening sentence from the retained miyoushe:80095011 record.
    preview = "4.8版本「来自胶卷的旅客」前瞻特别节目"
    title = "【转发抽奖】" + preview + "预告"
    broadcast = "《崩坏：星穹铁道》" + preview + "将于2026年12月11日19:30正式播出。"
    giveaway_window = "2026年12月7日 - 2026年12月11日 18:00\n\n活动期间转发本帖，即可参与活动抽奖"
    checked = "2026-12-09T01:00:41+00:00"

    def raw(self, **overrides):
        return dict({
            "id": "miyoushe:80095011", "gameId": "starrail", "sourceId": "miyoushe", "sourceTier": "P1",
            "url": "https://www.miyoushe.com/sr/article/80095011", "title": self.title,
            "publishedAt": "2026-12-07T18:00:12+08:00",
            "text": self.broadcast + "\n\n" + self.giveaway_window, "metadata": {"officialLinks": []},
        }, **overrides)

    def test_official_preview_appears_in_schedule_without_a_room_link(self):
        game = {"id": "starrail", "name": "崩坏：星穹铁道", "lifecycle": "正式运营",
                "officialUrl": "https://sr.mihoyo.com/"}
        state = {"format": 1, "records": {}, "sources": {}}
        raw = self.raw()
        ingest(state, game, [raw], [{"sourceId": "miyoushe", "ok": True}], self.checked)
        files = materialize([game], state, self.checked)
        notice, = files["games/starrail/announcements.json"]["announcements"]
        event, = files["games/starrail/schedule.json"]["events"]
        for entry in (notice, event):
            self.assertEqual(entry["title"], raw["title"])
            self.assertEqual(entry["sourceId"], raw["id"])
            self.assertEqual(entry["sourceUrl"], raw["url"])
        self.assertEqual((event["eventType"], event["version"], event["status"]), ("livestream", "4.8", "upcoming"))
        self.assertEqual(event["startTime"], "2026-12-11T19:30:00+08:00")
        self.assertIsNone(event["endTime"])
        self.assertIsNone(event["endDate"])

    def test_giveaway_activity_time_does_not_set_either_broadcast_boundary(self):
        raw = self.raw(text=self.broadcast + "\n\n活动时间：" + self.giveaway_window)
        _, (event,) = parse_document(raw, self.checked)
        self.assertEqual(event["startTime"], "2026-12-11T19:30:00+08:00")
        self.assertEqual(event["milestoneKind"], "broadcast_start")
        self.assertIsNone(event["endTime"])
        self.assertIsNone(event["endDate"])

    def test_giveaway_exception_requires_a_trusted_preview_with_a_broadcast_clock(self):
        for raw in (
            self.raw(title="【转发抽奖】星轨通票送不停", text=self.giveaway_window),
            self.raw(title="【转发抽奖】转发「" + self.preview + "」赢好礼"),
            self.raw(title=self.title + "回顾长图"),
            self.raw(title=self.title.replace("转发抽奖", "已开奖")),
            self.raw(text="活动时间：" + self.giveaway_window),
            self.raw(text=self.broadcast.replace("正式播出", "正式开启") + "\n" + self.giveaway_window),
            self.raw(text=self.broadcast.replace("19:30", "") + "\n" + self.giveaway_window),
            self.raw(sourceTier="P3"),
        ):
            with self.subTest(title=raw["title"], body=raw["text"], tier=raw["sourceTier"]):
                self.assertEqual(parse_document(raw, self.checked), (None, []))


class OfficialDeadlineRegressions(unittest.TestCase):
    def test_ghost_limited_window_survives_permanent_gameplay(self):
        _, (e,) = parse("「爱，幽灵与机器人」活动说明",
                        "▌限时活动期\n2026/09/28 4.6版本更新后 - 2026/11/11 03:59\n"
                        "※限时活动结束后，「爱，幽灵与机器人」将收录至「常时传略」中，开拓者可继续体验常驻玩法。")
        self.assertEqual((e["startDate"],e["startTime"],e["startTimePrecision"]),("2026-09-28",None,"day"))
        self.assertEqual((e["startCondition"],e["version"]),("4.6版本更新后","4.6"))
        self.assertEqual(e["endTime"],"2026-11-11T03:59:00+08:00")
        self.assertEqual(e["availabilityScope"],"limited_rewards")
        self.assertIn("常时传略",e["permanentContentNote"])
        self.assertEqual(status(e,instant(CHECKED)),"ended")

    def test_window_preserves_hour_precision_for_chinese_clock(self):
        _, (e,) = parse("小队活动","活动日期：2026年12月1日下午一点 ～ 2026年12月2日下午3时整")
        self.assertEqual(e["startTime"],"2026-12-01T13:00:00+08:00")
        self.assertEqual(e["endTimePrecision"],"hour")
        self.assertEqual(time_value("2026年12月2日晚上八点半"),("minute","2026-12-02T20:30:00+08:00"))

    def test_music_reward_ends_before_individual_redemption(self):
        _, (event, redemption) = parse("听歌领80星琼！歌曲「无中生有」音乐活动正式上线",
            "▌活动时间\n2026/11/12 12:00 - 2026/11/29 23:59\n兑换码有效期截止至2026年12月31日 23:59，请及时兑换。")
        self.assertEqual((event["eventType"],event["endTime"]),("activity","2026-11-29T23:59:00+08:00"))
        self.assertEqual((redemption["eventType"],redemption["endTime"]),("claim","2026-12-31T23:59:00+08:00"))
        self.assertIn(redemption["eventId"],event["relatedEvents"])
        self.assertEqual(status(event,instant(CHECKED)),"ended")

    def test_separate_limited_task_and_story_start(self):
        _, (story, reward) = parse("「海正用火的声音歌唱」全新主线更新，参与获取水晶等奖励",
            "=====全新主线=====\n【开放时间】10月5日10:00\n=====崭新的伊始=====\n"
            "【活动时间】10月5日10:00~11月26日04:00\n完成主线相关限时任务即可领取奖励。",game="honkai3",
            published="2026-10-04T18:00:12+08:00")
        self.assertEqual(story["startTime"],"2026-10-05T10:00:00+08:00")
        self.assertIsNone(story["endTime"])
        self.assertEqual((reward["eventType"],reward["endTime"]),("reward","2026-11-26T04:00:00+08:00"))

    def test_explicit_shop_section_does_not_extend_main_activity(self):
        _, (main,shop)=parse("甜趣沙集丨面板活动","=====面板活动「甜趣沙集」=====\n【活动时间】9.1版本更新后~11月26日04:00\n"
            "=====活动商店「蜜语甜铺」=====\n【活动时间】9.1版本更新后~12月3日04:00",game="honkai3")
        self.assertEqual((main["endTime"],shop["endTime"]),("2026-11-26T04:00:00+08:00","2026-12-03T04:00:00+08:00"))
        self.assertEqual(shop["eventType"],"shop")

    def test_historical_year_is_not_machines_current_year(self):
        _, (first,second)=parse("周年活动丨投向远方的思念",
            "活动时间\n3月29日 4:00 ~ 4月29日 4:00\n\n活动内容\n按时寄送。\n\n十周年回忆录\n\n"
            "活动时间\n3月29日 12:00~4月28日 24:00",game="ggz",published="2024-03-28T15:00:26+08:00")
        self.assertEqual((first["endTime"],second["endTime"]),("2024-04-29T04:00:00+08:00","2024-04-29T00:00:00+08:00"))
        self.assertEqual(second["endTimeConfidence"],"official_rule")
        self.assertIsNone(time_value("2024年4月28日24:01"))

    def test_missing_year_without_nearby_anchor_does_not_create_exact_time(self):
        _, (e,) = parse("限时活动","活动时间：1月2日10:00~1月3日14:00",published="2026-07-20T12:00:00+08:00")
        self.assertIsNone(e["startTime"]);self.assertIsNone(e["endTime"])

    def test_chinese_update_date_and_relative_new_year(self):
        _, (e,) = parse("活动女神之影开启","▶活动时间：2026年12月28日更新后至1月5日",game="tears")
        self.assertEqual(e["eventType"],"banner")
        self.assertEqual((e["startDate"],e["endDate"],e["startTime"],e["endTime"]),("2026-12-28","2027-01-05",None,None))
        self.assertEqual(e["startCondition"],"更新后")

    def test_eligibility_and_foreign_server_times_do_not_become_cn_window(self):
        _, (e,) = parse("主活动","活动时间：2026/12/2 10:00 ~ 2026/12/3 11:00（UTC+9）\n账号注册截止时间：2026/11/1 00:00")
        self.assertIsNone(e["startTime"]);self.assertIsNone(e["endTime"])

    def test_deadline_without_start_and_unknown_official_state(self):
        _, (e,) = parse("测试招募","本次招募将于2026/10/03 18:00截止。")
        self.assertIsNone(e["startTime"]);self.assertEqual(e["endTime"],"2026-10-03T18:00:00+08:00")
        self.assertEqual(status(e,instant(CHECKED)),"ended")
        _, (unknown,) = parse("测试招募","测试结束时间另行通知。")
        self.assertEqual(unknown["endEvidenceState"],"not_announced")
        _, (unverified,) = parse("测试招募","开放安排请查看公告图片。")
        self.assertEqual(unverified["endEvidenceState"],"unverified")

    def test_authoritative_version_window_requires_explicit_coverage(self):
        _, (bounded,) = parse("7.2版本挑战活动","〓活动时间〓\n7.2版本期间持续开放")
        self.assertEqual(bounded["limitedToVersion"],"7.2")
        _, (cross,) = parse("挑战活动","活动时间：7.2版本更新后至7.x版本结束前")
        self.assertEqual(cross["endCondition"],"7.x版本结束前");self.assertNotIn("limitedToVersion",cross)
        _, (indefinite,) = parse("7.2版本挑战活动","活动时间：7.2版本更新后永久开放")
        self.assertEqual(indefinite["availabilityScope"],"permanent");self.assertNotIn("limitedToVersion",indefinite)
        self.assertIsNone(indefinite["endTime"])

    def test_recap_is_a_source_not_an_upcoming_or_open_stream(self):
        notice, events = parse("4.7版本前瞻特别节目回顾长图","本次特别节目现已结束。")
        self.assertIsNotNone(notice);self.assertFalse(events)
        _, (e,) = parse("前瞻特别节目预告","前瞻特别节目将于10月23日（本周五）20:00正式开启。",published="2026-10-22T09:00:00+08:00")
        self.assertEqual(e["startTime"],"2026-10-23T20:00:00+08:00");self.assertIsNone(e["endTime"])

    def test_character_and_light_cone_share_one_official_warp_entry(self):
        heading = "「角色甲」「光锥乙」活动跃迁"
        table = "活动时间：2026/12/02 12:00 - 2026/12/22 15:00"
        body = ("「角色甲」角色活动跃迁期间，限定5星角色「甲」跃迁成功概率限时提升。\n" + table +
                "\n「光锥乙」光锥活动跃迁期间，限定5星光锥「乙」跃迁成功概率限时提升。\n" + table)
        for prefix in ("▌" + heading + "\n", ""):
            _, (joint,) = parse("4.7版本活动跃迁（其二）", prefix + body)
            self.assertEqual((joint["title"], joint["upCharacters"], joint["upEquipment"]), (heading, ["甲"], ["乙"]))
            self.assertEqual(joint["endTime"], "2026-12-22T15:00:00+08:00")
        _, separate = parse("4.7版本活动跃迁（其二）", heading + "\n" + body.replace("12/22", "12/20", 1))
        self.assertEqual(len(separate), 2)

    def test_multiple_named_warps_do_not_share_the_later_cutoff(self):
        _, children = parse("4.6版本活动跃迁（其一）",
             "限定5星角色「甲」跃迁概率提升，跃迁时间为 2026/09/28 4.6版本更新后 - 2026/11/10 15:00。\n"
             "限定5星角色「乙」将会返场，跃迁时间为 2026/09/28 4.6版本更新后 - 2026/10/21 11:59。\n"
             "● 「星一」角色活动跃迁期间，限定5星角色「甲」，4星角色「丙」概率提升。\n"
             "● 「星二」角色活动跃迁期间，限定5星角色「乙」，4星角色「丙」概率提升。")
        self.assertEqual([e["endTime"] for e in children],["2026-11-10T15:00:00+08:00","2026-10-21T11:59:00+08:00"])
        self.assertTrue(all(e["startTime"] is None and e["startDate"]=="2026-09-28" for e in children))

    def test_code_release_is_not_code_expiry(self):
        _, events = parse("限时活动", "活动时间：2026/10/1 12:00 至 2026/10/3 09:00\n本次兑换码将于2026/10/5 12:00发放。")
        self.assertEqual([e["eventType"] for e in events],["activity"])

    def test_mobile_rerun_roundup_has_distinct_banners_shop_and_recovery(self):
        _, events = parse("往期复刻丨生日系列限时复刻",
            "一、「甲」生日系列限时复刻\n▶活动时间：2026年11月24日11:00-11月27日04:00\n本次女神之影开放。\n"
            "二、「乙」生日系列限时复刻\n▶活动时间：2026年11月27日11:00-12月2日04:00\n本次女神之影开放。\n"
            "三、「物品兑换所」限时兑换\n-2026年11月24日11:00-11月27日04:00，使用兑换券换取物品甲。\n"
            "※12月7日04:00，未使用的【兑换券】将统一回收。",game="tears",published="2026-11-22T12:00:00+08:00")
        self.assertEqual([e["eventType"] for e in events],["banner","banner","shop","activity"])
        self.assertEqual(events[0]["endTime"],"2026-11-27T04:00:00+08:00")
        self.assertEqual(events[1]["endTime"],"2026-12-02T04:00:00+08:00")
        self.assertEqual(events[3]["startTime"],"2026-12-07T04:00:00+08:00")

    def test_qualification_dispatch_is_not_test_server_start(self):
        _, (e,) = parse("「连接测试」测试资格发放完成！","全部测试资格已于 2026 年 9 月 24 日 19:00（UTC+8）发放完毕！")
        self.assertEqual(e["milestoneKind"],"qualification_issue")
        self.assertEqual(e["endTime"],"2026-09-24T19:00:00+08:00")
        self.assertIsNone(e["startTime"])

    def test_long_running_banner_family_is_not_an_individual_end_or_trial_date(self):
        _, (e,) = parse("Fate[UBW] 联动跃迁说明",
             "「试例」角色联动跃迁期间，限定5星角色「甲」概率提升。\n"
             "※「Fate[UBW]联动跃迁」为长期开放，无关闭时间。\n"
             "角色试用活动\n活动时间：2026/07/24 12:00:00 后更新")
        self.assertEqual(e["bannerFamilyScope"],"open_ended")
        self.assertIsNone(e["endTime"]);self.assertIsNone(e["startTime"])
        self.assertNotEqual(e.get("availabilityScope"),"permanent")
