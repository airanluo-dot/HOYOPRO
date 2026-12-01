import copy
import unittest

from collector.banner_windows import short_wish_name, reconcile_banners
from collector.parser import parse_document, instant, status
from collector.sources import relevant

NOW = "2026-11-30T08:00:00+00:00"


def raw(id, title, text, published, src="miyoushe",game="genshin"):
    return {"id":id,"title":title,"text":text,"publishedAt":published,"sourceId":src,
            "sourceTier":{"in-game":"P0","miyoushe":"P1","website":"P2"}[src],"gameId":game,
            "url":"https://www.miyoushe.com/ys/article/"+id,"lastVerifiedAt":NOW}


def preview(id, window, names, phase="第一期",src="website"):
    return raw(id, "7.2版本活动祈愿预告"+phase,
               "本期活动祈愿时间为"+window+"。\n限定5星武器"+names+"等的祈愿获取概率将大幅提升！",
               "2026-11-02T12:00:00+08:00",src)


def pool(id, names, published, src="miyoushe",window=None):
    title = "《原神》「神铸赋形」活动祈愿现已开启" if src=="website" else "「神铸赋形」祈愿：" + names + "概率UP！"
    text = ("活动期间，限定5星武器"+names+"的祈愿获取概率将大幅提升！\n"
            "活动期间，4星武器「单手剑·试作」的祈愿获取概率将大幅提升！")
    if window: text+="\n祈愿时间\n概率提升武器（5星）\n"+window
    return raw(id,title,text,published,src)


def events(raw_docs):
    return [e for d in raw_docs for e in parse_document(d,NOW)[1]]


