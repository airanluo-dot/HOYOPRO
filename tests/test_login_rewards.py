"""Official login gifts have their own evidence, independent of warp schedules."""
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch

from collector import sources
from collector.parser import instant, parse_document, status
from collector.run import ingest, materialize, migrate_records, validate


NOW = "2026-12-13T12:00:00+08:00"
GAME = dict(id="starrail", name="崩坏：星穹铁道", lifecycle="正式运营", officialUrl="https://sr.mihoyo.com/")
UID = "288909600"
FEED = dict(id="miyoushe", tier="P1", gid=6, slug="sr", authors={UID: "崩坏：星穹铁道官方账号"},
            url="https://bbs-api.miyoushe.com/post/api/getNewsList")
# Plain text inserts from the verified author's userPost response.
SPAN = "4.8版本更新后到5.0版本结束前"
GIFT = "限定5星角色「耀嘉音（同谐•量子）」*1及其直升60级养成材料补给"
ARTICLE = dict(gameId="starrail", sourceId="miyoushe", sourceTier="P1", id="miyoushe:79679146",
               title="限定5星角色登录即领", text="开拓者好呀~" + SPAN + "，登录游戏即可领取" + GIFT + "！",
               publishedAt="2026-11-20T19:15:09+08:00", url="https://www.miyoushe.com/sr/article/79679146")


def version_doc(version, **metadata):
    return dict(gameId=GAME["id"], sourceId="website", sourceTier="P2", id="version",
                url="https://sr.mihoyo.com/news/1", title="版本状态", text="当前版本已开放。",
                metadata=dict(currentVersion=version, **metadata))


def snapshot(*docs, at=NOW, state=None):
    if state is None:
        state = {"format": 1, "records": {}, "sources": {}}
    reports = [dict(gameId=GAME["id"], sourceId=key, ok=True) for key in sorted({d["sourceId"] for d in docs})]
    ingest(state, GAME, docs, reports, at)
    files = materialize([GAME], state, at)
    validate(files, [GAME])
    return files


