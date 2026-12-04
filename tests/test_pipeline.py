"""Synthetic fixtures are isolated from published snapshots."""
import copy
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from collector.parser import instant, parse_document, safe_url, status, time_value
from collector.run import ingest, materialize, merge_events, publish, read_state, run, validate

NOW = "2026-11-30T08:00:00+00:00"
GAME = {"id": "fixture", "name": "测试游戏", "lifecycle": "正式运营", "officialUrl": "https://www.mihoyo.com/",
        "sources": [{"id":"feed-a"}]}
REPORT = {"sourceId":"feed-a", "gameId":"fixture", "ok":True}


def raw(title="「星港」活动", body="活动时间：2026年11月29日10:00 至 2026年12月5日17:00", **changes):
    return dict({"id":"one", "gameId":"fixture", "sourceId":"feed-a","sourceTier":"P0","url":"https://www.mihoyo.com/article/",
                 "title":title,"text":body,"publishedAt":"2026-11-28T09:00:00+08:00","images":[]}, **changes)


def parse(doc):
    return parse_document(doc, NOW)[1]


class Dates(unittest.TestCase):
    def test_precision(self):
        self.assertEqual(time_value("2026年12月4日"), ("day","2026-12-04"))
        self.assertEqual(time_value("2026/12/4 10:00")[0], "minute")
        self.assertEqual(time_value("2026/12/4 10:00:08")[0], "second")
        self.assertIsNone(time_value("12月4日"))
        self.assertIsNone(time_value("2025年2月29日"))

    def test_date_only_and_calendar_range(self):
        e, = parse(raw(body="活动时间：2026年11月29日至2026年12月4日"))
        self.assertEqual((e["endTime"],e["endDate"],e["endTimePrecision"]),(None,"2026-12-04","day"))
        self.assertEqual(status(e,instant(NOW)), "active")
        e, = parse(raw(body="开启时间：2027年春季"))
        self.assertIsNone(e["startTime"]); self.assertEqual(e["timeRange"],"2027年春季")

    def test_no_invented_midnight_or_publication_time(self):
        e, = parse(raw(body="公告时间：2026年11月30日12:00。活动安排请留意后续通知。"))
        self.assertIsNone(e["startTime"]); self.assertEqual(status(e,instant(NOW)),"unknown")

    def test_date_today_is_not_second_precision(self):
        e, = parse(raw(body="活动时间：2026年11月29日至2026年11月30日"))
        self.assertEqual(status(e,instant(NOW)),"unknown")
        self.assertEqual(status(e,instant("2026-11-30T16:00:00+00:00")),"ended")

    def test_runtime_transitions(self):
        e, = parse(raw())
        self.assertEqual(status(e,instant("2026-11-29T01:59:59+00:00")), "upcoming")
        self.assertEqual(status(e,instant("2026-11-29T02:00:00+00:00")), "active")
        self.assertEqual(status(e,instant("2026-12-05T09:00:00+00:00")), "ended")

    def test_unknown_start_does_not_mean_active(self):
        e, = parse(raw(body="活动时间：8.1版本更新后 ~ 2026/12/05 17:00"))
        self.assertEqual(e["endTime"], "2026-12-05T17:00:00+08:00")
        self.assertEqual(e["startCondition"],"8.1版本更新后")
        self.assertEqual(status(e,instant(NOW)),"deadline")

    def test_expected_maintenance_is_not_reopening(self):
        d = raw("8.1版本「星」更新公告","【更新开始时间】\n2026/11/29 06:00（UTC+8）\n预计5个小时完成。\n活动时间：2026/12/1 12:00 ~ 2026/12/15 18:00")
        main, child = parse(d)
        self.assertIsNone(main["endTime"])
        self.assertIsNone(main["startTime"])
        self.assertTrue(child["endIsExpected"])
        self.assertEqual(status(child,instant(NOW)),"awaiting_confirmation")

    def test_multiple_windows_must_not_pick_first(self):
        e, = parse(raw(body="活动时间：2026/11/29 10:00 至 2026/12/5 17:00\n活动时间：2026/12/7 10:00 至 2026/12/9 17:00"))
        self.assertTrue(e["reviewRequired"])
        self.assertEqual(status(e,instant(NOW)),"conflict")

    def test_claim_and_shop_have_own_deadlines(self):
        main, claim, shop = parse(raw(body="活动时间：2026/11/29 10:00 ~ 2026/12/5 17:00\n奖励领取截止：2026/12/06 12:00\n活动商店关闭时间：2026/12/08 15:00"))
        self.assertEqual(claim["eventType"],"claim"); self.assertEqual(shop["eventType"],"shop")
        self.assertEqual(main["endTime"], "2026-12-05T17:00:00+08:00")
        self.assertEqual(shop["endTime"], "2026-12-08T15:00:00+08:00")
        self.assertEqual(main["relatedEvents"],[claim["eventId"],shop["eventId"]])

    def test_zh_banner_table_and_subunits(self):
        sample = raw("「星河」祈愿：角色概率UP！","祈愿时间\n概率提升角色（5星）\n2026/11/24 18:00\n~\n2026/12/15 14:59\n活动期间，限定5星角色「甲」的祈愿获取概率将大幅提升！")
        e, = parse(sample)
        self.assertEqual(e["upCharacters"], ["甲"]); self.assertEqual(e["endTimePrecision"], "minute")
        zzz = raw("8.1版本限时频段","本期调频活动时间为：2026/11/24 18:00（服务器时间） ~ 2026/12/15 14:59（服务器时间）\n「灯」调频活动\n限定S级代理人[甲]的调频获取概率将大幅提升！\n「声」调频活动\n限定S级音擎[乙]的调频获取概率将大幅提升！")
        first, second = parse(zzz)
        self.assertNotEqual(first["eventId"],second["eventId"])
        self.assertEqual(first["upCharacters"],["甲"]); self.assertEqual(second["upEquipment"],["乙"])
        self.assertEqual(first["endTime"],"2026-12-15T14:59:00+08:00")

    def test_non_progress_and_external_links(self):
        self.assertEqual(parse(raw("年度财报：全年活动回顾")),[])
        self.assertEqual(parse(raw("超话版本签到活动")),[])
        self.assertFalse(safe_url("https://mihoyo.com.example.org/"))
        self.assertFalse(safe_url("javascript:alert(1)"))
        self.assertFalse(safe_url("https://www.mihoyo.com@evil.invalid/"))
        e, = parse(raw(images=["https://evil.invalid/art.jpg","https://act-webstatic.mihoyo.com/art.jpg"]))
        self.assertEqual(len(e["assets"]),1)

    def test_date_only_launch_and_english_reveal(self):
        e, = parse(raw("公测定档PV | 《测试游戏》12月4日全球上线！","公测定档",publishedAt="2026-10-30T10:00:00+08:00"))
        self.assertEqual((e["startTime"],e["startDate"]),(None,"2026-12-04"))
        e, = parse(raw("Game - Gameplay Demo","A public demo",metadata={"kind":"video"}))
        self.assertEqual(e["eventType"],"development")


