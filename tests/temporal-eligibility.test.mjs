import test from 'node:test';
import assert from 'node:assert/strict';
import { DAY, timeState, timeLabel, stateLabel, openingNoticeVisible, listedEvents, listedBanner, bannerGroup, bannerLabel, schedule, rankHighlights, pickFeature } from '../public/model.mjs';

const at = Date.parse('2026-11-30T12:00:00+08:00');
const iso = seconds => new Date(at+seconds*1000).toISOString();
const game={id:'genshin'};
const base = {gameId:'genshin',eventId:'one',eventType:'activity',priority:1,status:'unknown'};
const start = seconds => ({startTime:iso(seconds),startTimePrecision:'minute',startTimeConfidence:'official'});
const end = seconds => ({endTime:iso(seconds),endTimePrecision:'minute',endTimeConfidence:'official'});
const everyList = e => Object.values(schedule([e],at)).flat();

test('the banner section includes announced lineups without promoting them to active events',()=>{
  const game={id:'zzz',currentVersion:'3.3',versionServer:'CN',versionSourceUrl:'https://zzz.mihoyo.com/'}, clock=Date.parse('2026-12-02T00:27:49+08:00');
  const pool={...base,gameId:'zzz',server:'CN',eventType:'banner',sourceUrl:'https://zzz.mihoyo.com/',version:'3.4',
    upCharacters:['挽昼'],startCondition:'3.4版本更新后',startTimeConfidence:'official',startTimePrecision:'relative',
    endTime:'2027-01-12T14:59:00+08:00',endTimeConfidence:'official',endTimePrecision:'minute'};
  assert.equal(listedBanner(pool,game,clock),true);
  assert.equal(bannerLabel(pool,clock),'3.4 版本更新后开放');
  assert.equal(bannerGroup(pool,game,clock,[]),'announced');
  const opened={...pool,startConditionMet:true,startConditionSourceUrl:game.versionSourceUrl};
  const updatedGame={...game,currentVersion:'3.4'};
  assert.equal(bannerGroup(opened,updatedGame,clock,[]),'open');
  assert.equal(bannerGroup(opened,{...updatedGame,versionServer:'global'},clock,[]),'unconfirmed');
  assert.equal(bannerGroup(opened,{...updatedGame,currentVersionStale:true},clock,[]),'unconfirmed');
  assert.equal(bannerGroup(opened,{...updatedGame,versionServer:undefined},clock,[]),'unconfirmed');
  assert.equal(bannerGroup({...opened,version:'3.5'},updatedGame,clock,[]),'unconfirmed');
  const proven={...opened,startConditionServer:'CN'};
  assert.equal(bannerGroup(proven,{id:'zzz'},clock,[]),'open');
  assert.equal(bannerGroup(proven,{...updatedGame,currentVersion:'3.5'},clock,[]),'unconfirmed');
  assert.notEqual(bannerGroup(opened,game,clock,[]),'open');
  assert.equal(listedBanner(pool,game,Date.parse(pool.endTime)),false);
  assert.deepEqual(listedEvents([pool],clock),[]);
  assert.equal(pickFeature([pool],[game],clock),null);
  const preview={...pool,endTime:null,upCharacters:[],availableCharacters:['卡芙卡'],bannerAnnounced:true,
    startCondition:'1月1日后',startAfterDate:'2027-01-01',publishedAt:'2026-11-20T18:00:00+08:00'};
  assert.equal(listedBanner(preview,game,clock+20*DAY),true);
  assert.equal(bannerGroup(preview,game,clock,[]),'announced');
  assert.equal(listedBanner(preview,{...game,currentVersion:'3.5'},clock),false);
  assert.equal(listedBanner(preview,{...game,currentVersion:'3.5',versionServer:'global'},clock),true);
  for (const extra of [{isStale:true},{conflict:true},{cancelled:true},{startEvidenceState:'conflict'}]) {
    assert.equal(listedBanner({...preview,...extra},game,clock),false);
  }
  const lineup={...base,eventType:'banner',sourceUrl:pool.sourceUrl,upCharacters:['甲'],publishedAt:'2026-12-01T09:00:00+08:00'};
  assert.equal(listedBanner(lineup,game,clock),true);
  assert.equal(listedBanner(lineup,game,clock+16*DAY),false);
  const series={...lineup,publishedAt:null,bannerFamilyScope:'open_ended',bannerFamilyNote:'系列长期开放'};
  assert.equal(listedBanner(series,game,clock),true);
  assert.equal(bannerGroup(series,game,clock,[]),'unconfirmed');
  assert.equal(bannerLabel(series,clock),'系列长期开放，本期时间待核实');
});
test('a past confirmed end excludes all expired rewards even if the opening is absent or conditional',()=>{
  for (const opening of [{},{startCondition:'7.1版本更新后',startTimePrecision:'relative',startTimeConfidence:'official'},
    {startCondition:'7.1版本更新后',startConditionMet:true,startTimePrecision:'relative',startTimeConfidence:'official'}]) {
    const e={...base,...opening,...end(-60),eventType:'reward',status:'active',requiresConfirmation:true,
      availabilityScope:'limited_rewards',permanentContentNote:'活动结束后仍可体验常驻内容。'};
    assert.equal(timeState(e,at),'ended');
    assert.deepEqual(listedEvents([e],at),[]);
    assert.deepEqual(everyList(e),[]);
    assert.deepEqual(rankHighlights([e],[game],at),[]);
    assert.equal(pickFeature([e],[game],at),null);
  }
});
test('headline, publication day, version number and a bare snapshot status cannot prove an open or upcoming window',()=>{
  for (const status of ['unknown','active','upcoming']) {
    const e={...base,status,version:'7.0',title:'活动现已开启',publishedAt:iso(-10000)};
    assert.equal(timeState(e,at),'unknown');
    assert.deepEqual(listedEvents([e],at),[]);
    assert.deepEqual(schedule([e],at).starting,[]);
  }
  const cutoff={...base,status:'active',...end(200)};
  assert.equal(timeState(cutoff,at),'deadline');
  assert.deepEqual(listedEvents([cutoff],at),[]);
  assert.deepEqual(schedule([cutoff],at).ending,[cutoff]);
  assert.match(stateLabel(cutoff,at),/截止时间已确认，开始时间未核实/);
  assert.equal(timeState({...base,status:'active',...start(-200)},at),'unknown');
});
test('verified rules support active and ended version windows without manufacturing an end clock',()=>{
  const e={...base,limitedToVersion:'7.2',endCondition:'7.2版本结束前',endConditionSourceUrl:'https://ys.mihoyo.com/'};
  assert.equal(timeState(e,at),'unknown');
  assert.equal(timeState({...e,versionPeriodActive:true},at),'active');
  assert.equal(timeState({...e,endedByRule:true},at),'ended');
  assert.equal(timeState({...e,versionPeriodActive:true,...end(-100)},at),'ended');
  assert.match(timeLabel({...e,endedByRule:true},'end',at),/7\.2版本结束前/);
  assert.doesNotMatch(timeLabel(e,'end',at),/\d:\d/);
});
test('a version-bound login gift stays approximate and needs same-server opening evidence',()=>{
  const gift={...base,eventType:'reward',server:'CN',version:'4.8',startVersion:'4.8',endVersion:'5.0',
    startCondition:'4.8版本更新后',endCondition:'5.0版本结束前',startTimePrecision:'relative',endTimePrecision:'relative',
    startTimeConfidence:'official',endTimeConfidence:'official',startConditionServer:'CN',
    startConditionSourceUrl:'https://sr.mihoyo.com/news/1'};
  const preview={...gift,status:'upcoming',versionPeriodUpcoming:true,startConditionMet:false};
  const active={...gift,status:'active',versionPeriodActive:true,startConditionMet:true};
  for (const [event,label] of [[preview,'预告'],[active,'可领取']]) {
    assert.equal(timeState(event,at),event.status);
    assert.equal(stateLabel(event,at),label);
    assert.equal(timeLabel(event,'start',at),'4.8版本更新后');
    assert.equal(timeLabel(event,'end',at),'5.0版本结束前');
    assert.deepEqual(listedEvents([event],at),[event]);
    assert.deepEqual(schedule([event],at),{starting:[],ending:[],approximate:[event],unknown:[]});
    assert.equal(listedBanner(event,game,at),false);
    assert.deepEqual(listedEvents([{...event,isStale:true}],at),[]);
    for (const change of [{startConditionServer:'global'},{startConditionSourceUrl:null},{endTimeConfidence:'unknown'},
      {isStale:true},{eventType:'banner'},{versionPeriodUpcoming:true,versionPeriodActive:true}])
      assert.equal(timeState({...event,...change},at),'unknown');
  }
  assert.equal(timeState({...active,startConditionMet:false},at),'unknown');
  assert.equal(timeState({...active,...end(-10)},at),'ended');
  const ended={...gift,endedByRule:true};
  assert.equal(timeState(ended,at),'ended');
  assert.deepEqual(listedEvents([ended],at),[]);
  assert.deepEqual(everyList(ended),[]);
});
test('an exact login deadline retains its own precision and expiry',()=>{
  const guest={...base,gameId:'zzz',title:'「特别访客」活动说明',version:'3.4',
    startCondition:'3.4版本更新后',startConditionMet:true,startTimePrecision:'relative',startTimeConfidence:'official',
    endTime:'2027-02-24T05:59:00+08:00',endTimePrecision:'minute',endTimeConfidence:'official'};
  const cutoff=Date.parse(guest.endTime);
  assert.equal(timeState(guest,cutoff-1),'active');
  assert.equal(timeLabel(guest,'end',cutoff-1),'2027.02.24 05:59');
  assert.deepEqual(schedule([guest],cutoff-1).ending,[guest]);
  assert.equal(timeState(guest,cutoff),'ended');
  assert.deepEqual(listedEvents([guest],cutoff),[]);
});
test('unparsed dates, conflicting evidence and an explicit official non-announcement are distinct',()=>{
  assert.match(timeLabel(base,'end',at),/未核实/);
  assert.match(timeLabel({...base,endEvidenceState:'unverified'},'end',at),/未核实/);
  assert.equal(timeLabel({...base,endEvidenceState:'not_announced'},'end',at),'时间待官方公布');
  assert.match(stateLabel({...base,endEvidenceState:'not_announced'},at),/结束时间待官方公布/);
  assert.match(timeLabel({...base,status:'conflict',...end(300)},'end',at),/冲突/);
  assert.doesNotMatch(timeLabel({...base,endTime:iso(0),endTimePrecision:'minute'},'end',at),/12:00/);
});
test('date plus update condition retains both boundaries without claiming same-day execution',()=>{
  const e={...base,startDate:'2026-11-30',startTimePrecision:'day',startTimeConfidence:'official',
    startCondition:'版本更新后',...end(86400*3)};
  assert.equal(timeState(e,at),'unknown');
  assert.equal(timeState(e,at+DAY),'deadline');
  assert.equal(timeState({...e,startConditionMet:true},at),'active');
  assert.match(timeLabel(e,'start',at),/2026-11-30.*今天.*版本更新后/);
  assert.equal(timeState({...base,endDate:'2026-11-29',endTimePrecision:'day',endTimeConfidence:'official'},at),'ended');
  const today={...base,...start(-DAY/1000),endDate:'2026-11-30',endTimePrecision:'day',endTimeConfidence:'official'};
  assert.equal(timeState(today,at),'unknown');
  assert.deepEqual(listedEvents([today],at),[]);
  assert.deepEqual(schedule([today],at).approximate,[today]);
});
test('future redemption and shop deadlines can be published without asserting that redemption has opened',()=>{
  for (const eventType of ['claim','shop']) {
    const e={...base,eventType,...end(300)};
    assert.equal(timeState(e,at),'deadline');
    assert.deepEqual(schedule([e],at).ending,[e]);
  }
});
test('permanent gameplay stays separate from its expired, related limited reward',()=>{
  const e={...base,...start(-86400),availabilityScope:'permanent'};
  const reward={...base,eventId:'cutoff',...end(-60),eventType:'reward',availabilityScope:'limited_rewards'};
  assert.equal(timeState(e,at),'permanent');
  assert.equal(timeLabel(e,'end',at),'永久开放');
  assert.equal(timeState(reward,at),'ended');
  assert.deepEqual(listedEvents([e,reward],at),[]);
  assert.deepEqual(Object.values(schedule([e,reward],at)).flat(),[]);
});
test('estimated maintenance never proves reopening; an official reopening supersedes the planned end',()=>{
  const e={...base,eventType:'maintenance',...start(-200),...end(-20),endTimeConfidence:'estimated'};
  assert.equal(timeState(e,at),'awaiting_confirmation');
  assert.deepEqual(listedEvents([e],at),[]);
  assert.equal(timeState({...e,...end(3600),actualOpenConfirmed:true},at),'ended');
  assert.equal(stateLabel({...e,actualOpenConfirmed:true},at),'已开服');
});
test('the opening notice expires at the 04:00 Beijing reset without changing the historical status',()=>{
  const reset=Date.parse('2026-12-17T04:00:00+08:00');
  const e={...base,eventType:'maintenance',actualOpenConfirmed:true,openingNoticeUntil:reset};
  assert.equal(openingNoticeVisible(e,reset-1000),true);
  assert.equal(openingNoticeVisible(e,reset),false);
  assert.equal(stateLabel(e,reset),'已开服');
  assert.deepEqual(everyList(e),[]);
  for(const extra of [{actualOpenConfirmed:false},{conflict:true},{cancelled:true},{openingNoticeUntil:null}])
    assert.equal(openingNoticeVisible({...e,...extra},reset-1000),false);
});
test('a version scheduled by date stays eligible on its Beijing launch day until opening is confirmed',()=>{
  const game={id:'zzz'}, eve=Date.parse('2026-12-01T23:59:59+08:00'), midnight=eve+1000;
  const release={...base,gameId:game.id,eventType:'version',milestoneKind:'version_launch',version:'3.4',
    priority:0,startDate:'2026-12-02',startTimePrecision:'day',startTimeConfidence:'official'};
  assert.equal(timeState(release,eve),'upcoming');
  for (const t of [eve,midnight,midnight+DAY-1]) {
    assert.equal(pickFeature([release],[game],t),release);
    assert.deepEqual(rankHighlights([release],[game],t),[release]);
    assert.deepEqual(schedule([release],t).approximate,[release]);
    assert.deepEqual(schedule([release],t).starting,[]);
  }
  assert.equal(stateLabel(release,midnight),'今日上线，具体时间待官方确认');
  const active={...release,eventId:'other',eventType:'version',milestoneKind:null,
    startTimePrecision:'minute',startTime:new Date(eve).toISOString(),
    endTimePrecision:'minute',endTimeConfidence:'official',endTime:new Date(midnight+DAY).toISOString()};
  assert.equal(pickFeature([release,active],[game],midnight),active);
  for(const extra of [{isStale:true},{status:'postponed'},{conflict:true},{startTimeConfidence:'estimated'}])
    assert.equal(pickFeature([{...release,...extra}],[game],midnight),null);
  assert.equal(pickFeature([release],[game],midnight+DAY),null);
  assert.equal(stateLabel(release,midnight+DAY),'待官方确认');
  const precise={...release,startTime:new Date(midnight+3600000).toISOString(),startTimePrecision:'minute'};
  assert.equal(timeState(precise,midnight),'upcoming');
  assert.equal(timeState(precise,midnight+3600000),'awaiting_confirmation');
  const confirmed={...release,actualOpenConfirmed:true};
  assert.equal(stateLabel(confirmed,midnight),'已上线');
  assert.equal(pickFeature([confirmed],[game],midnight),null);
});
test('recent highlights retain multiple distinct events per game, ranked by priority then relevant deadline',()=>{
  const ongoing={...base,...start(-86400*20),...end(86400*2)};
  const other={...ongoing,eventId:'other',...end(86400)};
  const future={...base,eventId:'future',priority:0,...start(86400*5)};
  const filtered=[
    {...base,eventId:'stale',...start(60),isStale:true},
    {...base,eventId:'ordinary',priority:2,...start(60)},
    {...base,eventId:'far',...start(86400*20)},
    {...ongoing,eventId:'long',...end(86400*30)},
    {...base,eventId:'rumour',status:'upcoming'},
    {...base,eventId:'estimated',...start(10),isEstimated:true}
  ];
  assert.deepEqual(rankHighlights([ongoing,...filtered,other,future,other],[game],at).map(e=>e.eventId),['future','other','one']);
  assert.deepEqual(listedEvents([filtered[0],filtered[4],filtered[5]],at),[]);
});

test('an ended preview and an independently expiring code leave current lists at different times',()=>{
  const show={...base,eventType:'livestream',...start(-7200),endedByRule:true};
  const code={...base,eventType:'code',eventId:'gift',code:'云岛迎新年',...start(-3600),...end(120)};
  assert.equal(timeState(show,at),'ended');
  assert.deepEqual(listedEvents([show,code],at),[code]);
  assert.deepEqual(listedEvents([show,code],at+120000),[]);
  assert.deepEqual(listedEvents([{...code,endTime:null},{...code,isStale:true}],at),[]);
  assert.equal(pickFeature([show,code],[game],at+120000),null);
});
