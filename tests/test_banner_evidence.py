import unittest

from collector.banner_evidence import reconcile_channel_reports


def banner(source, **fields):
    data = dict(eventId=source, eventType="banner", sourceUrl=f"https://example.com/{source}",
                sourceId=source, sourceText=source, additionalSources=[], gameId="example",
                server="CN", version="2.1", endTime="2026-12-20T14:59:00+08:00")
    return dict(data, **fields)


class BannerEvidenceTest(unittest.TestCase):
    def test_summary_accounts_for_every_promoted_subject_once(self):
        first = banner("character", upCharacters=["甲", "乙"])
        weapon = banner("weapon", upEquipment=["甲"])
        other = banner("other", server="other", upCharacters=["甲"])
        summary = banner("overview", bannerSummary=True, upCharacters=["甲"], upEquipment=["甲"],
                         additionalSources=[{"sourceId": "mirror", "sourceUrl": "https://example.com/mirror"}])
        self.assertEqual(reconcile_channel_reports([summary, first, weapon, other]), [first, weapon, other])
        for event in (first, weapon):
            self.assertEqual([s["sourceId"] for s in event["additionalSources"]], ["overview", "mirror"])
        self.assertFalse(other["additionalSources"])

    def test_keep_unmatched_ambiguous_and_different_run_reports(self):
        for changes in [dict(upCharacters=["乙"]), dict(version="2.2"), dict(phase="上期"),
                        dict(endTime="2027-01-02T14:59:00+08:00")]:
            summary = banner("summary", bannerSummary=True, phase="下期", upCharacters=["甲"])
            pool = banner("pool", **dict({"upCharacters": ["甲"]}, **changes))
            self.assertEqual(len(reconcile_channel_reports([summary, pool])), 2)
        twin = banner("twin", upCharacters=["甲"])
        pool = banner("pool", upCharacters=["甲"])
        self.assertEqual(len(reconcile_channel_reports([summary, pool, twin])), 3)
        self.assertEqual(len(reconcile_channel_reports([summary, dict(pool, isStale=True)])), 2)

    def test_preview_needs_a_matching_later_opening(self):
        preview = banner("preview", bannerPreview=True, startAfterDate="2026-12-02", endTime=None,
                         availableCharacters=["甲"])
        pool = banner("named", startTime="2026-12-06T12:00:00+08:00", upCharacters=["甲(属性·职业)"])
        self.assertEqual(reconcile_channel_reports([preview, pool]), [pool])
        for changes in (dict(startTime=None), dict(version="3.0"), dict(startTime="2026-11-02T00:00:00+08:00")):
            self.assertEqual(len(reconcile_channel_reports([preview, dict(pool, **changes)])), 2)
