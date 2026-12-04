import test from 'node:test';
import assert from 'node:assert/strict';
import { countdownText, timeLabel, timeState, schedule, pickFeature, isStale, beijingDay } from '../public/model.mjs';

const clock = Date.parse('2030-01-02T10:00:00+08:00');
const g1={id:'game-a'},g2={id:'game-b'};
const record = {
  gameId:g1.id,eventId:'a',eventType:'banner',priority:1,status:'upcoming',
  startTime:'2030-01-02T10:00:05+08:00',endTime:'2030-01-02T10:01:00+08:00',
  startTimePrecision:'second',endTimePrecision:'second',startTimeConfidence:'official',endTimeConfidence:'official'
};
test('exact rule crosses start and end boundaries without a new snapshot',()=>{
  assert.equal(timeState(record,clock),'upcoming');
  assert.equal(timeState(record,clock+5000),'active');
  assert.equal(timeState(record,clock+60000),'ended');
  assert.equal(countdownText(90061000),'1 天 01:01:01');
  assert.equal(countdownText(-1),'00:00:00');
});
test('date-only events use Shanghai calendar and retain ambiguity on the named day',()=>{
  const date={...record,eventType:'launch',startTime:null,endTime:null,startDate:'2030-01-03',startTimePrecision:'day',endTimePrecision:'unknown'};
  assert.equal(timeState(date,clock),'upcoming');
  assert.match(timeLabel(date,'start',clock),/明天/);
  assert.equal(beijingDay(Date.parse('2030-01-02T16:01:00Z')),'2030-01-03');
  assert.equal(timeState(date,Date.parse('2030-01-02T16:01:00Z')),'unknown');
  assert.deepEqual(schedule([date],clock).approximate,[date]);
});
test('planned reopening remains pending until independently confirmed',()=>{
  const maintenance={...record,eventType:'maintenance'};
  assert.equal(timeState(maintenance,clock+65000),'awaiting_confirmation');
  assert.equal(timeState({...maintenance,actualOpenConfirmed:true},clock+65000),'ended');
});
test('relative, approximate and conflict records retain their evidence and never enter precise ordering',()=>{
  const estimate={...record,status:'unknown',startTime:null,endTime:null,startTimePrecision:'range',startTimeConfidence:'estimated',timeRange:'2030 年春季'};
  assert.match(timeLabel(estimate,'start',clock),/预估.*春季/);
  const conditional={...record,startTime:null,startTimePrecision:'relative',startCondition:'维护结束后',startConditionMet:true};
  assert.match(timeLabel(conditional,'start',clock),/维护结束后/);
  assert.equal(timeState(conditional,clock),'active');
  const conflict={...record,status:'conflict'};
  const agenda=schedule([estimate,conflict],clock);
  assert.deepEqual(agenda.starting,[]);
  assert.deepEqual(agenda.approximate,[estimate]);
  assert.deepEqual(agenda.unknown,[conflict]);
});
test('shop and claim deadlines are sorted even without an asserted opening time',()=>{
  const deadline={...record,eventType:'claim',status:'unknown',startTime:null,startTimePrecision:'unknown'};
  assert.deepEqual(schedule([deadline],clock).ending,[deadline]);
});
test('simultaneous banners retain independent IDs and resolve chronological ties stably',()=>{
  const b={...record,eventId:'b',gameId:g2.id};
  const later={...record,eventId:'c',startTime:'2030-01-02T10:00:06+08:00'};
  const agenda=schedule([b,later,record],clock);
  assert.deepEqual(agenda.starting.map(e=>e.eventId),['a','b','c']);
  assert.deepEqual(schedule([b,later,record],clock+70000).ending,[]);
});
test('feature selection uses priority, recency, registry order and rejects stale events',()=>{
  const major={...record,eventId:'b',gameId:g2.id,eventType:'launch',priority:0};
  assert.equal(pickFeature([record,major],[g1,g2],clock).eventId,'b');
  assert.equal(pickFeature([record,{...major,isStale:true}],[g1,g2],clock).eventId,'a');
  assert.equal(pickFeature([{...major,status:'cancelled'}],[g1,g2],clock),null);
  assert.equal(pickFeature([major],[g1,g2],clock+65000),null);
  assert.equal(isStale('2029-12-31T00:00:00Z',clock),true);
});

test('homepage art breaks ties within the same priority and activity state',()=>{
  const later={...record,eventId:'b',gameId:g2.id,startTime:'2030-01-02T10:00:10+08:00'};
  const art=e=>e.eventId==='b';
  const pick=(a,b,image)=>pickFeature([a,b],[g1,g2],clock,image);
  assert.equal(pick(record,later,art),later);
  assert.equal(pick(record,later,()=>false),record);
  assert.equal(pick(record,later,()=>true),record);
  assert.equal(pick({...record,priority:0},later,art).eventId,'a');
  assert.equal(pick({...record,startTime:'2030-01-02T09:00:00+08:00'},later,art).eventId,'a');
  assert.equal(pick(record,{...later,isStale:true},art),record);
});
