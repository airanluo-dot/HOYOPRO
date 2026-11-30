import { TYPES, STATES, DAY, epoch, formatStamp, beijingDay, endpoint, timeLabel, timeState,
  schedule, countdownText, relevantSide, pickFeature, isStale } from './model.mjs';

const $ = id => document.getElementById(id);
const main = $('main'), panel = $('panel');
const selected = new URLSearchParams(location.search).get('game');
const data = { overview: null, detail: null, assets: {}, eventImages: {}, status: null, workflowUrl: '', partialAgenda: false };
const ui = { schedule: 'ending', gameFilter: '', more: new Set(), dialog: null };
let loading = false, clockOffset = 0, boundary = Infinity, ticker = null, lastChecked = 0;
let eventById = new Map(), gameById = new Map(), failedImages = new Set(), noticeTimer;
const now = () => Date.now() + clockOffset;
const gameLink = (id, hash = '') => '?game=' + encodeURIComponent(id) + (hash ? '#' + encodeURIComponent(hash) : '');
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const pictureHosts = ['mihoyo.com','miyoushe.com','hoyoverse.com','hoyolab.com','hoyoverse.cn','yuanshen.com','benghuai.com','hoyocdn.com','hyvstatic.com','bh3.com','biligame.com','hdslb.com','biliimg.com','b23.tv','akamaized.net'];
function https(value) {
  try { const u = new URL(value); return u.protocol === 'https:' && !u.username && !u.password ? u.href : ''; } catch { return ''; }
}
function picture(value) {
  if (!value || failedImages.has(value)) return '';
  if (/^(?:\.\/)?assets\/(?:events\/)?[A-Za-z0-9_-]+(?:-small)?\.(?:webp|avif|jpe?g|png)$/i.test(value)) return value;
  const safe = https(value);
  if (!safe) return '';
  const host = new URL(safe).hostname;
  return pictureHosts.some(h => h === host || host.endsWith('.' + h)) ? safe : '';
}
function external(url, label, className = 'text-link') {
  const href = https(url);
  return href ? '<a class="' + className + '" href="' + esc(href) + '" target="_blank" rel="noopener noreferrer">' + esc(label) + icon('external') + '</a>' : '';
}
function icon(type) {
  const paths = {right:'<path d="m9 5 7 7-7 7"/>',external:'<path d="M7 17 17 7M8 7h9v9"/>',
    close:'<path d="m6 6 12 12M18 6 6 18"/>',
    reload:'<path d="M20 10a8 8 0 1 0-1.4 7M20 4v6h-6"/>',arrow:'<path d="M4 12h15m-6-6 6 6-6 6"/>',up:'<path d="m6 14 6-6 6 6"/>' };
  return '<svg class="icon" viewBox="0 0 24 24" fill="none" aria-hidden="true" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">' + paths[type] + '</svg>';
}
function sourceImg(url, alt, className, eager = false) {
  const src = picture(url);
  const entry = Object.values(data.assets).find(asset => asset.src === src) || Object.values(data.eventImages).find(asset => asset.src === src);
  const small = picture(entry?.small);
  const responsive = small ? 'srcset="' + esc(small) + ' 640w, ' + esc(src) + ' 1600w" sizes="' + (className === 'tile-img' ? '(max-width: 734px) 100vw, 50vw' : '100vw') + '" ' : '';
  return src ? '<img class="' + className + '" src="' + esc(src) + '" alt="' + esc(alt || '') + '" ' +
    responsive + (eager ? 'fetchpriority="high"' : 'loading="lazy"') + ' decoding="async" referrerpolicy="no-referrer">' : '';
}
function gameArt(g) { return picture(data.assets[g?.id]?.src || g?.heroImage); }
function eventArt(e) { return (e?.assets || []).map(a => picture(data.eventImages[a.url]?.src) || picture(a.url)).find(Boolean) || ''; }
function items(value) { return Array.isArray(value) ? value : []; }
function typeName(e) { return TYPES[e.eventType] || '官方进度'; }
function gameEvents(g) { return items(g?.events); }
function gameSources() { return items(data.detail?.sources); }
function canOperate(g) { return ['正式运营','live','released','operating'].includes(g.lifecycle); }
function lifecycle(g) {
  return ({live:'正式运营',released:'正式运营',operating:'正式运营',unknown:'状态待核实',announced:'已公开',development:'开发中'})[g.lifecycle] || g.lifecycle || '状态待核实';
}
function version(g) {
  return [g.currentVersion && String(g.currentVersion).replace(/^v/i,'') + ' 版本',g.currentVersionName].filter(Boolean).join(' · ');
}
function recordId(e) { return e.eventId || e.id; }
function itemButton(e, text, cls='record-link') {
  return '<button type="button" class="' + cls + '" data-event="' + esc(recordId(e)) + '">' + esc(text || e.title) + '</button>';
}
function toast(message) {
  const el = $('notice');
  el.hidden = false; el.textContent = message;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => { el.hidden = true; }, 4200);
}
async function readJson(path, refresh = false, calibrate = false) {
  const start = Date.now();
  const res = await fetch(path, { cache: refresh ? 'no-store' : 'no-cache', signal: AbortSignal.timeout(20000) });
  if (!res.ok) throw new Error('HTTP ' + res.status);
  if (calibrate) {
    const date = Date.parse(res.headers.get('Date'));
    const age = Number(res.headers.get('Age') || 0);
    if (Number.isFinite(date) && Number.isFinite(age) && age >= 0 && Date.now() - start < 5000) {
      clockOffset = date + age * 1000 + (Date.now() - start) / 2 - Date.now();
    }
  }
  return res.json();
}
function sameSnapshot(a,b) { return a?.snapshotId && b?.snapshotId && a.snapshotId === b.snapshotId; }
async function archivedShard(overview, stablePath) {
  if (!/^[a-f0-9]{24}$/.test(overview?.snapshotId) || !stablePath.startsWith('./data/v1/')) return null;
  const path = stablePath.replace('./data/v1/', './data/releases/' + overview.snapshotId + '/');
  return readJson(path).catch(() => null);
}
async function load(refresh = false) {
  if (loading) return;
  loading = true;
  document.querySelectorAll('[data-refresh]').forEach(b => { b.disabled = true; b.textContent = '正在获取…'; });
  try {
    const detailURL = selected ? './data/v1/games/' + encodeURIComponent(selected) + '/index.json' : null;
    let [overview, detail, catalogue, assets, eventImages, deploy] = await Promise.all([
      readJson('./data/v1/overview.json', refresh, true),
      detailURL && /^[\w-]+$/.test(selected) ? readJson(detailURL, refresh).catch(() => null) : null,
      selected ? null : readJson('./data/v1/events.json',refresh).catch(() => null),
      data.overview ? data.assets : readJson('./assets/games.json').catch(() => ({})),
      readJson('./assets/events.json',refresh).catch(() => ({})),
      data.overview ? { workflowUrl: data.workflowUrl } : readJson('./deployment.json').catch(() => ({}))
    ]);
    if (overview.schemaVersion !== 1 || !Array.isArray(overview.games) || !overview.games.length) throw new Error('invalid snapshot');
    const known = selected && overview.games.some(g => g.id === selected);
    if ((known && !sameSnapshot(overview,detail)) || (!selected && !sameSnapshot(overview,catalogue))) {
      const shardURL = selected ? detailURL : './data/v1/events.json';
      const archived = await archivedShard(overview,shardURL);
      const pair = sameSnapshot(overview,archived) ? [overview,archived] : await Promise.all([readJson('./data/v1/overview.json',true),readJson(shardURL,true).catch(() => null)]);
      if (sameSnapshot(...pair)) {
        overview = pair[0];
        if (selected) detail = pair[1]; else catalogue = pair[1];
      } else if (selected || (data.overview && !data.partialAgenda)) {
        throw new Error('snapshot changed');
      } else {
        catalogue = null;
      }
    }
    const first = !data.overview;
    const partialAgenda = !selected && !catalogue;
    const changed = first || !sameSnapshot(data.overview,overview) || data.partialAgenda !== partialAgenda ||
      JSON.stringify(data.eventImages) !== JSON.stringify(eventImages);
    Object.assign(data,{ overview,detail,assets,eventImages,workflowUrl:deploy.workflowUrl || '',partialAgenda });
    if (changed) data.status = null;
    gameById = new Map(overview.games.map(g => [g.id,g]));
    const events = [...overview.games.flatMap(gameEvents), ...items(overview.featured), ...items(catalogue?.events), ...items(detail?.events)];
    eventById = new Map(events.filter(e => e?.eventId).map(e => [e.eventId,e]));
    if (changed) render();
    if (first && location.hash) requestAnimationFrame(() => {
      try { $(decodeURIComponent(location.hash.slice(1)))?.scrollIntoView(); } catch { /* invalid fragment */ }
    });
    if (refresh) toast(partialAgenda ? '已获取首页摘要，完整日程暂时无法读取。' : '已获取最新发布的数据' + (overview.health === 'partial' ? '，部分来源待恢复。' : '。'));
  } catch {
    if (!data.overview) main.innerHTML = '<section class="boot"><h1>暂时无法读取进度</h1><p>请检查网络连接后重新获取数据。</p><button class="button primary" data-refresh>重新获取数据</button></section>';
    else if (refresh) toast('获取失败，保留上次读取的数据。');
  } finally {
    loading = false; lastChecked = Date.now();
    document.querySelectorAll('[data-refresh]').forEach(b => { b.disabled = false; b.innerHTML = icon('reload') + '获取最新已发布数据'; });
  }
}
function renderNav() {
  $('global-nav').innerHTML = data.overview.games.map(g => '<a href="' + gameLink(g.id) + '"' + (g.id === selected ? ' aria-current="page"' : '') + '>' + esc(g.name) + '</a>').join('');
}
function hero(g,feature,detail=false,secondary=false) {
  const eventImage = feature && eventArt(feature);
  const art = eventImage || gameArt(g);
  const isPoster = Boolean(eventImage || data.assets[g.id]?.hasText || (feature && art));
  const separateArt = Boolean(feature && !eventImage && art);
  const heading = g.name;
  let summary = feature?.title || version(g) || (canOperate(g) ? '卡池、活动与版本日程' : '开发进度与官方日程');
  let timing = feature ? eventTiming(feature) : '';
  if (feature?.eventType === 'launch' && feature.startDate && timeState(feature,now()) === 'upcoming') {
    const [year,month,day] = feature.startDate.split('-');
    const date = (year === beijingDay(now()).slice(0,4) ? '' : year + ' 年 ') + Number(month) + ' 月 ' + Number(day) + ' 日';
    const action = /公测/.test(feature.title) ? '开启公测' : '上线';
    summary = date + action;
    const distance = Math.round((Date.parse(feature.startDate)-Date.parse(beijingDay(now())))/DAY);
    timing = distance === 1 ? '明天' : distance + ' 天后';
  }
  const primary = detail ? (canOperate(g) ? '#progress' : '#milestones') : gameLink(g.id);
  const action = detail ? '查看最新进度' : '查看游戏进度';
  const next = detail ? '#announcements' : '#schedule';
  const alt = detail ? '官方公告' : '跨游戏日程';
  const ctas = '<div class="actions"><a class="button primary" href="' + primary + '">' + action + '</a><a class="button outline" href="' + next + '">' + alt + '</a></div>';
  const summaryEl = feature ? itemButton(feature,summary,'hero-record') : esc(summary);
  const image = art && sourceImg(art,eventImage ? feature.title : g.name + '官方视觉图','hero-img',!secondary);
  const label = secondary ? 'secondary-title' : 'hero-title';
  const tag = secondary ? 'h2' : 'h1';
  return '<section class="hero ' + (art ? 'with-art' : 'text-hero') + (isPoster ? ' poster-hero' : '') + (detail ? ' detail-hero' : '') +
    (secondary ? ' secondary-feature' : '') + '" data-game-art="' + esc(g.id) + '" aria-labelledby="' + label + '">' +
    (art ? '<figure class="hero-media">' + image + (separateArt ? '<figcaption>图为' + esc(g.name) + '官方主视觉</figcaption>' : '') + '</figure>' : '') +
    '<div class="hero-copy"><' + tag + ' id="' + label + '">' + esc(heading) + '</' + tag + '><p>' + summaryEl + '</p>' +
    (timing ? '<div class="feature-time">' + timing + '</div>' : '') + ctas + '</div></section>';
}