class OfficialLoginRewards(unittest.TestCase):
    def test_variants_use_their_own_gift_and_numeric_versions(self):
        other = dict(ARTICLE, gameId="genshin", id="a-different-offer", title="新春赠礼",
                     url="https://ys.mihoyo.com/main/news/detail/1", sourceId="website", sourceTier="P2",
                     text="８．９ 版本更新完成后 至 ８．１０ 版本结束前，登录游戏，即可免费获得道具「春枝」×10！")
        self.assertTrue(sources.relevant(other["title"], other["text"]))
        _, (event,) = parse_document(other, NOW)
        self.assertEqual((event["eventType"], event["reward"]), ("reward", "道具「春枝」×10"))
        self.assertEqual((event["startVersion"], event["endVersion"]), ("8.9", "8.10"))
        self.assertIn(event["originalTimeText"], other["text"])
        _, (activity,) = parse_document(dict(other, title="「春枝」登录活动说明"), NOW)
        self.assertEqual((activity["eventType"], activity["reward"]), ("reward", event["reward"]))
        for label in ("活动时间", "领取时间", "奖励领取时间"):
            with self.subTest(label=label):
                doc = dict(ARTICLE, title="限定五星登录即领", publishedAt="2026-04-07T08:00:00+08:00",
                           text=f"【{label}】\n4.8版本更新后 ～ 4.9版本结束前\n登录即可获得角色「甲」。")
                _, (event,) = parse_document(doc, NOW)
                self.assertEqual((event["startVersion"], event["endVersion"]), ("4.8", "4.9"))
                self.assertFalse(event["startDate"] or event["endDate"] or event["startTime"] or event["endTime"])

    def test_adjacent_draw_or_shop_dates_cannot_supply_the_gift_deadline(self):
        doc = dict(ARTICLE, text=SPAN + "，登录即领角色「甲」，角色「乙」跃迁概率提升。\n"
                   "跃迁时间：2026/12/20 06:00 ~ 2027/01/02 12:00\n活动商店关闭时间：2027/01/10 12:00")
        _, (gift, shop) = parse_document(doc, NOW)
        self.assertEqual((gift["reward"], gift["originalTimeText"]), ("角色「甲」", SPAN))
        self.assertFalse(gift["endTime"])
        self.assertEqual((shop["eventType"], shop["endTime"]), ("shop", "2027-01-10T12:00:00+08:00"))
        self.assertFalse({"reward", "startVersion", "endVersion", "endCondition"}.intersection(shop))
        attached = dict(ARTICLE, text=ARTICLE["text"] + "\n【角色活动跃迁】\n活动时间：2026/12/20 06:00 ~ 2027/01/02 12:00")
        _, (gift,) = parse_document(attached, NOW)
        self.assertEqual((gift["endVersion"], gift["endTime"]), ("5.0", None))

    def test_a_precise_claim_deadline_wins_over_a_broader_version_promise(self):
        explicit = dict(ARTICLE, text=ARTICLE["text"] + "\n领取时间：4.8版本更新后 ~ 2027/01/03 04:00")
        deadline = dict(ARTICLE, text=ARTICLE["text"] + "\n奖励领取截止时间：2027/01/03 04:00")
        structured = dict(ARTICLE, metadata={"evidenceTimeText":"领取截至2027年1月3日04:00",
                                             "endTime":"2027-01-03T04:00:00+08:00"})
        for doc in (explicit, deadline, structured):
            with self.subTest(doc=doc):
                _, (event,) = parse_document(doc, NOW)
                self.assertEqual((event["endTime"], event["endTimePrecision"]), ("2027-01-03T04:00:00+08:00", "minute"))
                self.assertNotIn("endVersion", event)
                self.assertNotIn("endCondition", event)
                self.assertEqual(event["startCondition"], "4.8版本更新后")

    def test_uncertain_or_unrelated_copy_is_never_an_official_version_window(self):
        for changes in (dict(sourceTier="P3"), dict(metadata={"kind":"homepage"}), dict(metadata={"derivedSection":True}),
                        dict(metadata={"timezone":"UTC"}), dict(title="体验服登录即领"),
                        dict(title="【转发抽奖】登录即领"), dict(title="4.8版本活动跃迁"),
                        dict(text="预计" + SPAN + "，登录即领角色「甲」。"), dict(text=SPAN + "，登录即可获得抽奖机会。"),
                        dict(text=SPAN + "，角色跃迁获取概率提升。\n登录即领角色「甲」！"),
                        dict(text=SPAN + "\n\n登录即领角色「甲」！"),
                        dict(text="4.8版本更新后至5.x版本结束前，登录即领道具「甲」。")):
            with self.subTest(changes=changes):
                _, events = parse_document(dict(ARTICLE, **changes), NOW)
                self.assertFalse(any(e.get("startVersion") or e.get("endVersion") for e in events))

    def test_reversed_ambiguous_or_mismatched_versions_need_review(self):
        for doc in (dict(ARTICLE, text="4.10版本更新后至4.9版本结束前，登录即领角色「甲」。"),
                    dict(ARTICLE, text=ARTICLE["text"] + "\n4.9版本更新后至5.1版本结束前，登录即领角色「乙」。"),
                    dict(ARTICLE, title="4.6版本登录即领")):
            with self.subTest(doc=doc):
                files = snapshot(doc, version_doc("4.8"))
                event, = files["games/starrail/index.json"]["events"]
                self.assertEqual(event["status"], "conflict")
                self.assertFalse(files["games/starrail/events.json"]["events"])

    def test_verified_miyoushe_article_survives_the_source_gate(self):
        author = dict(uid=UID, certification=dict(type=1, label=FEED["authors"][UID]))
        post = dict(uid=UID, post_id="79679146", game_id=6, subject=ARTICLE["title"], created_at=1795173309,
                    structured_content=json.dumps([{"insert": ARTICLE["text"]}]))
        feed = dict(is_last=True, list=[dict(post=post, user=author),
                                       dict(post=dict(post, post_id="other", uid="123"), user=author)])
        with patch.object(sources, "api", side_effect=[{"list": []}] * 3 + [feed]):
            article, = sources.miyoushe(GAME, FEED)
        self.assertEqual({key: article[key] for key in ARTICLE}, ARTICLE)
        files = snapshot(article, version_doc("4.7"))
        notice, = files["games/starrail/announcements.json"]["announcements"]
        event, = files["games/starrail/events.json"]["events"]
        self.assertEqual((notice["title"], notice["eventType"]), (ARTICLE["title"], "reward"))
        self.assertEqual((event["sourceId"], event["sourceUrl"]), (ARTICLE["id"], ARTICLE["url"]))
        self.assertEqual((event["eventType"], event["version"], event["status"]), ("reward", "4.8", "upcoming"))
        self.assertEqual((event["startCondition"], event["endCondition"]), ("4.8版本更新后", "5.0版本结束前"))
        self.assertEqual(event["originalTimeText"], SPAN)
        self.assertIn(SPAN, event["sourceText"])
        self.assertIn(GIFT, event["sourceText"])
        self.assertEqual(event["reward"], GIFT)
        self.assertNotIn("limitedToVersion", event)
        self.assertFalse(event["isEstimated"])
        self.assertEqual(files["games/starrail/schedule.json"]["events"], [event])
        self.assertEqual(files["overview.json"]["games"][0]["events"], [event])
        self.assertFalse(files["games/starrail/banners.json"]["events"])

    def test_both_versions_are_inclusive_and_only_an_actual_opening_unlocks_the_gift(self):
        for current, expected in [("4.7", "upcoming"), ("4.8.0", "active"), ("4.9", "active"),
                                  ("4.10", "active"), ("5.0", "active"), ("5.0.0", "active"), ("5.1", "ended")]:
            with self.subTest(current=current):
                evidence = version_doc(current)
                files = snapshot(ARTICLE, evidence)
                event, = files["games/starrail/index.json"]["events"]
                self.assertEqual(event["status"], expected)
                self.assertEqual(status(event, instant(NOW)), expected)
                self.assertEqual((event["startVersion"], event["endVersion"]), ("4.8", "5.0"))
                for side in ("start", "end"):
                    self.assertIsNone(event[side + "Time"])
                    self.assertIsNone(event[side + "Date"])
                    self.assertEqual(event[side + "TimePrecision"], "relative")
                    self.assertEqual(event[side + "TimeConfidence"], "official")
                if expected == "active":
                    self.assertTrue(event["startConditionMet"] and event["versionPeriodActive"])
                    self.assertEqual(event["startConditionSourceUrl"], evidence["url"])
                    self.assertEqual(event["startConditionServer"], "CN")
                if expected == "ended":
                    self.assertTrue(event["endedByRule"])
                    self.assertEqual(event["endConditionSourceUrl"], evidence["url"])
                self.assertEqual(files["games/starrail/events.json"]["events"], [] if expected == "ended" else [event])
                self.assertFalse(files["overview.json"]["ending"])

    def test_no_opening_inferred_from_preload_estimates_or_a_different_server(self):
        for doc in (version_doc("4.8", server="global"),
                    dict(version_doc("4.8"), sourceTier="P3"),
                    version_doc("4.8", kind="resource", resourceType="pre_download"),
                    dict(version_doc("4.8"), title="4.8版本预下载开启"),
                    version_doc("4.8", resourceType="pre_download"),
                    version_doc("4.8", versionEffectiveAt="2026-12-14T10:00:00+08:00"),
                    dict(version_doc(None), title="4.8版本预下载开启", metadata={"resourceType": "pre_download", "resourceVersion": "4.8"}),
                    dict(version_doc(None), title="4.8版本更新公告", text="更新开始时间：2026/12/12 06:00，预计5个小时完成。"),
                    dict(version_doc(None), title="4.8版本「新章」将于12月12日上线！", publishedAt=ARTICLE["publishedAt"])):
            with self.subTest(doc=doc):
                self.assertFalse(snapshot(ARTICLE, doc)["games/starrail/events.json"]["events"])
        launch = dict(version_doc(None), title="官方消息", text="4.8版本「新章」现已上线！")
        event, = snapshot(ARTICLE, launch)["games/starrail/events.json"]["events"]
        self.assertEqual((event["status"], event["startConditionSourceUrl"]), ("active", launch["url"]))

    def test_archive_reparse_recovers_the_window_without_claiming_a_new_check(self):
        state = {"format": 1, "records": {}, "sources": {}}
        snapshot(ARTICLE, state=state)
        row, = state["records"].values()
        row.update(parserVersion="legacy", events=[], announcement=None)
        self.assertEqual(migrate_records([GAME], state), 1)
        self.assertEqual(migrate_records([GAME], state), 0)
        self.assertEqual((row["events"][0]["originalTimeText"], row["lastVerifiedAt"]), (SPAN, NOW))
        self.assertFalse(row["revisions"])

    def test_deadline_audit_uses_the_documented_end_version(self):
        checks = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/audit-deadlines.py"))
        state = {"format": 1, "records": {}, "sources": {}}
        files = snapshot(ARTICLE, version_doc("5.0"), state=state)
        for current, expired in (("4.10", False), ("5.0", False), ("5.1", True)):
            # Leave the event marked active to check that the independent audit catches overruns.
            report = checks["audit"](state, files["events.json"], [dict(GAME, currentVersion=current)], instant(NOW), None)
            self.assertEqual(any("older_version_review" in r["flags"] for r in report["findings"]), expired)
        labelled = dict(ARTICLE, text="领取时间：4.8版本更新后至4.9版本结束前", publishedAt="2026-04-01T00:00:00+08:00")
        self.assertFalse(checks["boundaries"](labelled))
        dated = dict(labelled, text="领取时间：4.8版本更新后至2026/04/15 05:59")
        self.assertEqual(checks["boundaries"](dated)[0]["end"]["value"], "2026-04-15T05:59:00+08:00")

    def test_reward_outlives_the_news_feed_without_refreshing_its_publication_or_verification(self):
        state = {"format": 1, "records": {}, "sources": {}}
        old, = snapshot(ARTICLE, version_doc("4.7"), state=state)["games/starrail/events.json"]["events"]
        other = dict(ARTICLE, id="new", title="最新公告", text="其他内容", publishedAt=None)
        later = snapshot(other, version_doc("5.0"), state=state, at="2027-03-15T10:00:00+08:00")
        self.assertFalse(later["games/starrail/announcements.json"]["announcements"])
        event, = later["games/starrail/events.json"]["events"]
        for key in ("eventId", "lastVerifiedAt", "firstDiscoveredAt", "publishedAt"):
            self.assertEqual(event[key], old[key])
        self.assertEqual(event["status"], "active")
        self.assertNotIn("displayUntil", event)
        after = snapshot(other, version_doc("5.1"), state=state, at="2027-03-16T10:00:00+08:00")
        self.assertFalse(after["games/starrail/events.json"]["events"])

    def test_long_window_requires_both_a_healthy_feed_and_current_version_evidence(self):
        state = {"format": 1, "records": {}, "sources": {}}
        snapshot(ARTICLE, version_doc("4.7"), state=state)
        later = "2027-06-20T10:00:00+08:00"  # Beyond both the news and normal state retention limits.
        other = dict(ARTICLE, id="other", title="其它消息", text="没有活动", publishedAt=later)
        self.assertFalse(snapshot(other, state=state, at=later)["games/starrail/events.json"]["events"])
        active = snapshot(version_doc("5.0"), state=state, at=later)
        gift, = active["games/starrail/events.json"]["events"]
        self.assertEqual((gift["status"], gift["lastVerifiedAt"]), ("active", NOW))
        for source in ("miyoushe", "website"):
            with self.subTest(source=source):
                ingest(state, GAME, [], [dict(gameId=GAME["id"], sourceId=source, ok=False)], later)
                self.assertFalse(materialize([GAME], state, later)["games/starrail/events.json"]["events"])
                snapshot(other, version_doc("5.0"), state=state, at=later)
        # A different server or untrusted source cannot cause irreversible cleanup.
        for evidence in (version_doc("5.1", server="global"), dict(version_doc("5.1"), sourceTier="P3")):
            snapshot(other, evidence, state=state, at=later)
            self.assertTrue(any(r["raw"]["id"] == ARTICLE["id"] for r in state["records"].values()))
        snapshot(other, version_doc("5.1"), state=state, at=later)
        self.assertFalse(any(r["raw"]["id"] == ARTICLE["id"] for r in state["records"].values()))

    def test_future_version_must_be_rechecked_after_its_effective_time(self):
        state = {"format": 1, "records": {}, "sources": {}}
        future = version_doc("4.8", versionEffectiveAt="2026-12-13T12:30:00+08:00")
        snapshot(ARTICLE, future, state=state)
        after = "2026-12-13T13:00:00+08:00"
        self.assertFalse(materialize([GAME], state, after)["games/starrail/events.json"]["events"])
        event, = snapshot(future, state=state, at=after)["games/starrail/events.json"]["events"]
        self.assertEqual(event["status"], "active")

    def test_a_new_check_of_an_older_release_cannot_reopen_an_ended_window(self):
        state = {"format": 1, "records": {}, "sources": {}}
        snapshot(ARTICLE, version_doc("5.1"), state=state)
        older = dict(version_doc("5.0"), id="older-release", url="https://sr.mihoyo.com/news/2")
        files = snapshot(ARTICLE, older, at="2026-12-14T00:00:00+08:00", state=state)
        self.assertFalse(files["games/starrail/events.json"]["events"])
        gift, = files["games/starrail/index.json"]["events"]
        self.assertTrue(gift["endedByRule"])
        self.assertEqual(gift["endConditionSourceUrl"], version_doc("5.1")["url"])

    def test_an_announced_release_date_does_not_unlock_the_gift(self):
        scheduled = dict(version_doc(None), id="schedule", title="版本预告", publishedAt=NOW,
                         text="《崩坏：星穹铁道》4.8版本「来自胶卷的旅客」将于2026年12月23日上线。")
        opened = dict(version_doc("4.8"), id="open", title="4.8版本「来自胶卷的旅客」现已开启！")
        later = "2026-12-24T12:00:00+08:00"
        for at, published, expected in ((NOW, NOW, "upcoming"), (later, None, "upcoming"), (later, later, "active")):
            with self.subTest(at=at, published=published):
                docs = [ARTICLE, version_doc("4.7"), scheduled]
                if published:
                    docs.append(dict(opened, publishedAt=published))
                files = snapshot(*docs, at=at)
                gift, = files["games/starrail/events.json"]["events"]
                self.assertEqual(gift["status"], expected)
                self.assertFalse(gift["startDate"] or gift["startTime"])

    def test_same_headline_requires_the_same_gift_and_interval_for_reprints(self):
        copy = dict(ARTICLE, id="another", sourceId="website", sourceTier="P2", url="https://sr.mihoyo.com/news/2")
        for body, count in ((ARTICLE["text"], 1), (ARTICLE["text"].replace("耀嘉音", "乙"), 2),
                            (ARTICLE["text"].replace("5.0版本", "5.1版本"), 2)):
            with self.subTest(body=body):
                files = snapshot(ARTICLE, dict(copy, text=body), version_doc("4.8"))
                events = files["games/starrail/events.json"]["events"]
                self.assertEqual(len(events), count)
                self.assertEqual(len(events[0]["additionalSources"]), 2 - count)

    def test_identical_character_in_a_warp_is_a_different_event(self):
        banner = dict(version_doc(None), title="4.8版本活动跃迁（其一）",
                      text="活动时间：2026/12/23 12:00 ~ 2027/01/12 14:59\n"
                           "限定5星角色「耀嘉音（同谐•量子）」跃迁成功概率限时提升。")
        files = snapshot(ARTICLE, dict(version_doc("4.8"), id="opened"), banner)
        gift, = files["games/starrail/events.json"]["events"]
        warp, = files["games/starrail/banners.json"]["events"]
        self.assertNotEqual(gift["eventId"], warp["eventId"])
        self.assertFalse(gift["upCharacters"] or gift["upEquipment"] or gift["additionalSources"])
        self.assertIsNone(gift["endTime"])
        self.assertEqual(warp["endTime"], "2027-01-12T14:59:00+08:00")

    def test_zzz_special_guest_keeps_its_explicit_deadline(self):
        doc = dict(ARTICLE, id="miyoushe:79886909", gameId="zzz", title="「特别访客」活动说明",
                   url="https://www.miyoushe.com/zzz/article/79886909", publishedAt="2026-12-01T16:00:09+08:00",
                   text="【活动时间】\n3.4版本更新后 ~ 2027/02/24 05:59\n【活动说明】\n"
                        "• 「特别访客」活动期间，登录即可获取限定S级代理人[知更鸟]，并同时获取可提升代理人至40级的养成补给。")
        _, (event,) = parse_document(doc, NOW)
        self.assertEqual(event["eventType"], "activity")
        self.assertEqual(event["startCondition"], "3.4版本更新后")
        self.assertEqual((event["endTime"], event["endTimePrecision"], event["endTimeConfidence"]),
                         ("2027-02-24T05:59:00+08:00", "minute", "official"))
        self.assertNotIn("endVersion", event)