class VersionLaunchMerge(unittest.TestCase):
    def claim(self, source_id, day=None, **fields):
        event, = parse(raw(id=source_id, url="https://www.mihoyo.com/" + source_id))
        event.update(eventType="version", milestoneKind="version_launch", version="8.1",
                     startDate=day, startTime=None, endDate=None, endTime=None,
                     startTimePrecision="day" if day else "unknown",
                     startTimeConfidence="official" if day else "unknown", **fields)
        return event

    def test_identity_evidence_and_actual_opening(self):
        first = self.claim("one", "2026-12-02")
        extra = self.claim("two", "2026-12-02", title="不同标题")
        primary, = merge_events([first, extra])
        self.assertEqual(len(primary["additionalSources"]), 1)
        self.assertEqual(status(primary, instant("2026-12-01T15:59:59Z")), "upcoming")
        self.assertEqual(status(primary, instant("2026-12-01T16:00:00Z")), "scheduled_today")
        self.assertEqual(status(primary, instant("2026-12-02T16:00:00Z")), "awaiting_confirmation")
        proof = self.claim("open", actualOpenConfirmed=True, publishedAt="2026-12-02T09:00:00+08:00")
        opened, = merge_events([extra, proof])
        self.assertEqual((opened["eventId"], opened["startTime"], opened["actualOpenSourceUrl"]),
                         (primary["eventId"], None, proof["sourceUrl"]))
        self.assertEqual(status(opened, instant(proof["publishedAt"])), "ended")
        early, = merge_events([extra, dict(proof, publishedAt=NOW)])
        self.assertEqual(status(early, instant(NOW)), "conflict")
        other_server = dict(extra, server="global")
        other_version = dict(extra, version="8.10")
        self.assertEqual(len(merge_events([first, extra, other_server, other_version])), 3)

    def test_conflicts_and_explicit_rescheduling(self):
        first = self.claim("one", "2026-12-02")
        later = self.claim("two", "2026-12-03", publishedAt="2026-11-29T12:00:00+08:00")
        disputed, = merge_events([first, later])
        self.assertEqual(status(disputed, instant(NOW)), "conflict")
        revised, = merge_events([first, dict(later, launchRescheduled=True)])
        self.assertEqual(revised["startDate"], "2026-12-03")
        self.assertEqual(revised["revisionHistory"][0]["previousStartDate"], "2026-12-02")
        delayed = self.claim("delay", publishedAt=later["publishedAt"], launchRescheduled=True)
        pending, = merge_events([delayed, first])
        self.assertIsNone(pending["startDate"])
        self.assertEqual(status(pending, instant(NOW)), "postponed")
        ambiguous, = merge_events([first, delayed, later])
        self.assertEqual(status(ambiguous, instant(NOW)), "conflict")


