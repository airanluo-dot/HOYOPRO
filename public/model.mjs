export const DAY = 86400000;
export const TYPES = {
  banner: '卡池', activity: '活动', reward: '免费领取', code: '兑换码', web: '网页活动',
  version: '版本更新', maintenance: '停服维护', preload: '预下载', livestream: '前瞻直播',
  cycle: '周期玩法', shop: '商店关闭', claim: '领取截止', test: '测试', launch: '上线',
  development: '开发进度', announcement: '官方公告'
};
export const STATES = {
  active: '进行中', upcoming: '即将开始', ended: '已结束', unknown: '时间待核实',
  scheduled_today: '今日上线，具体时间待官方确认',
  deadline: '截止时间已确认', permanent: '永久开放',
  estimated: '预估', awaiting_confirmation: '待官方确认', cancelled: '已取消',
  postponed: '已延期', conflict: '时间待核实', unverified: '待核实'
};
export const pendingStart = state => state==='upcoming' || state==='scheduled_today';
export function eventTitle(event) {
  const title = event?.title || '';
  return event?.eventType === 'livestream' && event.milestoneKind === 'broadcast_start'
    ? title.replace(/^【转发抽奖】\s*/, '') : title;
}
const beijing = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', hourCycle: 'h23'
});
const CALENDAR = /^\d{4}-\d{2}-\d{2}$/;
const EXACT = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})$/i;
export function epoch(value) {
  if (typeof value !== 'string' || !EXACT.test(value)) return NaN;
  return Date.parse(value);
}
export function formatStamp(value) {
  const stamp = epoch(value);
  return Number.isFinite(stamp) ? beijing.format(stamp).replaceAll('/', '.') : '尚无成功记录';
}
export function beijingDay(now) {
  return new Date(now + 8 * 3600000).toISOString().slice(0, 10);
}
function relativeDate(day, now) {
  const days = Math.round((Date.parse(day) - Date.parse(beijingDay(now))) / DAY);
  if (days === 0) return '今天';
  if (days === 1) return '明天';
  if (days === -1) return '昨天';
  return days > 0 ? days + ' 天后' : -days + ' 天前';
}
function calendarDate(value) {
  if (typeof value !== 'string' || !CALENDAR.test(value)) return null;
  const parsed=Date.parse(value+'T00:00:00Z');
  return Number.isFinite(parsed) && new Date(parsed).toISOString().slice(0,10)===value ? value : null;
}
export function endpoint(e, side) {
  const value=e[side+'Time'], date=e[side+'Date'];
  const precision=e[side+'TimePrecision'] || (date ? 'day' : 'unknown');
  const confidence=e[side+'TimeConfidence'] || 'unknown';
  const condition=e[side+'Condition'] || '';
  const trusted=['official','official_rule'].includes(confidence) && !['conflict','unverified','not_announced'].includes(e[side+'EvidenceState']);
  const exact=['second','minute','hour'].includes(precision) ? epoch(value) : NaN;
  const day=precision==='day' ? calendarDate(date || value) : null;
  const coarse=['range','relative','month','quarter','season','year'].includes(precision);
  const range=coarse ? condition || date || value || e.timeRange || '' : condition;
  return {precision,confidence,trusted,exact,day,range,condition};
}
export function timeLabel(e, side, now) {
  const point=endpoint(e,side);
  if (e.conflict || e.reviewRequired || e.status==='conflict') return '时间存在冲突，待核实';
  if (side==='end' && e.availabilityScope==='permanent') return '永久开放';
  if (side==='end' && e.eventType==='maintenance' && e.actualOpenConfirmed && !e.endTime && !e.endDate) return '官方未公布具体时刻';
  if (point.confidence==='unverified' || e[side+'EvidenceState']==='conflict') return '时间待核实';
  const prefix=point.confidence==='estimated' ? '预估 · ' : point.confidence==='official_rule' ? '按官方规则 · ' : '';
  if (point.trusted || point.confidence==='estimated') {
    const condition=point.condition ? ' · '+point.condition : '';
    if (Number.isFinite(point.exact)) return prefix+formatStamp(e[side+'Time'])+condition;
    if (point.day) return prefix+point.day+'（'+relativeDate(point.day,now)+'）'+condition;
    if (point.range) return prefix+point.range;
  }
  // A verified conditional rule may have no calendar precision or numerical endpoint.
  if (point.condition && (e.endedByRule || e.versionPeriodActive || e[side+'ConditionSourceUrl'])) return point.condition;
  if (point.range) return '原文时间范围 · '+point.range;
  return e[side+'EvidenceState']==='not_announced' ? '时间待官方公布' : '时间尚未核实';
}
export function timeState(e, now) {
  if (e.cancelled || e.status==='cancelled') return 'cancelled';
  if (e.status==='postponed') return 'postponed';
  if (e.conflict || e.reviewRequired || ['conflict','unverified'].includes(e.status)) return 'conflict';
  const start=endpoint(e,'start'), end=endpoint(e,'end'), today=beijingDay(now);
  const permanent=e.availabilityScope==='permanent';
  const versionLaunch=e.eventType==='version' && e.milestoneKind==='version_launch';
  if ((versionLaunch || e.publicLaunch) && e.actualOpenConfirmed===true) return 'ended';
  if (e.eventType==='maintenance' && e.actualOpenConfirmed===true) return 'ended';
  if (!permanent && start.trusted && end.trusted) {
    const first=Number.isFinite(start.exact) ? beijingDay(start.exact) : start.day;
    const last=Number.isFinite(end.exact) ? beijingDay(end.exact) : end.day;
    if (first && last && (first>last || (Number.isFinite(start.exact) && Number.isFinite(end.exact) && start.exact>end.exact))) return 'conflict';
  }
  const endPassed=end.exact<=now || (end.day!==null && end.day<today);
  if (!permanent && ((end.trusted && endPassed) || e.endedByRule===true)) {
    return e.eventType==='maintenance' && !e.actualOpenConfirmed ? 'awaiting_confirmation' : 'ended';
  }
  if (e.status==='ended') return 'ended';
  if (e.eventType==='maintenance' && end.confidence==='estimated' && endPassed) return 'awaiting_confirmation';
  if (e.isEstimated===true || e.status==='estimated') return 'estimated';
  if (start.trusted && (start.exact>now || (start.day && start.day>today))) return 'upcoming';
  if (versionLaunch && start.trusted && start.day===today) return 'scheduled_today';
  if (versionLaunch && start.trusted && (start.exact<=now || (start.day && start.day<today))) return 'awaiting_confirmation';
  if (e.status==='awaiting_confirmation') return 'awaiting_confirmation';
  if (end.trusted && end.day===today && !permanent) return 'unknown';
  const conditionMet=e.startConditionMet===true && start.trusted;
  if (start.trusted && start.day===today && !conditionMet) return 'unknown';
  const pastStart=start.trusted && (start.exact<=now || (start.day && start.day<today));
  const hasStarted=conditionMet || (pastStart && !start.condition);
  if (permanent) return hasStarted ? 'permanent' : 'unknown';
  const endAhead=end.trusted && (end.exact>now || (end.day && end.day>today));
  // Only the collector's same-server opening evidence can advance a relative interval.
  if (!e.isStale && ['reward','activity','web'].includes(e.eventType) && e.startVersion && e.endVersion &&
      start.trusted && end.trusted && start.condition && end.condition &&
      start.precision==='relative' && end.precision==='relative' && e.startConditionSourceUrl &&
      e.server && e.startConditionServer===e.server) {
    if (e.versionPeriodUpcoming===true && !e.versionPeriodActive && e.startConditionMet===false) return 'upcoming';
    if (e.versionPeriodActive===true && !e.versionPeriodUpcoming && conditionMet) return 'active';
  }
  const versionWindow = e.versionPeriodActive===true && e.limitedToVersion && e.endCondition &&
    !e.startVersion && !Number.isFinite(end.exact) && !end.day && end.confidence!=='estimated';
  if ((hasStarted && endAhead) || versionWindow) return 'active';
  if (endAhead) return 'deadline';
  if ([start,end].some(v=>v.confidence==='estimated')) return 'estimated';
  if (hasStarted && (e.requiresConfirmation || ['launch','test','maintenance'].includes(e.eventType))) return 'awaiting_confirmation';
  return 'unknown';
}
export function stateLabel(e, now) {
  const state=timeState(e,now);
  if (e.eventType==='reward' && e.startVersion && e.endVersion && !e.endTime && !e.endDate) {
    if (state==='upcoming') return '预告';
    if (state==='active') return '可领取';
  }
  if (state==='ended' && (e.milestoneKind==='version_launch' || e.publicLaunch) && e.actualOpenConfirmed===true) return '已上线';
  if (state==='ended' && e.eventType==='maintenance' && e.actualOpenConfirmed===true) return '已开服';
  if (state==='deadline' && !['claim','shop'].includes(e.eventType)) return e.startEvidenceState==='not_announced' ? '截止时间已确认，开始时间待官方公布' : '截止时间已确认，开始时间未核实';
  if (state==='unknown') {
    if (e.startEvidenceState==='not_announced' && e.endEvidenceState==='not_announced') return '时间待官方公布';
    if (e.endEvidenceState==='not_announced') return '结束时间待官方公布';
    if (e.startEvidenceState==='not_announced') return '开始时间待官方公布';
    if (e.availabilityScope==='permanent') return '开放时间待核实';
  }
  if (state==='awaiting_confirmation' && e.eventType==='maintenance') return '实际开服待官方确认';
  return STATES[state] || '待核实';
}
export function openingNoticeVisible(e, now) {
  return e.eventType==='maintenance' && e.actualOpenConfirmed===true && e.openingNoticeUntil>now && timeState(e,now)==='ended';
}
export function relevantSide(event, now) {
  const state=timeState(event,now);
  if (pendingStart(state)) return 'start';
  if (state==='active' || state==='deadline') return 'end';
  if (state!=='unknown' && state!=='estimated') return null;
  const today=beijingDay(now);
  for (const side of ['start','end']) {
    const point=endpoint(event,side);
    if (point.day===today || point.confidence==='estimated' || point.range) return side;
  }
  return null;
}
export function listedEvents(events, now) {
  return events.filter(e=>{
    if (e.isStale) return false;
    const state=timeState(e,now);
    return state==='active' || pendingStart(state) || (state==='deadline' && ['claim','shop'].includes(e.eventType));
  });
}
// A published lineup can belong on the game's banner page before it has a confirmed window.
function normalizedVersion(value) {
  return typeof value==='string' && /^\d+(?:\.\d+)+$/.test(value) ? value.replace(/(?:\.0)+$/,'') : '';
}
export function listedBanner(e, game, now) {
  if (e.eventType!=='banner' || e.isStale || [e.startEvidenceState,e.endEvidenceState].includes('conflict')) return false;
  const state=timeState(e,now);
  if (state==='active' || state==='upcoming') return true;
  if (!['deadline','unknown'].includes(state) || !e.sourceUrl) return false;
  const announced=normalizedVersion(e.version);
  const current=game?.id===e.gameId && e.server && e.server===game.versionServer && !game.currentVersionStale && normalizedVersion(game.currentVersion);
  if (announced && current && announced.localeCompare(current,'en',{numeric:true})<0) return false;
  const today=beijingDay(now), start=endpoint(e,'start'), end=endpoint(e,'end');
  if (state==='deadline' || [start,end].some(point=>point.trusted && point.day===today)) return true;
  const roster=[e.upCharacters,e.upEquipment,e.upBangboo,e.availableCharacters,e.availableEquipment,e.availableBangboo,
    e.selectableCharacters,e.selectableEquipment,e.choicePoolItems].some(items=>items?.length);
  if (!roster && !(start.trusted && start.condition)) return false;
  const lowerBound=calendarDate(e.startAfterDate), published=epoch(e.publishedAt);
  return Boolean((announced && current) || (e.bannerAnnounced && lowerBound && lowerBound>=today)
    || (e.bannerFamilyScope==='open_ended' && e.bannerFamilyNote) || (published<=now && beijingDay(published)>=beijingDay(now-14*DAY)));
}
export function bannerGroup(e, game, now, events) {
  const state=timeState(e,now), start=endpoint(e,'start');
  const update=/^(\d+(?:\.\d+)+)版本更新后$/.exec(start.condition);
  const sameServer=game?.id===e.gameId && e.server && e.server===game.versionServer;
  const verified=sameServer && !game.currentVersionStale && game.versionSourceUrl && normalizedVersion(game.currentVersion);
  if (update && e.version && normalizedVersion(e.version)!==normalizedVersion(update[1])) return 'unconfirmed';
  if (state==='active' && !update) return 'open';
  if (state==='active' && update && e.startConditionMet && e.startConditionSourceUrl && game?.id===e.gameId && e.server) {
    const required=normalizedVersion(update[1]);
    if ((e.startConditionServer===e.server && (!verified || verified.localeCompare(required,'en',{numeric:true})<=0)) || verified===required) return 'open';
  }
  if (state==='upcoming' || (e.bannerAnnounced && start.trusted && calendarDate(e.startAfterDate)>beijingDay(now))) return 'announced';
  if (update && start.trusted) {
    if (verified && normalizedVersion(update[1]).localeCompare(verified,'en',{numeric:true})>0) return 'announced';
    // Even an older version snapshot can be accompanied by a fresh, future update for this server.
    if (e.server && events.some(other=>other.gameId===e.gameId && other.server===e.server && other.version===update[1] &&
      (other.eventType==='maintenance' || other.milestoneKind==='version_launch') && !other.isStale && timeState(other,now)==='upcoming')) return 'announced';
  }
  return 'unconfirmed';
}
export function bannerLabel(e, now, group) {
  const state=timeState(e,now), start=endpoint(e,'start');
  const update=/^(\d+(?:\.\d+)+)版本更新后$/.exec(start.condition);
  if (group==='open') return '开放中';
  if (update && start.trusted) return update[1]+' 版本更新后开放';
  if (state==='upcoming') return '预告';
  if (e.bannerFamilyScope==='open_ended' && e.bannerFamilyNote) return '系列长期开放，本期时间待核实';
  if (e.startConditionMet) return '结束时间待核实';
  if (group==='unconfirmed') return '开放状态待核实';
  if (start.trusted && start.condition) return state==='deadline' ? '预告 · '+start.condition : '预告';
  return e.bannerAnnounced ? '预告 · 开放时间待核实' : '开放时间待核实';
}
export function schedule(events, now) {
  const result={ending:[],starting:[],approximate:[],unknown:[]};
  for (const event of events) {
    const state=timeState(event,now);
    if (['ended','cancelled','permanent'].includes(state) || event.availabilityScope==='permanent' && state!=='upcoming') continue;
    if (event.isStale || ['conflict','postponed','awaiting_confirmation'].includes(state)) {
      result.unknown.push(event); continue;
    }
    const side=relevantSide(event,now), point=side && endpoint(event,side);
    if (['active','upcoming','deadline'].includes(state) && point?.trusted && Number.isFinite(point.exact) && point.exact>now) {
      result[side==='start' ? 'starting':'ending'].push(event);
    } else if (state==='estimated' || point?.day || point?.range) {
      result.approximate.push(event);
    } else result.unknown.push(event);
  }
  const stable=(a,b)=>String(a.eventId).localeCompare(String(b.eventId));
  for (const [key,side] of [['starting','start'],['ending','end']]) {
    result[key].sort((a,b)=>endpoint(a,side).exact-endpoint(b,side).exact || stable(a,b));
  }
  const dateKey=e=>{
    const side=relevantSide(e,now);
    return (side && endpoint(e,side).day) || '\uffff';
  };
  result.approximate.sort((a,b)=>dateKey(a).localeCompare(dateKey(b)) || stable(a,b));
  result.unknown.sort(stable);
  return result;
}
export function countdownText(ms) {
  let seconds = Math.max(0, Math.ceil(ms / 1000));
  const days = Math.floor(seconds / 86400);
  seconds %= 86400;
  const two = n => String(n).padStart(2, '0');
  return (days ? days + ' 天 ' : '') + [Math.floor(seconds / 3600), Math.floor(seconds % 3600 / 60), seconds % 60].map(two).join(':');
}
export function rankHighlights(events,games,now) {
  const today=beijingDay(now);
  const gameOrder=new Map(games.map((g,i)=>[g.id,i]));
  const ranked=[];
  const seen=new Set();
  function marker(e,side) {
    const p=endpoint(e,side);
    if (!p.trusted) return null;
    const day=Number.isFinite(p.exact) ? beijingDay(p.exact) : p.day;
    if (!day) return null;
    const offset=Number.isFinite(p.exact) ? (p.exact-now)/DAY : (Date.parse(day)-Date.parse(today))/DAY;
    return {day,exact:p.exact,offset};
  }
  for (const e of events) {
    if (e.isStale || ![0,1].includes(e.priority) || !gameOrder.has(e.gameId) || seen.has(e.eventId)) continue;
    const state=timeState(e,now), start=marker(e,'start'), end=marker(e,'end');
    const upcoming=pendingStart(state) && start && start.offset>=0 && start.offset<=14;
    const ending=(state==='active' || (state==='deadline' && ['claim','shop'].includes(e.eventType))) && end && end.offset>=0 && end.offset<=14;
    const recent=state==='active' && start && start.offset<=0 && start.offset>=-7;
    if (!upcoming && !ending && !recent) continue;
    seen.add(e.eventId);
    ranked.push({e,when:upcoming || !ending ? start : end});
  }
  ranked.sort((a,b)=>a.e.priority-b.e.priority || a.when.day.localeCompare(b.when.day) ||
    (Number.isFinite(a.when.exact) && Number.isFinite(b.when.exact) ? a.when.exact-b.when.exact : Number.isFinite(b.when.exact)-Number.isFinite(a.when.exact)) ||
    gameOrder.get(a.e.gameId)-gameOrder.get(b.e.gameId) || String(a.e.eventId).localeCompare(String(b.e.eventId)));
  return ranked.map(item=>item.e);
}
export function pickFeature(events, games, now, hasArtwork, {prioritizeBroadcasts = false} = {}) {
  const candidates = events.filter(e => {
    const state=timeState(e,now);
    if (e.isStale || !Number.isFinite(e.priority) || e.priority > 1 || !(state==='active' || pendingStart(state))) return false;
    const s = endpoint(e, 'start'), end = endpoint(e, 'end');
    const nowDay = Date.parse(beijingDay(now));
    const startAt = Number.isFinite(s.exact) ? s.exact : s.day ? Date.parse(s.day) - nowDay + now : NaN;
    if (pendingStart(state)) return s.trusted && startAt <= now + 14 * DAY;
    return (end.trusted && (end.exact > now || end.day >= beijingDay(now))) ||
      (s.trusted && startAt >= now - 7 * DAY);
  });
  const priorityTime = e => {
    const v = endpoint(e, timeState(e,now) === 'active' ? 'end' : 'start');
    return Number.isFinite(v.exact) ? v.exact : Infinity;
  };
  const index = id => games.findIndex(g => g.id === id);
  const illustrated = new Set(hasArtwork ? candidates.filter(hasArtwork) : []);
  const upcomingBroadcasts = new Set(prioritizeBroadcasts ? candidates.filter(e => {
    if (e.eventType !== 'livestream') return false;
    const start = endpoint(e,'start');
    return start.trusted && start.exact > now;
  }) : []);
  return candidates.sort((a,b) => a.priority-b.priority ||
    Number(upcomingBroadcasts.has(b))-Number(upcomingBroadcasts.has(a)) ||
    Number(timeState(a,now) !== 'active')-Number(timeState(b,now) !== 'active') ||
    Number(illustrated.has(b))-Number(illustrated.has(a)) ||
    priorityTime(a)-priorityTime(b) ||
    index(a.gameId)-index(b.gameId) || String(a.eventId).localeCompare(String(b.eventId)))[0] || null;
}
export function isStale(iso, now, hours = 3) {
  return !Number.isFinite(epoch(iso)) || now - epoch(iso) > hours * 3600000;
}
