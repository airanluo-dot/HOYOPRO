import copy
import gzip
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock

from collector.polling import failure_delay, nearby_games, plan, retry_deadlines
from collector.run import canonical, ingest, materialize, read_state, run

NOW = datetime(2026, 11, 30, 8, 0, tzinfo=timezone.utc)
GAME = {
    "id":"fixture", "name":"调度测试", "lifecycle":"已公开","officialUrl":"https://www.mihoyo.com/",
    "sources":[{"id":key, "tier":tier,"type":kind,"url":"https://" + host + "/"}
        for key,tier,kind,host in (("notices","P0","notices","hk4e-ann-api.mihoyo.com"),
                                   ("miyoushe","P1","miyoushe","bbs-api.miyoushe.com"),
                                   ("website","P2","cms","api-takumi-static.mihoyo.com"),
                                   ("video","P3","youtube","www.youtube.com"),
                                   ("live","P1","livestream","api-takumi.mihoyo.com"))]}


def state_at(stamp):
    return {"format":1,"records":{},"sources":{
        "fixture/"+s["id"]: {"sourceId":s["id"],"gameId":"fixture","checkedAt":stamp.isoformat(),"ok":True,
                             "sourceTier":s["tier"],"lastSuccessAt":stamp.isoformat(),"consecutiveFailures":0}
        for s in GAME["sources"]}}


def ids(registry):
    return [s["id"] for g in registry for s in g["sources"]]


def event(boundary):
    return {"gameId":"fixture","status":"upcoming","priority":0,"eventType":"launch","startTime":boundary.isoformat(),
            "startTimeConfidence":"official","isStale":False}