class Storage(unittest.TestCase):
    def setUp(self):
        self.state = {"format":1,"records":{},"sources":{}}

    def test_news_expires_after_nine_weeks_even_when_reverified_and_still_active(self):
        first = "2026-09-28T08:00:00Z"
        after = "2026-11-30T08:00:00.001Z"
        for published in (first, None):
            with self.subTest(published=published):
                state = {"format":1, "records":{}, "sources":{}}
                doc = raw(publishedAt=published)
                ingest(state, GAME, [doc], [REPORT], first)
                ingest(state, GAME, [doc], [REPORT], NOW)
                current = materialize([GAME], state, NOW)["games/fixture/index.json"]
                for key in ("announcements", "events"):
                    item, = current[key]
                    self.assertEqual(item["displayUntil"], int(instant(NOW).timestamp() * 1000))
                expired = materialize([GAME], state, after)
                self.assertEqual(expired["events.json"]["events"], [])
                self.assertEqual(expired["games/fixture/announcements.json"]["announcements"], [])
                self.assertIsNone(expired["overview.json"]["games"][0]["latestAnnouncement"])

    def test_conditional_banner_requires_current_version_evidence_from_its_server(self):
        game = dict(GAME, id="zzz", name="绝区零", sources=GAME["sources"] + [{"id": "version"}])
        report = dict(REPORT, gameId="zzz")
        pool = raw("8.1版本限时频段", "本期代理人与音擎调频活动时间为：8.1版本更新后 ~ 2026/12/5 17:00\n"
                   "「星灯」调频活动\n活动期间，限定S级代理人[甲]的调频获取概率将大幅提升！", gameId="zzz")
        for version, server, ok, opened in [(None, "CN", True, False), ("8.0", "CN", True, False),
                                            ("8.1", "global", True, False), ("8.1", "CN", False, False),
                                            ("8.1", "CN", True, True)]:
            with self.subTest(version=version, server=server, ok=ok):
                state = {"format": 1, "records": {}, "sources": {}}
                documents = [pool]
                if version:
                    documents.append(raw("版本状态", "目前已正式开放。", id="version", gameId="zzz", sourceId="version",
                                         url="https://www.mihoyo.com/version", metadata={"currentVersion": version, "server": server}))
                ingest(state, game, documents, [report, dict(report, sourceId="version", ok=True)], NOW)
                if not ok:
                    ingest(state, game, [pool], [report, dict(report, sourceId="version", ok=False)], NOW)
                files = materialize([game], state, NOW)
                event, = files["games/zzz/banners.json"]["events"]
                self.assertEqual(event["startConditionMet"], opened)
                self.assertEqual(event["status"], "active" if opened else "deadline")
                self.assertIsNone(event["startTime"])
                self.assertEqual(event["endTime"], "2026-12-05T17:00:00+08:00")
                self.assertIn(event["eventId"], [e["eventId"] for e in files["overview.json"]["games"][0]["events"]])

        announcement = raw("游戏公告", "《绝区零》8.1版本「星灯」现已上线！", id="actual-release",
                           gameId="zzz", url="https://www.mihoyo.com/live", metadata={"server": "CN"})
        ingest(self.state, game, [pool, announcement], [report], NOW)
        event, = materialize([game], self.state, NOW)["games/zzz/banners.json"]["events"]
        self.assertEqual((event["status"], event["startConditionServer"], event["startConditionSourceUrl"]),
                         ("active", "CN", announcement["url"]))

    def test_verified_launch_still_opens_current_banners_after_source_timeout(self):
        game = dict(GAME, sources=GAME["sources"] + [{"id": "release"}])
        pool = raw("8.1版本限时频段", "本期代理人与音擎调频活动时间为：8.1版本更新后 ~ 2026/12/5 17:00\n"
                   "「星灯」调频活动\n活动期间，限定S级代理人[甲]的调频获取概率将大幅提升！")
        released = raw("游戏公告", "《测试游戏》8.1版本「星灯」现已上线！", sourceId="release",
                       url="https://www.mihoyo.com/live", metadata={"server":"CN"})
        report = dict(REPORT, sourceId="release")
        ingest(self.state, game, [pool, released], [REPORT, report], NOW)
        later = "2026-12-01T08:00:00Z"
        ingest(self.state, game, [pool], [REPORT, dict(report, ok=False)], later)
        event, = materialize([game], self.state, later)["games/fixture/banners.json"]["events"]
        self.assertEqual((event["status"], event["startConditionServer"], event["startConditionSourceUrl"]),
                         ("active", "CN", released["url"]))
        self.assertIsNone(event["startTime"])

    def test_unchanged_notice_keeps_modification_time(self):
        ingest(self.state,GAME,[raw()],[REPORT],NOW)
        later = "2026-11-30T10:00:00+00:00"
        ingest(self.state,GAME,[raw()],[REPORT],later)
        row, = self.state["records"].values()
        self.assertEqual(row["updatedAt"],NOW); self.assertEqual(row["lastVerifiedAt"],later)
        self.assertEqual(len(row["archive"]),0)

    def test_changed_notice_and_cancellation_history(self):
        ingest(self.state,GAME,[raw()],[REPORT],NOW)
        later = "2026-11-30T10:00:00+00:00"
        ingest(self.state,GAME,[raw("「星港」活动取消公告")],[REPORT],later)
        files = materialize([GAME],self.state,later)
        e, = files["events.json"]["events"]
        self.assertEqual(e["status"],"cancelled")
        self.assertEqual(len(e["revisionHistory"]),1)
        self.assertEqual(files["overview.json"]["ending"],[])
        self.assertEqual(next(iter(self.state["records"].values()))["archive"][0]["raw"]["title"],"「星港」活动")

    def test_error_empty_and_deletion_do_not_erase_last_good(self):
        ingest(self.state,GAME,[raw()],[REPORT],NOW)
        later = "2026-11-30T10:00:00+00:00"
        ingest(self.state,GAME,[],[REPORT],later)
        files = materialize([GAME],self.state,later)
        self.assertEqual(files["status.json"]["overall"],"error")
        self.assertEqual(files["overview.json"]["lastVerifiedAt"],NOW)
        e, = files["events.json"]["events"]; self.assertTrue(e["isStale"])
        ingest(self.state,GAME,[raw(id="two",title="「星港2」活动")],[REPORT],"2026-12-01T12:00:00+00:00")
        self.assertEqual(len(self.state["records"]),2)

    def test_cross_source_conflicts_and_reruns(self):
        a, = parse(raw("8.0版本「星港」活动",sourceId="A"))
        b, = parse(raw("8.0版本「星港」活动",sourceId="B"))
        duplicate, = merge_events([a,b])
        self.assertEqual(len(duplicate["additionalSources"]),1)
        c, = parse(raw("8.0版本「星港」活动","活动时间：2026年11月29日10:00 至 2026年12月6日17:00",sourceId="C"))
        conflict, = merge_events([copy.deepcopy(a), c])
        self.assertEqual(status(conflict,instant(NOW)),"conflict")
        other, = parse(raw("8.1版本「星港」活动",sourceId="D"))
        self.assertEqual(len(merge_events([a,other])),2)

    def test_snapshot_validation_rejects_partial_and_mixed_epochs(self):
        ingest(self.state,GAME,[raw()],[REPORT],NOW)
        files = materialize([GAME],self.state,NOW)
        validate(files,[GAME])
        damaged = copy.deepcopy(files); del damaged["games/fixture/index.json"]
        with self.assertRaises(ValueError): validate(damaged,[GAME])
        files["events.json"]["snapshotId"] = "wrong"
        with self.assertRaises(ValueError): validate(files,[GAME])

    def test_corrupt_state_never_overwrites_previous(self):
        with tempfile.TemporaryDirectory() as tmp:
            state, output = Path(tmp)/"state", Path(tmp)/"public/data/v1"
            run([GAME],state,output,lambda g: ([raw()],[REPORT]))
            last = (output/"overview.json").read_bytes()
            (state/"records.json.gz").write_bytes(b"broken")
            with self.assertRaises(OSError):
                run([GAME],state,output,lambda g:([],[]))
            self.assertEqual((output/"overview.json").read_bytes(),last)

    def test_launch_day_rewards_and_retained_prerelease_evidence(self):
        game = dict(GAME, lifecycle="已公开", bannerName="星愿")
        launch = raw("《测试游戏》全平台公测正式开启！", "欢迎", id="live", metadata={})
        beta = raw("「冬季测试」现已开启！", "", id="test", metadata={},
                   publishedAt="2026-11-29T10:00:00+08:00")
        pool = raw("「夜空」服饰限时上新！",
                   "「星愿」活动，每进行最多10次必有保底。\n⭐活动时间⭐\n"
                   "2026年11月30日公测开服后 - 2027年1月3日 05:59:59\n⭐参与条件⭐\n完成新手任务。",
                   id="pool", metadata={})
        from collector.sources import annotate
        annotate(game, [launch, beta, pool])
        ingest(self.state, game, [beta, pool], [REPORT], NOW)
        before = materialize([game], self.state, NOW)["games/fixture/index.json"]
        self.assertEqual(before["game"]["lifecycle"], "测试中")
        self.assertFalse(any(e.get("startConditionMet") for e in before["events"]))
        ingest(self.state, game, [launch], [REPORT], NOW)
        for registered in (game, dict(game, lifecycle="正式运营", lifecycleSourceUrl=launch["url"])):
            files = materialize([registered], self.state, NOW)
            self.assertEqual(files["games.json"]["games"][0]["lifecycle"], "正式运营")
            event, = files["games/fixture/banners.json"]["events"]
            self.assertEqual((event["startDate"], event["startTime"], event["status"]), ("2026-11-30", None, "active"))
            self.assertEqual(event["startConditionSourceUrl"], launch["url"])
            self.assertEqual(event["endTime"], "2027-01-03T05:59:59+08:00")
            self.assertEqual(event["conditions"], "完成新手任务。")

    def test_lifecycle_uses_confirmation(self):
        registered = dict(GAME,lifecycle="已公开")
        launch = raw("《测试游戏》全平台公测正式开启！","现已开启",metadata={"eventType":"launch","lifecycle":"正式运营",
                     "lifecycleEvidence":"全平台公测正式开启", "lifecycleEffectiveAt":"2026-11-29T10:00:00+08:00"})
        ingest(self.state,registered,[launch],[REPORT],NOW)
        game = materialize([registered],self.state,NOW)["games.json"]["games"][0]
        self.assertEqual(game["lifecycle"],"正式运营")