function statusLabel(g) {
  if (!g?.lastVerifiedAt) return '来源待核实';
  if (isStale(g.lastVerifiedAt,now()) || g.health === 'error') return '数据可能过期';
  if (g.health === 'partial') return '部分来源待恢复';
  return '';
}
function eventTiming(e) {
  const s = timeState(e,now());
  const side = relevantSide(e,now());
  if (!side) return '<span class="timing">' + esc(STATES[s] || s) + '</span>';
  const p = endpoint(e,side);
  const verb = side === 'end' ? '结束' : '开始';
  if (p.trusted && Number.isFinite(p.exact) && p.exact > now()) {
    return '<span class="timing" title="' + esc(timeLabel(e,side,now())) + '">距' + verb + ' <span class="digits" data-until="' + p.exact + '">' + countdownText(p.exact-now()) + '</span></span>';
  }
  return '<span class="timing">' + esc(timeLabel(e,side,now())) + (p.day || p.range ? ' ' + verb : '') + '</span>';
}
function names(list) { return items(list).map(x => typeof x === 'string' ? x : [x.rarity ? x.rarity + '★' : '', x.name].filter(Boolean).join(' ')).filter(Boolean).join('、'); }
function gameTile(g) {
  const events = [...eventById.values()].filter(e => e.gameId === g.id);
  const feature = pickFeature(events,[g],now());
  const news = g.latestAnnouncement;
  const message = feature ? itemButton(feature,feature.title,'tile-story') :
    news ? external(news.sourceUrl,news.title,'tile-story') : '<span class="tile-story">官方进度待核实</span>';
  const art = gameArt(g);
  const meta = [version(g) || lifecycle(g),statusLabel(g)].filter(Boolean).join(' · ');
  return '<article class="game-tile' + (art ? ' art-tile' : '') + '">' +
    '<div class="tile-content"><h3><a href="' + gameLink(g.id) + '">' + esc(g.name) + '</a></h3><p class="tile-meta">' + esc(meta) + '</p>' +
    '<div class="tile-story-wrap">' + message + '</div>' +
    (feature ? '<p class="tile-timing">' + eventTiming(feature) + '</p>' : '') +
    '<div class="tile-actions"><a class="button primary" href="' + gameLink(g.id) + '">查看进度</a><a class="text-link" href="' + gameLink(g.id,'announcements') + '">官方公告' + icon('right') + '</a></div></div>' +
    (art ? '<a class="tile-art" href="' + gameLink(g.id) + '" aria-label="' + esc(g.name) + '游戏进度">' + sourceImg(art,'','tile-img') + '</a>' : '') + '</article>';
}
function sectionHead(title,tail='') {
  return '<div class="section-head"><h2>' + esc(title) + '</h2>' + tail + '</div>';
}
function allGames() {
  return '<section class="shelf" id="games"><div class="wrap">' + sectionHead('全部游戏') +
    '</div><div class="tile-grid">' + data.overview.games.map(gameTile).join('') + '</div></section>';
}
function scheduleRow(e) {
  const g = gameById.get(e.gameId);
  const up = [names(e.upCharacters),names(e.upEquipment)].filter(Boolean).join(' / ');
  const side = relevantSide(e,now());
  const point = side && endpoint(e,side);
  const absolute = point?.trusted && Number.isFinite(point.exact) ? '<span class="entry-date">' + esc(formatStamp(e[side+'Time'])) + (side === 'end' ? ' 截止':' 开始') + '</span>' : '';
  return '<li class="entry"><div class="entry-main"><div class="meta">' + esc([g?.name,typeName(e),e.isStale ? '数据可能过期':''].filter(Boolean).join(' / ')) + '</div>' +
    itemButton(e) + (up ? '<p class="up-list">UP · ' + esc(up) + '</p>' : '') + '</div><div class="entry-time">' + absolute + eventTiming(e) + '</div></li>';
}
function paginate(rows,key,template,empty='暂无已核实的相关事项。',limit=6) {
  if (!rows.length) return '<p class="empty">' + esc(empty) + '</p>';
  const expanded = ui.more.has(key);
  return '<ul class="entries">' + (expanded ? rows : rows.slice(0,limit)).map(template).join('') + '</ul>' +
    (rows.length > limit ? '<button type="button" class="text-link more" data-more="' + esc(key) + '" aria-expanded="' + expanded + '">' + (expanded ? '收起' : '显示全部 ' + rows.length + ' 项') + icon(expanded ? 'up':'right') + '</button>' : '');
}
function scheduleArea() {
  const recent = now() - 30*DAY;
  const events = [...eventById.values()].filter(e => (!ui.gameFilter || e.gameId === ui.gameFilter) &&
    (timeState(e,now()) !== 'unknown' || relevantSide(e,now()) || !e.publishedAt || epoch(e.publishedAt) >= recent));
  const lists = schedule(events,now());
  const tabNames = {ending:'即将结束',starting:'即将开始',approximate:'日期与预估',unknown:'待确认'};
  const tabs = Object.entries(tabNames).map(([key,label]) => '<button class="tab" type="button" data-tab="' + key + '" aria-pressed="' + (key===ui.schedule) + '">' + label + '</button>').join('');
  const filter = '<label class="filter"><span class="sr">筛选游戏</span><select id="game-filter"><option value="">全部游戏</option>' +
    data.overview.games.map(g => '<option value="' + esc(g.id) + '"' + (ui.gameFilter === g.id ? ' selected':'') + '>' + esc(g.name) + '</option>').join('') + '</select></label>';
  const list = lists[ui.schedule];
  const side = ui.schedule === 'starting' ? 'start' : ui.schedule === 'ending' ? 'end' : null;
  const dateOnly = side ? lists.approximate.filter(e => relevantSide(e,now()) === side && endpoint(e,side).trusted && endpoint(e,side).day) : [];
  const note = {ending:'按结束时刻排列，时间为北京时间。',starting:'按开始时刻排列，时间为北京时间。',approximate:'保留官方公布的时间精度，推算时间单独标注。',unknown:'事项的时间或实际状态仍需官方确认。'}[ui.schedule];
  return '<section class="band" id="schedule"><div class="wrap">' + sectionHead('跨游戏日程',filter) +
    '<div class="tabbar" aria-label="日程分类">' + tabs + '</div><p class="caption">' + note + (data.partialAgenda ? ' 完整日程暂时无法读取，当前仅显示首页摘要。' : '') + '</p>' +
    (list.length || !dateOnly.length ? paginate(list,'agenda-' + ui.schedule + '-' + ui.gameFilter,scheduleRow, '暂无' + tabNames[ui.schedule] + '的已核实事项。') : '') +
    (dateOnly.length ? '<h3 class="precision-head">仅公布日期</h3>' + paginate(dateOnly,'agenda-day-' + ui.schedule + ui.gameFilter,scheduleRow) : '') + '</div></section>';
}
function home() {
  const games = data.overview.games;
  const input = [...eventById.values()].filter(e => !statusLabel(gameById.get(e.gameId)).includes('过期'));
  const feature = pickFeature(input,games,now());
  const game = gameById.get(feature?.gameId) || games[0];
  const next = pickFeature(input.filter(e => e.gameId !== game.id),games,now());
  const second = next && gameById.has(next.gameId) ? hero(gameById.get(next.gameId),next,false,true) : '';
  return hero(game,feature) + second + allGames() + scheduleArea();
}
function announcementRow(a) {
  return '<li class="entry"><div class="entry-main"><div class="meta">' + esc(TYPES[a.eventType] || '官方公告') + ' · ' + esc(a.publishedAt ? formatStamp(a.publishedAt) : '发布时间待核实') + (a.isStale ? ' · 数据可能过期' : '') + '</div>' +
    external(a.sourceUrl,a.title,'news-link') + (a.description && a.description !== a.title ? '<p class="excerpt">' + esc(a.description) + '</p>' : '') + '</div></li>';
}
function detailsPage() {
  const detail = data.detail;
  if (!gameById.has(selected) || !detail) return '<section class="boot"><h1>找不到这款游戏</h1><a class="button primary" href="./">返回首页</a></section>';
  const g = { ...gameById.get(selected), ...detail.game }, events = items(detail.events);
  const ongoing = events.filter(e => !['ended','cancelled'].includes(timeState(e,now())));
  const scheduleGroups = schedule(ongoing,now());
  const future = [...scheduleGroups.starting, ...scheduleGroups.approximate.filter(e => timeState(e,now()) !== 'active')];
  const feature = !statusLabel(g).includes('过期') && pickFeature(ongoing,[g],now());
  const live = canOperate(g);
  const byType = types => ongoing.filter(e => types.includes(e.eventType));
  const sections = live ? [
    ['banners','卡池',byType(['banner'])],
    ['activities','活动与免费领取',byType(['activity','reward','web','shop','claim','code'])],
    ['upcoming','未来日程',future],
    ['cycles','周期玩法',byType(['cycle'])],
    ['other','版本与其他进度',byType(['version','maintenance','preload','livestream','development','test','launch'])]
  ] : [['milestones','开发与测试进度',ongoing], ['upcoming','未来日程',future]];
  const declarations = Array.isArray(g.supportedTypes) ? g.supportedTypes : null;
  const visible = sections.filter(([id,,rows]) => rows.length || (live && id !== 'other' && !(id === 'banners' && declarations && !declarations.includes('banner'))) || (!live && id === 'milestones'));
  const nav = [...visible.map(([id,title]) => [id,title]),['announcements','官方公告']];
  const navMarkup = '<nav class="local-nav" aria-label="详情页分区"><div class="wrap"><a class="local-title" href="#main">' + esc(g.name) + '</a><div>' + nav.map(([id,title]) => '<a href="#' + id + '">' + title + '</a>').join('') + '</div></div></nav>';
  const empty = g.health === 'error' || g.health === 'unconfigured' ? '当前数据源未能提供可核实的记录。' : '暂无已核实的相关记录。';
  const progress = '<div class="detail-wrap wrap" id="progress"><div class="game-overview"><div><p class="meta">游戏状态</p><strong>' + esc(lifecycle(g)) + '</strong>' +
    (version(g) ? '<p>' + esc(version(g)) + '</p>' : '') + '</div><div><p class="meta">最近核实 · 北京时间</p><strong class="stamp">' + esc(formatStamp(g.lastVerifiedAt)) + '</strong>' +
    (statusLabel(g) ? '<p class="warning">' + esc(statusLabel(g)) + '</p>' : '') + '</div>' + external(g.officialUrl,'游戏官网') + '</div>' +
    visible.map(([id,title,rows]) => '<section class="detail-section" id="' + id + '">' + sectionHead(title) + paginate(rows,id,scheduleRow,empty) + '</section>').join('') +
    '<section class="detail-section" id="announcements">' + sectionHead('官方公告') + paginate(items(detail.announcements),'notices',announcementRow,empty,8) + '</section></div>';
  return hero(g,feature,true) + navMarkup + progress;
}
function footer() {
  const overview = data.overview;
  const freshness = isStale(overview.lastVerifiedAt,now()) ? ' · 数据可能过期' : '';
  return '<div class="wrap"><div class="footer-head"><a href="./" class="footer-brand"><img src="./mark.svg" alt="" width="22" height="22">米哈游游戏进度</a><a class="text-link" href="#main">回到顶部' + icon('up') + '</a></div>' +
    '<div class="footer-data"><p>最近成功核实（北京时间）<br><strong>' + esc(formatStamp(overview.lastVerifiedAt)) + esc(freshness) + '</strong></p>' +
    '<div class="footer-actions"><button type="button" class="secondary-action" data-refresh>' + icon('reload') + '获取最新已发布数据</button><button type="button" class="text-link" data-status>数据来源与状态' + icon('right') + '</button></div></div>' +
    '<p class="legal">本网站由玩家制作，依据游戏官方公开资料汇总。游戏名称、图像及相关商标归各权利人所有。</p></div>';
}
function nextBoundary() {
  const t = now();
  const midnight = Date.parse(beijingDay(t) + 'T00:00:00+08:00') + DAY;
  let next = midnight;
  function visit(v) { if (v > t && v < next) next = v; }
  for (const e of eventById.values()) {
    for (const side of ['start','end']) {
      const point = endpoint(e,side);
      if (point.trusted && Number.isFinite(point.exact)) {
        visit(point.exact);
        if (side === 'start' && e.priority <= 1) { visit(point.exact - 14 * DAY); visit(point.exact + 7 * DAY); }
      }
    }
  }
  for (const game of gameById.values()) visit(epoch(game.lastVerifiedAt) + 3*3600000 + 1);
  return next;
}
function render() {
  renderNav();
  document.title = selected && gameById.has(selected) ? gameById.get(selected).name + ' · 米哈游游戏进度' : '米哈游游戏进度';
  const focus = describeFocus();
  const scroll = window.scrollY;
  const anchor = document.elementFromPoint(innerWidth * .5,Math.min(innerHeight - 5,135))?.closest('section[id]');
  const anchorY = anchor?.getBoundingClientRect().top;
  main.innerHTML = selected ? detailsPage() : home();
  $('footer').innerHTML = footer();
  boundary = nextBoundary();
  if (scroll > 0 && anchor && $(anchor.id) && Number.isFinite(anchorY)) window.scrollBy(0,$(anchor.id).getBoundingClientRect().top - anchorY);
  restoreFocus(focus);
  if (ui.dialog?.type === 'event') openEvent(ui.dialog.id,true);
  if (ui.dialog?.type === 'status') openStatus(true);
  tick();
}
function describeFocus() {
  const node = document.activeElement;
  if (!node || node === document.body || panel.contains(node)) return null;
  for (const key of ['id','data-event','data-more','data-refresh','data-tab','data-status']) {
    if (node.hasAttribute(key)) return [key,node.getAttribute(key)];
  }
  return null;
}
function restoreFocus(saved) {
  if (!saved) return;
  const [key,val] = saved;
  const target = [...document.querySelectorAll('[' + key + ']')].find(el => el.getAttribute(key) === val);
  target?.focus({preventScroll:true});
}
function tick() {
  if (!data.overview || document.hidden) return;
  const t = now();
  if (t >= boundary) { render(); return; }
  for (const el of document.querySelectorAll('[data-until]')) {
    const text = countdownText(Number(el.dataset.until)-t);
    if (el.textContent !== text) el.textContent = text;
  }
}
function setDialog(type,title,body,refresh=false) {
  const closing = '<button type="button" class="close" data-close aria-label="关闭">' + icon('close') + '</button>';
  $('panel-body').innerHTML = closing + '<h2 id="panel-title">' + esc(title) + '</h2>' + body;
  panel.setAttribute('aria-labelledby','panel-title');
  if (!refresh && !panel.open) panel.showModal();
}
const scheduleUnknown = '未能核实调度状态';
let workflowCheck = null;
function workflowEndpoint(link) {
  if (typeof link !== 'string') return '';
  const match = /^https:\/\/github\.com\/([A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?)\/([A-Za-z0-9_.-]{1,100})\/actions\/workflows\/([A-Za-z0-9][A-Za-z0-9_.-]{0,110}\.ya?ml)$/.exec(link);
  if (!match || match[0] !== link || ['.','..'].includes(match[2])) return '';
  return 'https://api.github.com/repos/' + match.slice(1,3).join('/') + '/actions/workflows/' + match[3];
}
function checkWorkflow(url) {
  if (workflowCheck?.url === url && Date.now() < workflowCheck.expiresAt) return workflowCheck.promise;
  const promise = (async () => {
    try {
      const response = await fetch(url, {
        headers:{ Accept:'application/vnd.github+json' }, credentials:'omit', redirect:'error',
        referrerPolicy:'no-referrer', cache:'no-store', signal:AbortSignal.timeout(5000)
      });
      if (!response.ok) return scheduleUnknown;
      const {state} = await response.json();
      if (state === 'active') return '已启用';
      if (typeof state === 'string' && state.startsWith('disabled_')) return '已停用';
    } catch { /* An unavailable public API has no bearing on the published snapshot. */ }
    return scheduleUnknown;
  })();
  workflowCheck = {url,promise,expiresAt:Date.now()+300000};
  return promise;
}
async function openStatus(refresh=false) {
  const gameId = selected && gameById.has(selected) ? selected : '';
  const token = ui.dialog = {type:'status'};
  const workflowApi = workflowEndpoint(data.workflowUrl);
  let workflowState = workflowApi ? '正在检查…' : scheduleUnknown;
  function paint(status) {
    const sources = status ? items(status.sources).filter(s => !gameId || s.gameId === gameId) : gameId ? gameSources() : [];
    const sourceNames = {'in-game':'游戏内公告', miyoushe:'米游社官方资讯', website:'游戏官网公告', launcher:'启动器资源', miyolive:'前瞻直播兑换码', youtube:'官方视频频道'};
    const records = sources.map(s => {
      const label = s.name || s.label || sourceNames[s.sourceId] || s.sourceId;
      const reason = (s.error || s.emptyReason || '').replace(/^(?:ValueError|TimeoutError|RuntimeError):\s*/, '');
      const verified = s.lastSuccessAt ? formatStamp(s.lastSuccessAt) : '尚无成功记录';
      return '<li><div><strong>' + esc(label) + '</strong><span class="meta">' + esc(gameById.get(s.gameId)?.name || '') + '</span>' +
        (reason ? '<span class="source-reason">' + esc(reason) + '</span>' : '') + '</div><span class="source-check">' +
        esc(s.ok === true ? '检查成功' : s.ok === false ? '待核实' : '尚未检查') + '<small>' + esc(verified) + '</small></span></li>';
    }).join('');
    const times = [
      ['最近尝试',status?.lastAttemptAt], ['最近成功核实',status?.lastVerifiedAt || data.overview.lastVerifiedAt],
      ['最近有效变化',status?.lastChangedAt || status?.lastChangeAt || status?.lastDataChangeAt]
    ];
    const verifiedAt = status?.lastVerifiedAt || data.overview.lastVerifiedAt;
    const freshness = !verifiedAt ? '尚无成功核实记录' : isStale(verifiedAt,now(),status?.staleAfterHours || 3) ? '数据可能过期' : '在核实有效期内';
    setDialog('status','数据来源与状态','<p class="dialog-note">以下时间均为北京时间。工作流状态由 GitHub 提供，数据时效按最近成功核实时间计算。</p><dl class="facts">' +
      times.map(([k,v]) => '<div><dt>' + k + '</dt><dd>' + esc(v ? formatStamp(v) : '暂无记录') + '</dd></div>').join('') +
      '<div><dt>采集工作流</dt><dd id="workflow-state" aria-live="polite">' + workflowState + '</dd></div>' +
      '<div><dt>数据时效</dt><dd>' + freshness + '</dd></div></dl>' +
      (records ? '<h3>官方来源</h3><ul class="source-list">' + records + '</ul>' : '<p class="muted">' + (status ? '暂无来源状态记录。' : '正在读取来源状态…') + '</p>') +
      (workflowApi ? external(data.workflowUrl,'前往 GitHub Actions 发起采集') : '<p class="dialog-note">仓库维护者可在 GitHub Actions 工作流中发起重新采集。</p>'),refresh);
  }
  paint(data.status);
  if (workflowApi) checkWorkflow(workflowApi).then(result => {
    workflowState = result;
    if (ui.dialog === token) $('workflow-state')?.replaceChildren(result);
  });
  if (!data.status) {
    try {
      let latest = await readJson('./data/v1/status.json');
      if (!sameSnapshot(data.overview,latest)) latest = await archivedShard(data.overview,'./data/v1/status.json');
      if (!sameSnapshot(data.overview,latest)) throw new Error('snapshot changed');
      data.status = latest;
      if (ui.dialog === token) paint(latest);
    } catch {
      if (ui.dialog === token) $('panel-body').querySelector('.muted')?.replaceChildren('暂时无法读取来源状态。');
    }
  }
}
function openEvent(id,refresh=false) {
  const e = eventById.get(id);
  if (!e) { if (panel.open) panel.close(); return; }
  ui.dialog = {type:'event',id};
  const facts = [
    ['游戏',gameById.get(e.gameId)?.name], ['类型',typeName(e)], ['当前状态',STATES[timeState(e,now())]],
    ['所属版本',e.version],['适用服务器',e.server],['开始',timeLabel(e,'start',now())],['结束',timeLabel(e,'end',now())],
    ['UP 角色',names(e.upCharacters)],['UP 装备',names(e.upEquipment)],['奖励',Array.isArray(e.rewards) ? names(e.rewards) : e.rewards],
    ['参与条件',e.conditions],['核实时间',e.lastVerifiedAt ? formatStamp(e.lastVerifiedAt) : null]
  ].filter(([,v]) => v && typeof v !== 'object');
  const art = eventArt(e);
  const evidence = e.sourceText && e.sourceText !== e.description;
  let code = '';
  const codes = [...new Set([e.code,...items(e.codes)].filter(Boolean))];
  if (codes.length && timeState(e,now()) !== 'ended') code = codes.map(value => '<div class="redeem"><code>' + esc(value) + '</code><button type="button" class="text-link" data-copy="' + esc(value) + '">复制兑换码</button></div>').join('');
  setDialog('event',e.title,(art ? sourceImg(art,e.title,'dialog-img') : '') + '<p class="event-timer">' + eventTiming(e) + '</p>' +
    (e.description ? '<p class="description">' + esc(e.description) + '</p>' : '') + code +
    '<dl class="facts">' + facts.map(([k,v]) => '<div><dt>' + k + '</dt><dd>' + esc(v) + '</dd></div>').join('') + '</dl>' +
    (e.isStale ? '<p class="warning">此记录可能已过期。</p>' : '') +
    (evidence ? '<details class="evidence"><summary>查看原文依据</summary><blockquote>' + esc(e.sourceText) + '</blockquote></details>' : '') +
    external(e.sourceUrl,'查看官方原文'),refresh);
}
function updateSchedule() {
  const section = $('schedule');
  if (!section) return;
  const focus = describeFocus();
  section.outerHTML = scheduleArea();
  restoreFocus(focus);
}
function runTicker() {
  clearInterval(ticker);
  if (!document.hidden) {
    tick();
    ticker = setInterval(tick,1000);
    if (data.overview && Date.now()-lastChecked >= 300000) load();
  }
}
const menu = $('menu');
function toggleMenu(open) {
  menu.setAttribute('aria-expanded',String(open));
  document.querySelector('.global').classList.toggle('menu-open',open);
}
menu.addEventListener('click',() => toggleMenu(menu.getAttribute('aria-expanded') !== 'true'));
document.addEventListener('keydown', e => { if (e.key === 'Escape' && menu.getAttribute('aria-expanded') === 'true') { toggleMenu(false); menu.focus(); } });
document.addEventListener('click',e => {
  if (!e.target.closest('.global') && menu.getAttribute('aria-expanded') === 'true') toggleMenu(false);
  if (e.target === panel) { panel.close(); return; }
  const button = e.target.closest('button'); if (!button) return;
  const a = button.dataset;
  if ('event' in a) openEvent(a.event);
  else if ('status' in a) openStatus();
  else if ('close' in a) panel.close();
  else if ('refresh' in a) load(true);
  else if ('tab' in a) { ui.schedule = a.tab; updateSchedule(); }
  else if ('more' in a) { ui.more.has(a.more) ? ui.more.delete(a.more) : ui.more.add(a.more); a.more.startsWith('agenda-') ? updateSchedule() : render(); }
  else if ('copy' in a) {
    if (navigator.clipboard) navigator.clipboard.writeText(a.copy).then(() => toast('兑换码已复制。')).catch(() => toast('请选中兑换码后复制。'));
    else toast('请选中兑换码后复制。');
  }
});
document.addEventListener('change',e => { if (e.target.id === 'game-filter') { ui.gameFilter=e.target.value; updateSchedule(); } });
panel.addEventListener('close',() => { ui.dialog = null; });
document.addEventListener('load',e => {
  const image = e.target;
  if (image instanceof HTMLImageElement && image.matches('.poster-hero .hero-img') && image.naturalHeight) {
    image.closest('.poster-hero').classList.toggle('wide-poster',image.naturalWidth / image.naturalHeight >= 1.7);
  }
},true);
document.addEventListener('error',e => {
  const el = e.target;
  if (!(el instanceof HTMLImageElement) || !el.matches('.hero-img,.tile-img,.dialog-img')) return;
  const src = el.getAttribute('src');
  if (src) failedImages.add(src);
  if (el.matches('.hero-img')) {
    const host = el.closest('.hero');
    const g = gameById.get(host.dataset.gameArt);
    const fallback = gameArt(g);
    if (fallback && fallback !== src) {
      host.classList.add('poster-hero'); host.classList.remove('wide-poster');
      el.parentElement.innerHTML = sourceImg(fallback,g.name + '官方主视觉','hero-img',!host.classList.contains('secondary-feature')) + '<figcaption>图为' + esc(g.name) + '官方主视觉</figcaption>';
    } else {
      host.classList.remove('with-art','poster-hero','wide-poster');
      host.classList.add('text-hero');
      el.parentElement.remove();
    }
  }
  else if (el.matches('.tile-img')) el.closest('.tile-art')?.remove();
  else el.remove();
},true);
document.addEventListener('visibilitychange',runTicker);
window.addEventListener('pageshow',runTicker);
document.addEventListener('focusin',e => { if (!e.target.closest('.global') && menu.getAttribute('aria-expanded') === 'true') toggleMenu(false); });
setInterval(() => { if (!document.hidden && Date.now()-lastChecked >= 300000) load(); }, 60000);
load();
runTicker();
