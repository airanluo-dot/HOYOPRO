import unittest
from unittest.mock import patch

from collector.parser import parse_document
from collector.sources import parse_html
from collector.supply_table import agreed_window, apply_supply_table, supply_table_metadata


TITLE = "度星终端迭代丨神之键「覆羽终端」主题补给限时开启！"
IMAGE = "https://fastcdn.mihoyo.com/content-v2/bh3/sample.png"
READINGS = ["补给时间\n9.2版本更新后\n1月8日(周五)12:00", "补给时间\n9.2版本更新后\n~\n1月8日(周五)12:00"]
TABLE = "<p>=====「度星终端迭代」主题补给=====</p><p>&gt;&gt;补给信息</p><p><img src='"+IMAGE+"'></p><p>&gt;&gt;补给规则</p>"
TRIAL = "<p>=====养成活动：验收测试=====</p><p>【开放时间】9.2版本更新后~2027年1月10日12:00</p>"
PUBLISHED = "2026-11-23T10:00:00+08:00"


def metadata(markup, readings=READINGS):
    body=parse_html(markup)
    with patch("collector.supply_table.table_readings", return_value=readings):
        return supply_table_metadata("honkai3", TITLE, body.parts, body.image_positions)


class SupplyTable(unittest.TestCase):
    def test_verified_cell_survives_raw_replay_separately_from_training_dates(self):
        evidence=metadata(TABLE+TRIAL)
        raw={"gameId":"honkai3","id":"example","sourceId":"website","sourceTier":"P2",
             "title":TITLE,"text":parse_html(TABLE+TRIAL).text,"publishedAt":PUBLISHED,
             "url":"https://bh3.mihoyo.com/news/693/example",
             "metadata":{"eventType":"banner","timeScopeText":parse_html(TABLE).text, **evidence}}
        _, (event,) = parse_document(raw, PUBLISHED, game_name="崩坏3")
        self.assertEqual(event["supplyTableImageUrl"], IMAGE)
        self.assertEqual((event["startTime"],event["startCondition"],event["endTime"]),
                         (None,"9.2版本更新后","2027-01-08T12:00:00+08:00"))
        self.assertEqual(event["endTimeConfidence"],"official_rule")
        self.assertIn("周五",event["windowEvidenceText"])
        raw["metadata"].update(metadata(TABLE, []))
        _, (event,) = parse_document(raw, PUBLISHED, game_name="崩坏3")
        self.assertEqual(event["supplyTableImageUrl"], IMAGE)
        self.assertIsNone(event["endTime"])

    def test_multiple_images_and_unrelated_sections_do_not_bind(self):
        copies=TABLE.replace("<img","<img src='"+IMAGE+"'><img")
        self.assertFalse(metadata(copies))
        self.assertFalse(metadata(TABLE.replace("度星终端迭代","别的补给")))
        self.assertFalse(metadata(TABLE.replace(IMAGE,"https://example.com/test.png")))
        self.assertFalse(metadata(TABLE.replace("&gt;&gt;补给信息","养成活动时间")))
        self.assertFalse(metadata(TABLE.replace("<p>&gt;&gt;补给信息","<p>=====养成活动=====</p><p>&gt;&gt;补给信息")))

    def test_weekday_year_delimiter_and_independent_readings_must_agree(self):
        for readings in ([READINGS[0],READINGS[1].replace("12:00","11:00")],
                         [x.replace("周五","周三") for x in READINGS],
                         [x.replace("补给时间","养成时间") for x in READINGS],
                         [READINGS[0],READINGS[0]], [READINGS[0]], []):
            self.assertIsNone(agreed_window(readings,{"publishedAt":PUBLISHED}))
        self.assertIsNone(agreed_window(READINGS,{"publishedAt":None}))
        e={"title":TITLE,"endTime":"2027-01-10T12:00:00+08:00","publishedAt":PUBLISHED}
        apply_supply_table(e, {"title":TITLE,"metadata":metadata(TABLE)})
        self.assertTrue(e["conflict"])
        self.assertEqual(e["endTime"],"2027-01-10T12:00:00+08:00")