class BannerWindows(unittest.TestCase):
    first="2026/11/04 7.2版本更新后 ~ 2026/11/24 17:59"
    second="2026/11/24 18:00 ~ 2026/12/15 14:59"
    roster1="「法器·秘星典谕」「单手剑·静水流涌之辉」"
    roster2="「单手剑·朏魄含光」「弓·霜结的誓金枝」"

    def test_distinct_reruns_of_same_named_weapon_pool(self):
        old=pool("101",self.roster1,"2026-11-04T09:50:00+08:00","website")
        current=pool("102",self.roster2,None,"in-game",self.second)
        second_source=pool("103",self.roster2,"2026-11-19T16:00:00+08:00")
        old_preview=preview("201",self.first,"「秘星典谕」「静水流涌之辉」")
        current_preview=preview("202",self.second,"「朏魄含光」「霜结的誓金枝」","第二期")
        docs=[old,current,second_source,old_preview,current_preview]
        original=events(docs)
        reference=copy.deepcopy(original)
        actual=reconcile_banners(original,docs)
        self.assertEqual(original,reference)
        self.assertEqual(len(actual),2)
        a=next(e for e in actual if "法器·秘星典谕" in e["upEquipment"])
        self.assertEqual(a["startDate"],"2026-11-04"); self.assertIsNone(a["startTime"])
        self.assertEqual(a["endTime"],"2026-11-24T17:59:00+08:00")
        self.assertEqual(a["phase"],"第一期")
        self.assertEqual(status(a,instant(NOW)),"ended")
        self.assertEqual(a["windowEvidenceUrl"],old_preview["url"])
        b=next(e for e in actual if "单手剑·朏魄含光" in e["upEquipment"])
        self.assertEqual(b["endTime"],"2026-12-15T14:59:00+08:00")
        self.assertTrue({second_source["id"],current_preview["id"]}<={t["sourceId"] for t in b["additionalSources"]})
        self.assertEqual(status(b,instant(NOW)),"active")

    def test_overlapping_partial_five_star_roster_or_wrong_server_cannot_supply_dates(self):
        item=pool("301",self.roster1,"2026-11-04T12:00:00+08:00")
        missing=preview("401",self.first,"「秘星典谕」")
        foreign=preview("402",self.first,"「秘星典谕」「静水流涌之辉」")
        foreign["metadata"]={"server":"overseas"}
        e,=reconcile_banners(events([item]),[item,missing,foreign])
        self.assertIsNone(e["endTime"])
        self.assertFalse(e["additionalSources"])

    def test_identical_roster_from_old_publication_is_not_current(self):
        old=pool("501",self.roster2,"2025-11-24T10:00:00+08:00")
        current=pool("502",self.roster2,None,"in-game",self.second)
        bulletin=preview("503",self.second,"「朏魄含光」「霜结的誓金枝」","第二期")
        records=reconcile_banners(events([old,current]),[old,current,bulletin])
        self.assertEqual(len(records),2)
        self.assertIsNone(next(e for e in records if e["sourceId"]=="501")["endTime"])

    def test_disagreement_within_same_phase_is_visible(self):
        item=pool("601",self.roster2,None,"in-game",self.second)
        changed=preview("602",self.second.replace("14:59","20:00"),"「朏魄含光」「霜结的誓金枝」","第二期")
        e,=reconcile_banners(events([item]),[item,changed])
        self.assertTrue(e.get("conflict"));self.assertEqual(e["endTimeConfidence"],"unverified")
        self.assertEqual(status(e,instant(NOW)),"conflict")
        self.assertEqual(e["additionalSources"][0]["endTime"],"2026-12-15T20:00:00+08:00")

    def test_warps_with_compatible_relative_and_calendar_starts_merge(self):
        base=pool("701",self.roster2,None,"in-game",self.second)
        a=events([base])[0]
        a.update(gameId="starrail",title="「愚戏众星」角色跃迁",upCharacters=["阿哈","艾丝妲"],upEquipment=[],
                 startTime=None,startDate=None,startCondition="4.7版本更新后",version="4.7",
                 startTimePrecision="relative",endTime="2026-12-22T15:00:00+08:00")
        b=dict(a,eventId="other",adapterId="miyoushe",sourceId="702",sourceUrl="https://www.miyoushe.com/sr/article/702",
               startDate="2026-11-11",startTimePrecision="day",sourceTier="P1")
        e,=reconcile_banners([a,b],[])
        self.assertEqual((e["startDate"],e["startCondition"]),("2026-11-11","4.7版本更新后"))
        self.assertEqual(e["sourceId"],"701")
        self.assertEqual(e["additionalSources"][0]["sourceId"],"702")
        b=dict(b,upCharacters=["阿哈","丙"])
        self.assertEqual(len(reconcile_banners([a,b],[])),2)

    def test_full_version_warp_repeated_in_both_phase_bulletins_on_three_portals(self):
        docs=[]
        for src in ("in-game","miyoushe","website"):
            start = ("" if src=="in-game" else "2026/11/11 ") + "4.7版本更新后"
            body = ("限定5星角色「星神★阿哈」跃迁成功概率限时提升，跃迁时间为 " + start + " - 2026/12/22 15:00。\n"
                    "「愚戏众星」角色活动跃迁期间，限定5星角色「星神★阿哈」，4星角色「艾丝妲」跃迁成功概率限时提升。")
            for phase in ("其一","其二"):
                docs.append(raw(src+phase,"4.7版本活动跃迁（"+phase+"）",body,NOW,src,"starrail"))
        repeated=events(docs)
        self.assertEqual(len(repeated),6)
        one,=reconcile_banners(repeated,docs)
        self.assertEqual(one["startDate"],"2026-11-11")
        self.assertEqual(one["startCondition"],"4.7版本更新后")
        self.assertEqual({one["sourceId"],*(s["sourceId"] for s in one["additionalSources"])},{d["id"] for d in docs})
        self.assertEqual(reconcile_banners(reversed(repeated),reversed(docs)),[one])
        # A new game publishing the same format follows the same rule and keeps its own evidence.
        alternate = [dict(doc, gameId="another-game", id="other-" + doc["id"]) for doc in docs]
        combined = docs + alternate
        both = reconcile_banners(events(combined), combined)
        self.assertEqual({e["gameId"] for e in both}, {"starrail", "another-game"})
        self.assertEqual(len(both), 2)
        for event in both:
            source_ids = {event["sourceId"], *(s["sourceId"] for s in event["additionalSources"])}
            self.assertEqual(source_ids, {d["id"] for d in combined if d["gameId"] == event["gameId"]})
        other=dict(repeated[0],eventId="separate",sourceId="another",startTime="2026-12-02T12:00:00+08:00",startCondition=None)
        self.assertEqual(len(reconcile_banners([repeated[0],other],docs)),2)
        for change in ({"version":"4.8"},{"endTimeConfidence":"estimated"},{"startCondition":"其他开放条件"},{"server":"global"}):
            altered=dict(repeated[1],**change)
            self.assertEqual(len(reconcile_banners([repeated[0],altered],docs)),2)

    def test_shortened_wish_title_requires_the_named_pool_and_matching_roster(self):
        name="神铸赋形"
        doc=pool("711",self.roster1,"2026-11-02T12:00:00+08:00")
        doc["text"]="活动期间，旅行者可以在「"+name+"」活动祈愿中获得更多武器与角色！\n"+doc["text"]
        summary=preview("712",self.first,"「秘星典谕」「静水流涌之辉」")
        for prefix in (name,"「"+name+"」"):
            doc["title"]=prefix+"："+self.roster1+"概率UP！"
            self.assertTrue(relevant(doc["title"],doc["text"],"原神",doc["publishedAt"]))
            self.assertFalse(short_wish_name(doc["title"],doc["text"].replace(name,"另一池")))
            self.assertFalse(short_wish_name(doc["title"].replace("秘星典谕","另一武器"),doc["text"]))
            shortened,=events([doc])
            recovered,=reconcile_banners([shortened],[doc,summary])
            self.assertEqual((recovered["phase"],recovered["endTime"]),("第一期","2026-11-24T17:59:00+08:00"))
            website=pool("713",self.roster1,"2026-11-04T12:00:00+08:00","website")
            merged,=reconcile_banners(events([doc,website]),[doc,website,summary])
            self.assertEqual(len(merged["additionalSources"]),2)

    def test_no_synthetic_event_from_summary_or_transfer_across_explicit_phases(self):
        notice=preview("801",self.second,"「朏魄含光」「霜结的誓金枝」","第二期")
        self.assertEqual(reconcile_banners([], [notice]),[])
        item=pool("802",self.roster2,"2026-11-24T12:00:00+08:00")
        primary,=events([item]); primary["version"]="7.1"
        e,=reconcile_banners([primary],[item,notice]);self.assertIsNone(e["endTime"])

    def test_chronicled_wish_uses_selectable_roster_not_falsely_up_names(self):
        text="活动期间，旅行者可自主选择并定轨。\n限定5星角色「甲」「乙」，限定5星武器「弓·丙」限时登场。"
        p=raw("901","「择星」祈愿：集录祈愿开启！",text+"\n祈愿时间\n"+self.second,None,"in-game")
        q=raw("902","《原神》「择星」集录祈愿现已开启",text,"2026-11-24T18:00:00+08:00","website")
        e,=reconcile_banners(events([p,q]),[p,q])
        self.assertEqual(e["selectableCharacters"],["甲","乙"])
        self.assertEqual(e["selectableEquipment"],["弓·丙"])
        self.assertFalse(e["upCharacters"]);self.assertFalse(e["upEquipment"])
        self.assertEqual(e["endTime"],"2026-12-15T14:59:00+08:00")

    def test_only_validated_witness_art_and_supported_precision_transfer(self):
        item=pool("910",self.roster2,None,"in-game",self.second)
        lead,=events([item]);lead.update(editorialAssets=[])
        proof={"url":"https://act-webstatic.mihoyo.com/banner.webp","sourceUrl":"https://www.miyoushe.com/ys/article/911",
               "method":"single-game-banner","evidence":"exact pool"}
        witness=dict(lead,eventId="second",sourceId="911",adapterId="website",sourceTier="P2",
                     editorialAssets=[proof,proof],assets=[{"url":"https://act-webstatic.mihoyo.com/other.webp"}],
                     endTimePrecision="second",sourceUrl=proof["sourceUrl"])
        record,=reconcile_banners([lead,witness],[item])
        self.assertEqual(record["editorialAssets"],[proof])
        self.assertNotIn(witness["assets"][0],record["assets"])
        self.assertEqual(record["endTimePrecision"],"second")
        self.assertEqual(record["additionalSources"][0]["endTimePrecision"],"second")
