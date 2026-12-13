"""Independent official-room, parser and persistence regressions using a fictitious registry."""
import io
import json
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch
from urllib.error import HTTPError

from collector import sources
from collector.broadcast import expiry_for, room_id
from collector.calendar_ocr import agreed_code, recover_poster_codes
from collector.parser import code_expiries, instant, parse_document, status
from collector.run import ingest, materialize, migrate_records, validate

AUTHOR = "120"
FEED = dict(id="miyoushe", type="miyoushe", tier="P1", url="https://bbs-api.miyoushe.com/",
            authors={AUTHOR: "云岛认证"}, gid=123, slug="cloud")
LIVE = dict(id="stage", type="livestream", tier="P1", author=AUTHOR,
            url="https://api-takumi.mihoyo.com/event/miyolive/refreshCode")
GAME = dict(id="cloud", name="云岛", lifecycle="正式运营", sources=[FEED, LIVE], _liveBiz="cloud")
NOW = datetime(2034, 12, 31, 22, tzinfo=sources.CN)
TITLE = "12.13版本「风起」前瞻特别节目"
EXPIRY = "本次节目兑换码将于1月1日 23:59:59失效"
END = "2035-01-01T23:59:59+08:00"
ROOM = "https://webstatic.mihoyo.com/bbs/event/live/index.html?act_id="
CLOSED = {"retcode": -500007, "message": "活动已结束", "data": None}


def article(title=TITLE + "回顾长图", body=EXPIRY, key="1", **meta):
    return sources.doc(GAME, FEED, key, title, body, "https://www.miyoushe.com/cloud/article/" + key,
                       (NOW - timedelta(hours=1)).isoformat(), uid=AUTHOR, **meta)


def room(**overrides):
    return dict(dict(game="cloud", live=dict(title="云岛12.13前瞻", start="2034-12-31 19:35:00",
                                            is_end=True, code_ver="abc"), streamer={"aid": AUTHOR}), **overrides)


def entry(code="云岛迎新年"):
    return dict(code=code, title="<p>礼包</p>", to_get_time=int((NOW-timedelta(hours=1, minutes=42)).timestamp()))


def snapshot(docs, reports, state=None, now=NOW):
    if state is None:
        state = dict(format=1, records={}, sources={})
    ingest(state, GAME, docs, reports, now.isoformat())
    files = materialize([GAME], state, now.isoformat())
    validate(files, [GAME])
    return state, files


