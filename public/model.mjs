export const DAY = 86400000;
export const TYPES = {
  banner: '卡池', activity: '活动', reward: '免费领取', code: '兑换码', web: '网页活动',
  version: '版本更新', maintenance: '停服维护', preload: '预下载', livestream: '前瞻直播',
  cycle: '周期玩法', shop: '商店关闭', claim: '领取截止', test: '测试', launch: '上线',
  development: '开发进度', announcement: '官方公告'
};
export const STATES = {
  active: '进行中', upcoming: '即将开始', ended: '已结束', unknown: '时间待官方公布',
  estimated: '预估', awaiting_confirmation: '待官方确认', cancelled: '已取消',
  postponed: '已延期', conflict: '时间待核实', unverified: '待核实'
};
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
export function endpoint(e, side) {
  const precision = e[side + 'TimePrecision'] || 'unknown';
  const confidence = e[side + 'TimeConfidence'] || 'unknown';
  const value = e[side + 'Time'];
  const date = e[side + 'Date'];
  const trusted = ['official', 'official_rule'].includes(confidence);
  const exact = ['second', 'minute', 'hour'].includes(precision) ? epoch(value) : NaN;
  const day = precision === 'day' && CALENDAR.test(date || value || '') ? date || value : null;
  const supplied = ['range','relative','month','quarter','season','year'].includes(precision)
    ? e[side + 'Condition'] || e.timeRange : null;
  const range = typeof date === 'string' ? date : typeof value === 'string' ? value : typeof supplied === 'string' ? supplied : '';
  return { precision, confidence, trusted, exact, day, range };
}
export function timeLabel(e, side, now) {
  const v = endpoint(e, side);
  if (v.confidence === 'unverified') return '时间待核实';
  const prefix = v.confidence === 'estimated' ? '预估 · ' : v.confidence === 'official_rule' ? '按官方规则 · ' : '';
  if (Number.isFinite(v.exact)) return prefix + formatStamp(e[side + 'Time']);
  if (v.day) return prefix + v.day + '（' + relativeDate(v.day, now) + '）';
  if (v.range && ['relative','range','month','quarter','season','year'].includes(v.precision)) return prefix + v.range;
  return '时间待官方公布';
}
export function timeState(e, now) {
  if (['conflict','unverified','cancelled','postponed'].includes(e.status)) return e.status;
  const start = endpoint(e, 'start'), end = endpoint(e, 'end');
  const today = beijingDay(now);
  if (end.trusted && (end.exact <= now || (end.day && end.day < today))) {
    return e.requiresConfirmation || e.status === 'awaiting_confirmation' || (e.eventType === 'maintenance' && !e.actualOpenConfirmed) ? 'awaiting_confirmation' : 'ended';
  }
  if (start.trusted && (start.exact > now || (start.day && start.day > today))) return 'upcoming';
  if (e.status === 'awaiting_confirmation') return e.status;
  if (e.status === 'ended') return 'ended';
  if ([start,end].some(v => v.confidence === 'estimated')) return 'estimated';
  if ((start.trusted && start.day === today) || (end.trusted && end.day === today)) return 'unknown';
  if (e.startConditionMet && end.trusted && (end.exact > now || end.day > today)) return 'active';
  if (start.trusted && (start.exact <= now || (start.day && start.day < today))) {
    if (end.trusted && (end.exact > now || (end.day && end.day >= today))) return 'active';
    if (e.requiresConfirmation || ['launch','test','maintenance'].includes(e.eventType)) return 'awaiting_confirmation';
    if (e.status === 'active') return 'active';
    return 'unknown';
  }
  if (e.status === 'active' && (end.exact > now || (end.day && end.day >= today))) return 'active';
  return ['active','upcoming'].includes(e.status) ? e.status : 'unknown';
}
export function relevantSide(event, now) {
  const state = timeState(event,now);
  if (state === 'upcoming') return 'start';
  if (state === 'active') return 'end';
  if (state === 'unknown' && ['claim','shop'].includes(event.eventType) && endpoint(event,'end').trusted) return 'end';
  if (state === 'unknown' || state === 'estimated') {
    const today = beijingDay(now);
    for (const side of ['start','end']) {
      const point = endpoint(event,side);
      if (point.day === today || point.confidence === 'estimated' || (point.range && ['month','quarter','year','season','range','relative'].includes(point.precision))) return side;
    }
  }
  return null;
}
export function schedule(events, now) {
  const result = { ending: [], starting: [], approximate: [], unknown: [] };
  const sortKey = (event, side) => {
    const value = endpoint(event, side);
    return Number.isFinite(value.exact) ? value.exact : Infinity;
  };
  for (const event of events) {
    const state = timeState(event, now);
    if (['ended','cancelled'].includes(state)) continue;
    const side = relevantSide(event,now);
    const point = side && endpoint(event, side);
    if (point && point.trusted && Number.isFinite(point.exact) && point.exact > now) {
      result[side === 'start' ? 'starting' : 'ending'].push(event);
    } else if (state === 'estimated' || (point && (point.day || point.range))) {
      result.approximate.push(event);
    } else {
      result.unknown.push(event);
    }
  }
  const stable = (a, b) => String(a.eventId).localeCompare(String(b.eventId));
  for (const [key, side] of [['starting','start'], ['ending','end']]) {
    result[key].sort((a,b) => sortKey(a,side) - sortKey(b,side) || stable(a,b));
  }
  result.approximate.sort((a,b) => {
    const key = e => endpoint(e,timeState(e,now) === 'active' ? 'end' : 'start').day || '\uffff';
    return key(a).localeCompare(key(b)) || stable(a,b);
  });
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
export function pickFeature(events, games, now) {
  const candidates = events.filter(e => {
    if (e.isStale || e.priority > 1 || !['active','upcoming'].includes(timeState(e,now))) return false;
    const s = endpoint(e, 'start'), end = endpoint(e, 'end');
    const nowDay = Date.parse(beijingDay(now));
    const startAt = Number.isFinite(s.exact) ? s.exact : s.day ? Date.parse(s.day) - nowDay + now : NaN;
    if (timeState(e,now) === 'upcoming') return s.trusted && startAt <= now + 14 * DAY;
    return (end.trusted && (end.exact > now || end.day >= beijingDay(now))) ||
      (s.trusted && startAt >= now - 7 * DAY);
  });
  const priorityTime = e => {
    const v = endpoint(e, timeState(e,now) === 'active' ? 'end' : 'start');
    return Number.isFinite(v.exact) ? v.exact : Infinity;
  };
  const index = id => games.findIndex(g => g.id === id);
  return candidates.sort((a,b) => a.priority-b.priority ||
    Number(timeState(a,now) !== 'active')-Number(timeState(b,now) !== 'active') ||
    priorityTime(a)-priorityTime(b) ||
    index(a.gameId)-index(b.gameId) || String(a.eventId).localeCompare(String(b.eventId)))[0] || null;
}
export function isStale(iso, now, hours = 3) {
  return !Number.isFinite(epoch(iso)) || now - epoch(iso) > hours * 3600000;
}