class OfficialSamples(unittest.TestCase):
    def test_preserved_official_templates(self):
        examples = json.loads((Path(__file__).parent/"fixtures/official-excerpts.json").read_text(encoding="utf-8"))
        genshin, starrail, zzz = examples
        banner, = parse(genshin)
        self.assertIn("驹隙隐泉·兹白(岩)",banner["upCharacters"])
        self.assertEqual((banner["startTime"], banner["endTime"]),("2026-11-24T18:00:00+08:00","2026-12-15T14:59:00+08:00"))
        rotation, = [e for e in parse(starrail) if e["eventType"] == "cycle"]
        self.assertEqual(rotation["title"],"混沌回忆•物竞天择")
        self.assertEqual(rotation["endTime"],"2026-12-14T03:59:00+08:00")
        preload, = parse(zzz)
        self.assertEqual(preload["eventType"],"preload")
        self.assertEqual(preload["startTime"],"2026-11-30T12:00:00+08:00")

    def test_verified_non_ascii_code(self):
        e, = parse(raw("前瞻兑换码", "兑换码：示例码\n奖励：测试用",
                      metadata={"eventType":"code","code":"示例码","reward":"测试用"}))
        self.assertEqual((e["code"], e["reward"]),("示例码","测试用"))
        self.assertIsNone(e["endTime"])

    def test_banner_ignores_secondary_perk_dates(self):
        article = raw("【补给】主题补给限时开启", "补给信息见图。\n养成活动\n活动时间：2026年12月1日10:00至2026年12月10日18:00",
                      metadata={"eventType":"banner","timeScopeText":"补给信息见图。"})
        e, = parse(article)
        self.assertIsNone(e["startTime"]); self.assertIsNone(e["endTime"])

    def test_correction_in_separate_official_notice(self):
        state = {"format":1,"records":{},"sources":{}}
        docs = [raw("8.1版本「星港」活动"),raw("8.1版本「星港」活动延期公告",
            "活动结束时间调整为2026年12月6日18:00",id="revision",publishedAt="2026-11-29T11:00:00+08:00")]
        ingest(state,GAME,docs,[REPORT],NOW)
        files=materialize([GAME],state,NOW)
        e,=files["events.json"]["events"]
        self.assertEqual(e["endTime"],"2026-12-06T18:00:00+08:00")
        self.assertEqual(e["revisionHistory"][0]["previousEndTime"],"2026-12-05T17:00:00+08:00")

    def test_verified_empty_channel_is_distinct_from_failed_discovery(self):
        state = {"format":1,"records":{},"sources":{}}
        ingest(state,GAME,[],[dict(REPORT,allowEmpty=True, emptyReason="同一已核实频道的已公布清单为空")],NOW)
        self.assertTrue(state["sources"]["fixture/feed-a"]["ok"])
        ingest(state,GAME,[],[dict(REPORT,ok=False,error="未发现可核实入口")],NOW)
        self.assertFalse(state["sources"]["fixture/feed-a"]["ok"])
        self.assertEqual(state["sources"]["fixture/feed-a"]["lastSuccessAt"],NOW)