class Schedule(unittest.TestCase):
    def test_uniform_two_hour_cadence_and_manual(self):
        state = state_at(NOW)
        self.assertEqual(ids(plan([GAME],state,[],NOW+timedelta(minutes=6),True)),[])
        self.assertEqual(ids(plan([GAME],state,[],NOW+timedelta(minutes=15),True)),[])
        self.assertEqual(ids(plan([GAME],state,[],NOW+timedelta(minutes=30),True)),[])
        self.assertEqual(len(ids(plan([GAME],state,[],NOW+timedelta(hours=1),True))),0)
        self.assertEqual(len(ids(plan([GAME],state,[],NOW+timedelta(hours=2),True))),5)
        self.assertEqual(len(ids(plan([GAME],state,[],NOW,False))),5)

    def test_event_acceleration_is_paused_but_eligibility_is_preserved(self):
        near = event(NOW+timedelta(minutes=15))
        state = state_at(NOW-timedelta(minutes=15))
        self.assertEqual(nearby_games([near],NOW),{"fixture"})
        self.assertEqual(ids(plan([GAME],state,[near],NOW,True)),[])
        for change in ({"startTime":None,"startDate":"2026-11-30"},{"startTimeConfidence":"estimated"},
                       {"isStale":True},{"status":"conflict"},{"status":"cancelled"},
                       {"eventType":"activity"},{"startTime":(NOW+timedelta(hours=2)).isoformat()}):
            self.assertEqual(nearby_games([dict(near,**change)],NOW),set())

    def test_bounded_deterministic_cooldown_survives_reload(self):
        delay = failure_delay("fixture/notices",2,15)
        self.assertEqual(delay,failure_delay("fixture/notices",2,15))
        self.assertGreaterEqual(delay,timedelta(hours=1))
        self.assertLess(delay,timedelta(minutes=62))
        self.assertEqual(failure_delay("fixture/foo",2000,60),timedelta(hours=6))
        state=state_at(NOW)
        state["sources"]["fixture/notices"].update(ok=False,consecutiveFailures=2)
        self.assertNotIn("notices",ids(plan([GAME],json.loads(json.dumps(state)),[],NOW+delay-timedelta(seconds=1),True)))
        self.assertIn("notices",ids(plan([GAME],state,[],NOW+delay,True)))

    def test_dependency_requires_same_run_and_cannot_force_early_retry(self):
        state=state_at(NOW-timedelta(hours=2))
        state["sources"]["fixture/miyoushe"].update(ok=False,checkedAt=NOW.isoformat(),consecutiveFailures=2)
        self.assertNotIn("live",ids(plan([GAME],state,[],NOW,True)))
        # Defense in depth: a misleading positive dependent response is rejected if its prerequisite is invalid.
        reports = [{"sourceId":"miyoushe","ok":True}, {"sourceId":"live","ok":True,"allowEmpty":True,"emptyReason":"test"}]
        ingest(state,GAME,[],reports,NOW.isoformat())
        self.assertFalse(state["sources"]["fixture/live"]["ok"])
        self.assertEqual(state["sources"]["fixture/live"]["lastSuccessAt"],(NOW-timedelta(hours=2)).isoformat())

    def test_retry_after_may_exceed_generic_backoff_and_blocks_other_adapters(self):
        state=state_at(NOW)
        until=NOW+timedelta(days=1)
        state["sources"]["fixture/website"].update(ok=False,consecutiveFailures=1,httpStatus=429,
              retryHost="bbs-api.miyoushe.com",retryAfterUntil=until.isoformat())
        for adaptive in (True,False):
            chosen=ids(plan([GAME],state,[],NOW+timedelta(hours=8),adaptive))
            self.assertNotIn("website",chosen); self.assertNotIn("miyoushe",chosen); self.assertNotIn("live",chosen)
        self.assertEqual(retry_deadlines(state["sources"].values(),until),{})

    def test_no_due_sources_perform_no_io_and_keep_last_verification(self):
        now=datetime.now(timezone.utc)
        state=state_at(now)
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); target=base/"state"/"records.json.gz"; target.parent.mkdir()
            target.write_bytes(gzip.compress(canonical(state)))
            output=base/"output"
            output.mkdir(); (output/"overview.json").write_bytes(b"previous publication")
            collect=Mock(side_effect=AssertionError("unexpected upstream call"))
            self.assertIsNone(run([GAME],target.parent,output,collect,adaptive=True))
            collect.assert_not_called()
            self.assertEqual(read_state(target),state)
            self.assertEqual((output/"overview.json").read_bytes(),b"previous publication")

    def test_partial_run_preserves_skipped_source_and_raw_evidence(self):
        now=datetime.now(timezone.utc).replace(microsecond=0)
        earlier=now-timedelta(hours=2); state=state_at(now)
        def raw(key):
            return {"id":key,"gameId":"fixture","sourceId":key,"sourceTier":"P0" if key=="notices" else "P3",
                    "title":"「测试」活动","text":"活动安排待公布。","url":"https://www.mihoyo.com/","publishedAt":None}
        ingest(state,GAME,[raw("video")],[{"sourceId":"video","ok":True}],(now-timedelta(days=220)).isoformat())
        state["sources"]["fixture/video"].update(checkedAt=now.isoformat(),lastSuccessAt=now.isoformat())
        state["sources"]["fixture/notices"]["checkedAt"]=earlier.isoformat()
        prior=copy.deepcopy(state["sources"]["fixture/video"])
        old_row=copy.deepcopy(next(iter(state["records"].values())))
        reported=(now-timedelta(seconds=1)).isoformat()
        def collect(g):
            self.assertEqual(ids([g]),["notices"])
            return [raw("notices")],[{"sourceId":"notices","ok":True,"checkedAt":reported}]
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); target=base/"state"/"records.json.gz"; target.parent.mkdir()
            target.write_bytes(gzip.compress(canonical(state)))
            run([GAME],target.parent,base/"output",collect,adaptive=True)
            updated=read_state(target)
            self.assertEqual(updated["sources"]["fixture/video"],prior)
            same=next(r for r in updated["records"].values() if r["raw"]["sourceId"]=="video")
            self.assertEqual(same,old_row)
            self.assertEqual(updated["sources"]["fixture/notices"]["lastSuccessAt"],reported)
            status = json.loads((base/"output"/"status.json").read_bytes())
            self.assertEqual({s["refreshIntervalMinutes"] for s in status["sources"]}, {120})

    def test_429_without_retry_after_protects_shared_host_on_manual_runs(self):
        state=state_at(NOW)
        state["sources"]["fixture/website"].update(ok=False,consecutiveFailures=1,httpStatus=429,
                                                  retryHost="bbs-api.miyoushe.com")
        targets=ids(plan([GAME],state,[],NOW+timedelta(minutes=2),False))
        self.assertNotIn("website",targets)
        self.assertNotIn("miyoushe",targets)
        self.assertNotIn("live",targets)
        self.assertIn("website",ids(plan([GAME],state,[],NOW+timedelta(hours=2),False)))