class Rooms(unittest.TestCase):
    def setUp(self):
        log = patch.object(sources.LOG, "warning")
        log.start()
        self.addCleanup(log.stop)

    def collect(self, acts=(), *, posts=None, home=None, replies=None, codes=None, game=GAME):
        self.calls = []

        def read(url, headers):
            if "home/new" in url:
                value = home if home is not None else {"navigator": [{"app_path": ROOM+a} for a in acts]}
            else:
                act = headers["x-rpc-act_id"]
                self.calls.append((act, url.split("/")[-1]))
                value = (replies or {}).get(act, room()) if url.endswith("/index") else (
                    codes if codes is not None else {"code_list": [entry(), entry("A4B5C6D7")]})
            if isinstance(value, Exception):
                raise value
            return json.dumps(value if "retcode" in value else dict(retcode=0, data=value))

        with patch.dict(sources.ADAPTERS, miyoushe=lambda *_: [article()] if posts is None else posts), \
                patch.object(sources, "read", read), patch.object(sources, "datetime", wraps=datetime) as clock:
            clock.now.return_value = NOW
            return sources.collect_game(game)

    def test_closed_room_never_discards_siblings_or_controls_code_expiry(self):
        for order in (["older", "open"], ["open", "older"]):
            docs, reports = self.collect(order, replies={"older": CLOSED})
            self.assertEqual([r["ok"] for r in reports], [True, True])
            self.assertEqual(len(self.calls), 3)
            _, files = snapshot(docs, reports)
            codes = files["games/cloud/events.json"]["events"]
            self.assertEqual({e["code"] for e in codes}, {"云岛迎新年", "A4B5C6D7"})
            for e in codes:
                self.assertEqual((e["startTime"], e["endTime"]), ("2034-12-31T20:18:00+08:00", END))
                self.assertEqual(e["endTimeConfidence"], "official_rule")
                self.assertEqual(status(e, instant(END)), "ended")
                self.assertEqual(e["status"], "active")

    def test_expired_codes_returned_by_api_are_history_only(self):
        docs, reports = self.collect(["open"], posts=[article(body="兑换码有效至12月31日21:30")])
        _, files = snapshot(docs, reports)
        self.assertFalse(files["games/cloud/events.json"]["events"])
        self.assertEqual([e["status"] for e in files["events.json"]["events"]], ["ended"] * 2)

    def test_release_without_expiry_is_not_evidence_of_current_validity(self):
        docs, reports = self.collect(["open", "other"], posts=[article(body="节目现已结束")])
        _, files = snapshot(docs, reports)
        codes = files["events.json"]["events"]
        self.assertEqual(len(codes), 2)
        for e in codes:
            self.assertEqual(e["startTime"], "2034-12-31T20:18:00+08:00")
            self.assertIsNone(e["endTime"])
            self.assertEqual(e["status"], "unknown")

    def test_idle_announced_not_open_and_closed_are_distinct(self):
        idle = article("版本更新公告", "常规修复")
        future = article(TITLE+"预告", "前瞻特别节目将于1月1日晚八点播出，直播间入口待公布。")
        for acts, posts, reason in [([], [idle], "无直播"), ([], [future], "尚未开放"),
                                    (["old1", "old2"], [idle], "已结束")]:
            _, reports = self.collect(acts, posts=posts, replies=dict.fromkeys(acts, CLOSED))
            live = reports[-1]
            self.assertTrue(live["ok"] and live["allowEmpty"])
            self.assertIn(reason, live["emptyReason"])
        _, reports = self.collect(["open"], codes={"code_list": []})
        self.assertTrue(reports[-1]["allowEmpty"])

    def test_required_room_missing_structure_changes_and_uncertain_errors(self):
        idle = [article("版本新闻", "无直播")]
        for home in ({}, {"navigator": None}, {"navigator": [{}]}, {"navigator": [{"app_path": 12}]},
                     {"retcode": 7}, TimeoutError()):
            _, reports = self.collect(home=home, posts=idle)
            self.assertFalse(reports[-1]["ok"])
            self.assertNotIn("allowEmpty", reports[-1])
        for posts in ([article()], [article(TITLE+"预告", "前瞻节目将于12月31日20:00开播，米游社直播间送兑换码")],
                      [article(TITLE, "特别节目正在直播，快来米游社直播间！")]):
            _, reports = self.collect(posts=posts)
            self.assertIn("未核实", reports[-1]["error"])
        _, reports = self.collect(["open"], codes={})
        self.assertFalse(reports[-1]["ok"])
        _, reports = self.collect(["open"], replies={"open": dict(CLOSED, message="系统异常")})
        self.assertFalse(reports[-1]["ok"])

    def test_partial_results_and_backoff_survive_both_orders(self):
        for bad in [room(streamer={"aid": "999"}), room(game="other"), TimeoutError(), {"retcode": 123},
                    HTTPError(LIVE["url"], 500, "down", {}, io.BytesIO())]:
            for acts in (["open", "wrong"], ["wrong", "open"]):
                docs, reports = self.collect(acts, replies={"wrong": bad})
                state, files = snapshot(docs, reports)
                live = state["sources"]["cloud/stage"]
                self.assertEqual((live["ok"], live["partial"], live["count"], live["consecutiveFailures"]),
                                 (False, True, 2, 1))
                self.assertIsNone(live["lastSuccessAt"])
                self.assertEqual(files["status.json"]["overall"], "partial")
                self.assertEqual(len(files["games/cloud/events.json"]["events"]), 2)
                self.assertFalse(any(a == "wrong" and "refresh" in u for a, u in self.calls))

    def test_rate_limit_stops_further_rooms_and_preserves_metadata(self):
        for code in (403, 429, 503):
            error = HTTPError(LIVE["url"], code, "busy", {"Retry-After": "100"}, io.BytesIO())
            error.retry_until = NOW + timedelta(seconds=100)
            docs, reports = self.collect(["open", "busy", "later"], replies={"busy": error})
            state, _ = snapshot(docs, reports)
            report = state["sources"]["cloud/stage"]
            self.assertEqual((report["httpStatus"], report["retryAfterUntil"]), (code, error.retry_until.isoformat()))
            self.assertFalse(any(a == "later" for a, _ in self.calls))

    def test_publisher_failure_and_cross_game_history_cannot_authorize_a_room(self):
        with patch.dict(sources.ADAPTERS, miyoushe=lambda *_: (_ for _ in ()).throw(TimeoutError())), \
                patch.object(sources, "api") as api:
            _, reports = sources.collect_game(GAME)
            self.assertFalse(any(r["ok"] for r in reports))
            api.assert_not_called()
        foreign = dict(article(officialLinks=[ROOM+"alien"]), gameId="another")
        _, reports = self.collect(posts=[foreign], game=dict(GAME, _liveHistory=[article()]))
        self.assertFalse(reports[-1]["ok"])
        self.assertFalse(self.calls)

    def test_retained_room_is_a_hint_only_and_rechecked_even_without_codes(self):
        docs, reports = self.collect(["open"], codes={"code_list": []})
        state, _ = snapshot(docs, reports)
        saved = state["sources"]["cloud/stage"]["verifiedRooms"]
        for hints in (dict(_verifiedRooms=saved), dict(_liveHistory=[article(key="past", officialLinks=[ROOM+"open"])])):
            docs, reports = self.collect(game=dict(GAME, **hints))
            self.assertEqual(reports[-1]["count"], 2)
            self.assertEqual(self.calls[0], ("open", "index"))
            _, reports = self.collect(game=dict(GAME, **hints), replies=dict(open=room(game="wrong")))
            self.assertFalse(reports[-1]["ok"])
        legacy = [d for d in docs if d["sourceId"] == LIVE["id"]]
        _, reports = self.collect(game=dict(GAME, _liveHistory=legacy))
        self.assertEqual(reports[-1]["count"], 2)

    def test_idle_and_network_failure_do_not_reverify_old_codes_or_change_revisions(self):
        docs, reports = self.collect(["open"])
        state, _ = snapshot(docs, reports)
        old = next(r for r in state["records"].values() if r["raw"]["sourceId"] == LIVE["id"])
        prior = old["lastVerifiedAt"]
        for failure in (True, False):
            later = NOW + timedelta(hours=5)
            docs, reports = self.collect(posts=[article("新闻", "本周更新")], home=TimeoutError() if failure else None)
            state, files = snapshot(docs, reports, state, later)
            report = state["sources"]["cloud/stage"]
            self.assertEqual((report["ok"], report["lastGoodCount"], report["consecutiveFailures"]),
                             (not failure, 2, int(failure)))
            self.assertEqual((old["lastVerifiedAt"], old["archive"], old["revisions"]), (prior, [], []))
            self.assertTrue(all(e["isStale"] for e in files["events.json"]["events"] if e["eventType"] == "code"))
        self.assertEqual(migrate_records([GAME], state, force=True), 3)
        self.assertEqual(old["lastVerifiedAt"], prior)

    def test_retired_room_with_still_confirmed_deadline_keeps_real_verification_time(self):
        docs, reports = self.collect(["open"])
        state, _ = snapshot(docs, reports)
        previous = [r["raw"] for r in state["records"].values()]
        later = NOW + timedelta(hours=4)
        docs, reports = self.collect(game=dict(GAME, _liveHistory=previous), replies={"open": CLOSED})
        for report in reports:
            report["checkedAt"] = later.isoformat()
        _, files = snapshot(docs, reports, state, later)
        self.assertTrue(reports[-1]["ok"])
        codes = files["games/cloud/events.json"]["events"]
        self.assertEqual(len(codes), 2)
        for code in codes:
            self.assertEqual(instant(code["lastVerifiedAt"]), NOW)
        self.assertFalse(materialize([GAME], state, END)["games/cloud/events.json"]["events"])

    def test_list_in_authenticated_recap_supplements_but_does_not_duplicate_feed(self):
        post = article(TITLE+"速览", "本次前瞻特别节目兑换码（晶体*200）：\nA4B5C6D7\nNEW87653\n*兑换码将于1月1日 23:59:59失效")
        docs, reports = self.collect(["open"], posts=[post])
        _, files = snapshot(docs, reports)
        events = files["games/cloud/events.json"]["events"]
        self.assertEqual(len(events), 3)
        joined = next(e for e in events if e["code"] == "A4B5C6D7")
        self.assertEqual((joined["adapterId"], len(joined["additionalSources"])), ("stage", 1))
        self.assertIsNone(next(e for e in events if e["code"]=="NEW87653")["startTime"])

    def test_navigation_failure_keeps_direct_success_and_bad_item_is_not_idle(self):
        docs, reports = self.collect(posts=[article(officialLinks=[ROOM+"direct"])], home={})
        self.assertTrue(reports[-1]["partial"])
        self.assertEqual(reports[-1]["count"], 2)
        _, reports = self.collect(home={"navigator": [{}, {"app_path": ROOM + "direct"}]})
        self.assertEqual((reports[-1]["partial"], reports[-1]["count"]), (True, 2))
        docs, reports = self.collect(["open"], codes={"code_list": [entry(), {}, entry()]})
        self.assertEqual((reports[-1]["partial"], reports[-1]["count"]), (True, 1))
        self.assertEqual(len(docs), 2)
        self.assertFalse(reports[-1]["ok"])

    def test_plain_html_cards_and_link_limit(self):
        inserts = [dict(insert="关注", attributes=dict(link="https://www.miyoushe.com/"))] * 14
        inserts += [dict(insert={"link_card": {"url": ROOM+"card"}}), dict(insert=ROOM+"text")]
        post = dict(uid=AUTHOR, post_id="7", game_id=123, subject=TITLE, structured_content=json.dumps(inserts))
        author = dict(uid=AUTHOR, certification=dict(type=1, label=FEED["authors"][AUTHOR]))
        with patch.object(sources, "api", side_effect=[{"list": []}]*3+[dict(list=[dict(post=post,user=author)])]):
            doc, = sources.miyoushe(GAME, FEED)
        self.assertTrue({ROOM+"card", ROOM+"text"} <= set(doc["metadata"]["officialLinks"]))
        self.assertIsNone(room_id("https://other.mihoyo.com/bbs/event/live/?act_id=wrong"))
        with self.assertRaises(ValueError):
            room_id(ROOM+"open&act_id=other")
        _, reports = self.collect(posts=[article(body='<a href="'+ROOM+'html">直播间</a>')])
        self.assertEqual(reports[-1]["count"], 2)


