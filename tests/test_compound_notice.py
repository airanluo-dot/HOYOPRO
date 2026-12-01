import unittest

from collector.compound_notice import same_preload_confirmation
from collector.parser import parse_document


NOW = "2026-12-02T00:27:49+08:00"


def parse(title, body, **fields):
    raw = dict(id="article-a", sourceId="miyoushe", sourceTier="P1", gameId="game",
               publishedAt="2026-12-01T09:00:00+08:00", url="https://www.miyoushe.com/article/1",
               title=title, text=body)
    raw.update(fields)
    return parse_document(raw, NOW)


class CompoundNoticeTests(unittest.TestCase):
    def test_recruitment_dates_are_separate_from_the_test_and_lottery(self):
        title = "【已开奖】《游戏》「幸福测试」招募开启！"
        body = ("「幸福测试」及云游戏技术测试将于11月25日正式开始！\n"
                "▌测试招募时间\n2026年11月5日12:00 - 2026年11月22日09:59\n"
                "【活动时间】\n活动时间：11月5日-11月12日 23:59")
        notice, (event,) = parse(title, body)
        self.assertEqual(notice["title"], title)
        self.assertEqual(event["title"], "「幸福测试」招募")
        self.assertEqual(event["endTime"], "2026-11-22T09:59:00+08:00")
        self.assertNotIn("11月12日", event["sourceText"])
        other = parse(title, body.replace("▌测试招募时间", "▌周边活动时间"))[1]
        self.assertFalse(any(e.get("milestoneKind") == "test_recruitment" for e in other))

    def test_embedded_code_only_inherits_expiry_for_the_same_code(self):
        title = "《游戏》公测定档：启程礼遇"
        body = ("《游戏》公测定档12月4日！\n✨公测前瞻特别兑换码：XBGD1204，兑换可得「奇物海哨」*10\n"
                "活动时间：2026年12月1日 - 2026年12月25日")
        _, (launch, code) = parse(title, body)
        self.assertEqual((launch["startDate"], code["code"], code["reward"]), ("2026-12-04", "XBGD1204", "「奇物海哨」*10"))
        self.assertIsNone(code["startDate"])
        self.assertIsNone(code["endDate"])
        _, (expired,) = parse("【已开奖】生日讨论", "兑换码：SEELE261018（体力药水×1）\n*兑换码有效期至2026年11月18日12:00")
        self.assertEqual(expired["endTime"], "2026-11-18T12:00:00+08:00")
        self.assertFalse(parse("社区活动", "兑换码示例：EXAMPLE123，兑换可得测试道具")[1])
        self.assertFalse(parse("【已开奖】生日讨论", "兑换码：SEELE261018（体力药水×1）", url="https://example.org/bad")[1])

    def test_preload_confirmation_and_real_world_giveaway_have_separate_bounds(self):
        statement = "《星布谷地》预下载现已开启"
        body = (statement + "，送10000份真实杏鲍菇！\n✨活动时间：即日起-2026年12月25日上午10:00\n"
                "前往官网活动页参与「杏鲍菇转转乐」活动，有机会获得实物奖品")
        _, (main,) = parse(statement, statement)
        _, (preload, promo) = parse("预下载开启，10000份杏鲍菇大放送！", body)
        self.assertIsNone(preload["endTime"])
        self.assertEqual(preload["sourceText"], statement)
        self.assertEqual(promo["title"], "「杏鲍菇转转乐」网页活动")
        self.assertEqual(promo["endTime"], "2026-12-25T10:00:00+08:00")
        main["sourceId"] = "article-b"
        self.assertTrue(same_preload_confirmation(main, preload))
        for changes in ({"server": "EU"}, {"publishedAt": "2026-12-02T09:00:00+08:00"}, {"preloadConfirmationText": None}):
            self.assertFalse(same_preload_confirmation(dict(main, **changes), preload))
