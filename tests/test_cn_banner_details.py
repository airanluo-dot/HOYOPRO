"""Regression cases for the three CN publisher templates, through normal parser and merge entry points."""
import unittest

from collector.cn_banner_details import reconcile_shadow_banners
from collector.parser import parse_document
from collector.run import merge_events


NOW = "2026-12-01T16:30:00+00:00"


def official(game, title, body, key="source", **metadata):
    return dict(gameId=game, sourceId="website", sourceTier="P2", id=key, title=title, text=body,
                publishedAt="2026-11-23T12:00:00+08:00", url="https://www.miyoushe.com/"+key, metadata=metadata)


def parsed(doc):
    return parse_document(doc, NOW)[1]


class RegionalBannerNotices(unittest.TestCase):
    def test_supply_currency_reward_is_not_a_supply(self):
        events = parsed(official("honkai3", "拾梦之旅丨八日登录领装备补给卡", "活动期间登录即可领取装备补给卡。", eventType="banner"))
        self.assertEqual([e["eventType"] for e in events], ["reward"])

    def test_supply_recommendation_is_scoped_to_the_banner(self):
        body = ("主题补给限时开启，「孑遗千星」的推荐搭配：神之键「覆羽终端」与星空的谱乐师圣痕套装「威廉·赫歇尔」获取概率提升！\n"
                ">>补给信息\n>>补给规则\n=====养成活动：终端验收测试=====\n【开放时间】9.2版本更新后~2027年1月8日12:00")
        event, = parsed(official("honkai3", "【补给】装备主题补给", body, eventType="banner", timeScopeText=body.split("=====养成")[0]))
        self.assertEqual(event["upEquipment"], ["覆羽终端", "威廉·赫歇尔"])
        self.assertIsNone(event["endTime"])

    def test_rotation_repeated_name_has_separate_consistent_windows_across_sources(self):
        body = ("协同者补给轮替时间如下：\n希娜狄雅：9.2版本更新后~11月30日12:00\n晨雪：11月30日12:00~12月5日12:00\n"
                "希娜狄雅：12月5日12:00~12月9日12:00\n>>补给规则")
        a = official("honkai3", "【补给】协同者补给丨周年庆典限时轮替开启", body, eventType="banner")
        b = dict(a, id="corroboration", sourceId="miyoushe")
        items = sorted(merge_events(parsed(a) + parsed(b)), key=lambda e:e["endTime"])
        self.assertEqual(len(items), 3)
        self.assertEqual([item["upCharacters"] for item in items], [["希娜狄雅"], ["晨雪"], ["希娜狄雅"]])
        self.assertEqual([len(e["additionalSources"]) for e in items], [1, 1, 1])
        self.assertEqual(items[0]["startCondition"], "9.2版本更新后")
        self.assertEqual(items[2]["startTime"], "2026-12-05T12:00:00+08:00")
        broken = dict(a, text=body.replace("晨雪：11月30日12:00~12月5日12:00", "晨雪：另行通知"))
        self.assertEqual(len(parsed(broken)), 1)

    def test_prayer_sentence_has_its_own_dates_and_correct_midnight(self):
        body = ("本期魔女特别祈愿\n11月23日 00:00 ~ 11月29日 24:00期间，全新装备雷鸣萨迦加入本期魔女特别祈愿。\n"
                "11月30日 00:00 ~ 12月5日 24:00期间，崩坏屋开放装备兑换。")
        event, = parsed(official("ggz", "魔女特别祈愿丨雷鸣萨迦", body))
        self.assertEqual((event["eventType"], event["startTime"], event["endTime"]),
                         ("banner", "2026-11-23T00:00:00+08:00", "2026-11-30T00:00:00+08:00"))
        correction = official("ggz", "魔女祈愿概率异常的处理", body)
        self.assertFalse(any(e["eventType"] == "banner" for e in parsed(correction)))

    def test_group_choice_preserves_all_options_and_separate_role_up(self):
        body = ("一、本期UP装备:\n自选UP组合装备①\n装备甲\n装备乙\n自选UP组合装备②\n装备丙\n装备丁\n"
                "活动时间：11月23日00:00~11月26日24:00\n二、本期UP角色 希儿&杏\n活动期间，进行公主祈愿时有机会解锁角色。")
        item, = parsed(official("ggz", "少女的心愿", body, eventType="banner", upEquipment=["装备甲","装备乙"]))
        self.assertEqual(item["selectableEquipmentGroups"], [["装备甲", "装备乙"], ["装备丙", "装备丁"]])
        self.assertEqual(item["upCharacters"], ["希儿", "杏"])
        self.assertEqual(item["upEquipment"], [])

    def test_dream_prayer_scope_per_dated_row(self):
        body = ("活动时间：11月23日00:00~11月29日24:00\n可以选择当前主题的任意六个装备来进行祈愿哦！\n开放时间\nUP装备\n"
                "11月23日00:00~11月25日24:00\n甲\n乙\n11月26日00:00~11月29日24:00\n丙\n丁\n进行梦想祈愿，可以获得梦想之辉光！")
        first, second = parsed(official("ggz", "梦想祈愿",body,eventType="banner"))
        self.assertEqual([first["selectableEquipment"], second["selectableEquipment"]], [["甲","乙"],["丙","丁"]])
        self.assertEqual(first["endTime"], second["startTime"])
        self.assertEqual(first["selectableEquipmentCount"], 6)

    def test_shadow_source_with_new_name_and_patch_confirmation(self):
        title = "苦昼长丨活动女神之影开启 新姓名SSR【苦昼长】概率提升"
        body = ("活动时间：11月24日11:00~11月30日04:00\n本次活动女神之影SSR思绪仅包含：新姓名SSR【苦昼长】、新姓名SSR【岂在朝暮】，且概率提升。\n"
                "✨「泪之痕兑换所」限时开放\n可兑换新姓名SR【其他物品】。")
        main = official("tears", title, body)
        report = official("tears", "《未定事件簿》11月24日游戏日常更新公告",
                          "新增了「苦昼长」活动女神之影，将于11月24日11:00开放，律师可前往启示获得新姓名SSR【苦昼长】。\n"
                          "新增了「第二期」生日思绪复刻女神之影，将于11月28日11:00开放，律师可前往启示获得思绪。", key="patch")
        items = reconcile_shadow_banners(parsed(main) + parsed(report))
        self.assertEqual(len([e for e in items if e["eventType"] == "banner"]), 2)
        lead = next(e for e in items if e["title"] == title)
        self.assertEqual(lead["upCharacters"], ["新姓名SSR【苦昼长】", "新姓名SSR【岂在朝暮】"])
        self.assertEqual(lead["additionalSources"][0]["sourceId"], "patch")
        moved = dict(report, text=report["text"].replace("11月24日11:00", "11月26日11:00"))
        self.assertEqual(len([e for e in reconcile_shadow_banners(parsed(main)+parsed(moved)) if e["eventType"]=="banner"]),3)

    def test_combined_shadow_preview_does_not_duplicate_each_card(self):
        heading = "11月24日更新后，海岛主题活动「海岛」即将开启！"
        summary = official("tears", "海岛丨活动预告", heading + "\n二、「海岛」活动女神之影限时开放，活动限定思绪新姓名SSR【甲】、另一位SSR【乙】获得概率提升")
        detail = official("tears", "海岛丨活动限定新姓名SSR思绪【甲】", heading + "\n-「海岛」活动女神之影开启，新姓名SSR【甲】获得概率提升", key="single")
        banners = [e for e in reconcile_shadow_banners(parsed(detail)+parsed(summary)) if e["eventType"]=="banner"]
        self.assertEqual(len(banners), 1)
        self.assertEqual(banners[0]["upCharacters"], ["新姓名SSR【甲】", "另一位SSR【乙】"])
        self.assertEqual(banners[0]["startDate"], "2026-11-24")
        self.assertIsNone(banners[0]["endTime"])
        shop = official("tears", "限时累充丨活动限定新姓名SSR思绪【甲】", "限时累充活动开启，累计充值即可获得活动思绪。")
        self.assertFalse(any(e["eventType"] == "banner" for e in parsed(shop)))