class BroadcastEvidence(unittest.TestCase):
    def test_pinned_author_code_requires_same_post_game_identity_and_validity_window(self):
        label = "兑换码有效期：2034年12月31日20:00-1月1日23:59"
        original = article("装扮上新", "请在本帖评论区领取兑换码\n"+label)
        author = dict(uid=AUTHOR, certification=dict(type=1, label=FEED["authors"][AUTHOR]))
        reply = dict(game_id=123, uid=AUTHOR, post_id="1", reply_id="82", created_at=int(NOW.timestamp())-60,
                     struct_content=json.dumps([dict(insert="兑换码：windyblue\n"+label)]))
        owner = dict(reply=reply, user=author, is_lz=True)
        player = dict(owner, is_lz=False, reply=dict(reply, uid="9", reply_id="20"))
        valid = dict(post_owner_uid=AUTHOR, pin_reply_id="82", list=[player, owner])
        with patch.object(sources, "api") as api, patch.object(sources, "datetime", wraps=datetime) as clock:
            for when in (NOW-timedelta(days=1), NOW+timedelta(days=3)):
                clock.now.return_value = when
                self.assertIsNone(sources.pinned_code(GAME, FEED, original))
                api.assert_not_called()
            clock.now.return_value = NOW
            api.return_value = valid
            result = sources.pinned_code(GAME, FEED, original)
            _, (gift,) = parse_document(result, NOW.isoformat())
            self.assertEqual((gift["code"], status(gift, NOW)), ("windyblue", "active"))
            self.assertEqual(gift["endTime"], "2035-01-01T23:59:00+08:00")
            self.assertNotEqual(gift["startTime"], gift["publishedAt"])
            self.assertEqual(gift["expiresEvidenceUrl"], original["url"])
            api.return_value = dict(valid, pin_reply_id="0")
            self.assertIsNone(sources.pinned_code(GAME, FEED, original))
            for bad in (dict(valid, post_owner_uid="9"), dict(valid, pin_reply_id="20"),
                        dict(valid, list=[dict(owner, user=dict(author, certification={}))]),
                        *(dict(valid, list=[dict(owner, reply=dict(reply, **fields))]) for fields in
                          (dict(is_deleted=1), dict(post_id="9"), dict(game_id=999), dict(uid="9"),
                           dict(struct_content=reply["struct_content"].replace("23:59","21:40"))))):
                api.return_value = bad
                with self.assertRaises(ValueError):
                    sources.pinned_code(GAME, FEED, original)

    def test_upstream_edit_timestamp_alone_does_not_displace_real_archives(self):
        post = article(revisedAt=NOW.isoformat())
        reports = [dict(sourceId=FEED["id"], ok=True)]
        state, _ = snapshot([post], reports)
        before, = state["records"].values()
        newer = article(revisedAt=(NOW+timedelta(seconds=1)).isoformat())
        snapshot([newer], reports, state, NOW+timedelta(minutes=1))
        row, = state["records"].values()
        self.assertEqual((row["revisions"], row["archive"], row["updatedAt"], row["sourceHash"]),
                         ([], [], before["updatedAt"], before["sourceHash"]))
        self.assertNotEqual(row["lastVerifiedAt"], before["lastVerifiedAt"])
        snapshot([dict(newer, text="官方更正")], reports, state, NOW+timedelta(minutes=2))
        changed, = state["records"].values()
        self.assertEqual((len(changed["revisions"]), changed["archive"][0]["raw"]), (1, newer))

    def test_standalone_codes_keep_case_and_never_inherit_activity_dates(self):
        body = ("活动时间：12月25日-1月20日\n兑换码：MIXED33case\n头像预览\n"
                "礼包码：GiftWithCase\n※每个账号限用一次。")
        _, events = parse_document(article("每日签到正式上线", body), NOW.isoformat())
        gifts = [e for e in events if e["eventType"] == "code"]
        self.assertEqual([e["code"] for e in gifts], ["MIXED33case", "GiftWithCase"])
        self.assertTrue(all(status(e, NOW) == "unknown" and not e["endDate"] for e in gifts))
        _, (direct,) = parse_document(article("兑换码", "兑换码：MIXED33case"), NOW.isoformat())
        self.assertEqual(direct["codes"], ["MIXED33case"])
        for line in ("兑换码示例：Example12", "兑换码：Example12（示例）请勿使用", "兑换码：12345678"):
            self.assertFalse(parse_document(article("每日签到正式上线", line), NOW.isoformat())[1])

    def test_relative_broadcast_requires_clock_and_matching_official_countdown(self):
        for clock, expected in [("00:00（3小时后）", "2035-01-01T00:00:00+08:00"),
                                ("23:00（2小时后）", "2034-12-31T23:00:00+08:00"),
                                ("23:00（3小时后）", None), ("23:00", None)]:
            doc = article("公测前瞻特别节目即将开始", "前瞻特别节目将于"+clock+"正式开播。")
            _, (event,) = parse_document(doc, NOW.isoformat())
            self.assertEqual(event["startTime"], expected)
            self.assertIsNone(event["endTime"])
            if expected:
                self.assertEqual(event["startTimeConfidence"], "official_rule")

    def test_code_deadline_language_precision_and_rollover(self):
        for phrase, precision, date in [
            ("兑换码将于11月22日 23:59:59失效", "second", "2034-11-22T23:59:59+08:00"),
            ("礼包码有效期截止至1/2 00:30", "minute", "2035-01-02T00:30:00+08:00"),
            ("兑换码使用期限至2035.1.1", "day", "2035-01-01"),
            ("兑换码有效至1月1日晚八点整", "hour", "2035-01-01T20:00:00+08:00"),
            ("兑换码于2034-12-31 24:00过期", "minute", "2035-01-01T00:00:00+08:00"),
            ("礼包码失效时间：2035年1月1日 12：00", "minute", "2035-01-01T12:00:00+08:00"),
        ]:
            post = article(body=phrase)
            if "11月" in phrase:
                post["publishedAt"] = "2034-11-20T19:30:00+08:00"
            with self.subTest(phrase=phrase):
                (point, _, _), = code_expiries(post, phrase)
                self.assertEqual(point, (precision, date))
        for text in ("兑换码将于1月1日12:00发放", "活动结束时间：1月1日", "兑换码将于2月30日失效",
                     "兑换码将于1月1日12:00过期（日本时间）", "兑换码将于1月1日26:30过期"):
            self.assertFalse(list(code_expiries(article(), text)))
        self.assertFalse(list(code_expiries({}, EXPIRY)))

    def test_exact_version_and_nearby_official_expiry_only(self):
        for doc in (article(TITLE.replace("12.13", "112.13")), article(TITLE.replace("12.13", "12.1")),
                    dict(article(), publishedAt=(NOW-timedelta(days=15)).isoformat()),
                    article(body="活动结束时间：1月1日12:00"), dict(article(), url="https://example.com")):
            self.assertEqual(expiry_for([doc], "12.13", NOW), {})
        evidence = [article(), article(body="兑换码有效期至1月2日12:00")]
        self.assertTrue(expiry_for(evidence, "12.13", NOW)["reviewRequired"])
        raw = article("兑换码", "兑换码：ABC123\n直播时间：1月1日12:00\n活动结束时间：1月2日")
        _, (e,) = parse_document(raw, NOW.isoformat())
        self.assertEqual((e["startTime"], e["endTime"], status(e, NOW)), (None, None, "unknown"))

    def test_preview_times_ignore_side_campaigns_and_merge_distinct_publishers(self):
        primary = article(TITLE+"预告", "前瞻特别节目将于12月31日（本周日）晚20:00正式开启。\n"
                          "活动时间：12月29日-12月31日20:00\n活动时间：12月31日-1月2日23:59")
        secondary = dict(primary, sourceId="site", sourceTier="P2", id="site:2", title="《云岛》"+TITLE+"预告")
        reports = [dict(sourceId=s, ok=True) for s in ("miyoushe", "site")]
        for body, state in [("前瞻直播将于2034/12/31 20:00:00播出", "unknown"), ("时间待公布", "unknown"),
                            ("开播时间：2034年12月31日", "unknown"), ("直播时间：12月31日21:00", "conflict")]:
            _, files = snapshot([primary, dict(secondary, text=body)], reports)
            e, = files["events.json"]["events"]
            self.assertEqual((e["startTime"], e["endTime"], e["status"]),
                             ("2034-12-31T20:00:00+08:00", None, state))
            self.assertEqual(len(e["additionalSources"]), 1)
            self.assertFalse(files["overview.json"]["games"][0]["events"])

    def test_named_edition_and_labelled_windows_remain_subject_specific(self):
        preview = article("【转发抽奖】12.13「风起」前瞻节目预告",
                          "2034年12月31日20:00，敬请锁定官方直播间！\n活动时间：12月20日-12月31日18:00")
        _, (event,) = parse_document(preview, NOW.isoformat())
        self.assertEqual((event["version"], event["startTime"], event["endTime"]),
                         ("12.13", "2034-12-31T20:00:00+08:00", None))
        self.assertFalse(parse_document(dict(preview, text="12月31日20:00，敬请锁定开奖名单！"), NOW.isoformat())[1])
        _, (event,) = parse_document(article(TITLE+"预告", "直播时间：12月31日20:00 至 12月31日21:45\n"+EXPIRY), NOW.isoformat())
        self.assertEqual(event["endTime"], "2034-12-31T21:45:00+08:00")
        (point, _, _), = code_expiries(article(), "兑换码有效期：12月31日20:00至1月1日12:00")
        self.assertEqual(point[1], "2035-01-01T12:00:00+08:00")

    def test_published_content_and_recap_do_not_become_live_events(self):
        preview = article(TITLE+"预告", "前瞻节目将于12月31日20:00正式播出。")
        show = article(TITLE, "新版本将于1月8日上线。", "2")
        summary = article(TITLE+"速览", "敬请期待新版本！", "3")
        recap = article(TITLE+"回顾长图", "本次特别节目现已结束。", "4")
        reports = [dict(sourceId="miyoushe", ok=True)]
        for proof, ended in [(recap, True), (dict(recap, title=TITLE.replace("12.13","12.12")+"回顾"), False),
                             (dict(recap, metadata={"server": "JP"}), False),
                             (dict(recap, publishedAt=(NOW+timedelta(days=1)).isoformat()), False)]:
            _, files = snapshot([preview, show, summary, proof], reports)
            event, = files["events.json"]["events"]
            self.assertEqual(event["status"], "ended" if ended else "unknown")
            self.assertIsNone(event["endTime"])
            if ended:
                self.assertEqual(event["endConditionSourceUrl"], recap["url"])

    def test_poster_requires_label_consensus_and_matching_deadline_and_is_cached(self):
        readings = ["兑换码\nMIST9999", "前瞻兑换码 MIST9999\n23:59:59", "1.1"]
        self.assertEqual(agreed_code(readings, instant(END)), "MIST9999")
        for suspect in (readings[:2], readings[1:], ["兑换码 MIST9998", *readings[1:]],
                        [item.replace("兑换码", "序号") for item in readings]):
            self.assertIsNone(agreed_code(suspect, instant(END)))
        site = dict(id="site", type="cms", tier="P2")
        game = dict(GAME, sources=[site, LIVE])
        doc = dict(article(), sourceId="site", sourceTier="P2", images=["https://fastcdn.mihoyo.com/poster.png"])
        state = dict(records={}, sources={})
        ingest(state, game, [doc], [dict(sourceId="site", ok=True)], NOW.isoformat())
        later = NOW + timedelta(days=2)
        with patch("collector.calendar_ocr.engine", return_value="tesseract"), \
                patch("collector.calendar_ocr.poster_code", return_value="MIST9999") as read:
            recover_poster_codes([game], state, NOW)
            read.assert_not_called()
            for _ in range(2):
                recover_poster_codes([game], state, later)
            read.assert_called_once()
        migrate_records([game], state, force=True)
        files = materialize([game], state, later.isoformat())
        event, = files["events.json"]["events"]
        self.assertEqual((event["code"], event["status"], event["endTime"]), ("MIST9999", "ended", END))
        self.assertIsNone(event["startTime"])
        self.assertEqual(event["lastVerifiedAt"], NOW.isoformat())

    def test_one_bad_detail_does_not_destroy_other_official_articles(self):
        src = dict(id="site", type="ggz", tier="P2", url="https://www.benghuai.com/news/getNotice")
        listing = dict(new=[{"id": "1"}, {"id": "2"}], version=[], gach=[], event=[])
        valid = dict(id="2", type="1", title="活动", text="活动内容", time="2024-01-01 00:00:00")
        with self.assertLogs(sources.LOG, level="WARNING"), patch.object(sources, "read", side_effect=[json.dumps(dict(retcode=1, data=d))
                                                      for d in (listing, {"id": "wrong"}, valid)]):
            docs, (report,) = sources.collect_game(dict(GAME, sources=[src]))
        self.assertEqual((report["ok"], report["partial"], docs[0]["id"]), (False, True, "site:2"))
