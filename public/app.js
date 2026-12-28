import {galleryControls, mountGallery} from './gallery.mjs';
import {mountOfficialMedia,unmountOfficialMedia} from './inline-media.mjs';
import {renderNavigation} from './navigation.mjs';
import { TYPES, STATES, DAY, epoch, formatStamp, beijingDay, endpoint, timeLabel, timeState, stateLabel,
  schedule, listedEvents, openingNoticeVisible, listedBanner, bannerGroup, bannerLabel, rankHighlights, countdownText, relevantSide, pendingStart, pickFeature, isStale, eventTitle } from './model.mjs';

const $ = id => document.getElementById(id);
const main = $('main'), panel = $('panel');
const page = document.documentElement;
const building = page.dataset.build === 'prerender';
const selected = page.dataset.game || null;
const galleryMarks = JSON.parse($('gallery-wordmarks')?.textContent || '{}');
const data = { overview: null, detail: null, assets: {}, eventImages: {}, status: null, workflowUrl: '', partialAgenda: false };
const ui = { schedule: 'ending', gameFilter: '', more: new Set(), dialog: null };
let loading = false, clockOffset = 0, boundary = Infinity, ticker = null, lastChecked = 0;
let manualRequest = false;
let partialSeed = false, publishedStatus = null, pendingList = false;
let nextPublishedEnd = Infinity;
let publishedEndsChanged = false;
let listFrame = 0;
let releaseGallery = () => {};
let highlightObserver;
let sectionObserver = null;
const enteredSections = new Set();
const reducedMotion = matchMedia('(prefers-reduced-motion:reduce)');
let eventById = new Map(), gameById = new Map(), failedImages = new Set(), noticeTimer;
const now = () => Date.now() + clockOffset;
const gameLink = (id, hash = '') => './games/' + encodeURIComponent(id) + '/' + (hash ? '#' + encodeURIComponent(hash) : '');
const localLink = anchor => (selected ? gameLink(selected) : './') + '#' + encodeURIComponent(anchor);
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
function artEntry(src) {
  return Object.values(data.assets).find(asset => asset.src === src || (src && asset.gallerySrc === src)) || Object.values(data.eventImages).find(asset => asset.src === src);
}
function artTheme(src) {
  if (!src) return null;
  const theme=artEntry(src)?.theme;
  return theme && ['background','foreground','link'].every(k=>typeof theme[k] === 'string' && /^#[a-f\d]{6}$/i.test(theme[k])) ? theme : null;
}
function themeAttributes(src) {
  const theme=artTheme(src);
  return theme ? ' data-art-theme="'+theme.background+'" style="--art-bg:'+theme.background+';--art-ink:'+theme.foreground+';--art-link:'+theme.link+'"' : '';
}
function changeTheme(host,src) {
  const theme=artTheme(src);
  if (theme) host.dataset.artTheme=theme.background;
  else delete host.dataset.artTheme;
  for (const [key,field] of [['--art-bg','background'],['--art-ink','foreground'],['--art-link','link']]) {
    if (theme) host.style.setProperty(key,theme[field]); else host.style.removeProperty(key);
  }
}
function galleryFit(width,height) { return width >= height ? 'cover' : 'contain'; }
function syncHeroSize(image) {
  const width = Number(image.getAttribute('width')), height = Number(image.getAttribute('height'));
  if (width > 0 && height > 0) {
    image.toggleAttribute('data-landscape',width > height);
  } else if (image.naturalHeight) {
    const record = source => {
      image.width = source.naturalWidth;
      image.height = source.naturalHeight;
      image.toggleAttribute('data-landscape',source.naturalWidth > source.naturalHeight);
    };
    // Older published markup can have a density-corrected srcset without original dimensions.
    if (image.srcset) {
      const original = new Image();
      original.onload = () => record(original);
      original.src = image.src;
    } else record(image);
  }
}
function sourceImg(url, alt, className, eager = false) {
  const src = picture(url);
  const entry = artEntry(src);
  const isHero = className === 'hero-img';
  const isGallery = className === 'gallery-img';
  const hasSize = entry?.src === src && entry.width > 0 && entry.height > 0;
  // Without recorded dimensions, measure the original. A width-based srcset can round a nearly square image to square.
  const small = picture(isGallery ? entry?.gallerySmall : entry?.small);
  const revision = /^[a-f0-9]{64}$/i.test(entry?.themeArtworkSha256 || '') ? '?v='+entry.themeArtworkSha256.slice(0,12) : '';
  // Reserve the natural poster height before lazy homepage artwork arrives.
  const hasPosterSize = isHero ? hasSize : className === 'tile-img' && entry?.width && entry.height;
  const dimensions = hasPosterSize ? 'width="'+esc(entry.width)+'" height="'+esc(entry.height)+'" ' : '';
  const fit = isGallery && hasSize ? 'data-fit="'+galleryFit(entry.width,entry.height)+'" ' : '';
  const landscape = isHero && hasSize && entry.width > entry.height ? 'data-landscape ' : '';
  const responsive = small && (hasSize || !(isHero || isGallery)) ? 'srcset="' + esc(small+revision) + ' 640w, ' + esc(src+revision) + ' 1600w" sizes="' + (className === 'tile-img' ? '(max-width: 734px) 100vw, 50vw' : '100vw') + '" ' : '';
  return src ? '<img class="' + className + '" data-art-key="'+esc(src)+'" src="' + esc(src+revision) + '" alt="' + esc(alt || '') + '" ' +
    dimensions + fit + landscape + responsive + (eager ? 'fetchpriority="high"' : 'loading="lazy"') + ' decoding="async" referrerpolicy="no-referrer">' : '';
}
function gameArt(g) { return picture(data.assets[g?.id]?.src || g?.heroImage); }
function eventArt(e) { return (e?.assets || []).map(a => picture(data.eventImages[a.url]?.src) || picture(a.url)).find(Boolean) || ''; }
function verifiedEventArt(e) {
  let first = '';
  for (const association of items(e?.editorialAssets)) {
    if (!association?.url || !association.sourceUrl || !association.method || !association.evidence) continue;
    const cached=data.eventImages[association.url];
    if (!Array.isArray(cached?.eventIds) || !cached.eventIds.includes(e.eventId) || !/^assets\/(?:events\/)?[a-zA-Z0-9_-]+\.webp$/.test(cached.src || '')) continue;
    const src=picture(cached.src);
    if (!src || !artTheme(src)) continue;
    if (Array.isArray(cached.preferredFor) && cached.preferredFor.includes(e.eventId)) return src;
    if (!first) first=src;
  }
  return first;
}
function items(value) { return Array.isArray(value) ? value : []; }
function typeName(e) {
  if (e.eventType === 'banner' && gameById.get(e.gameId)?.bannerName) return gameById.get(e.gameId).bannerName;
  return e.milestoneKind==='version_launch' ? '版本上线' : TYPES[e.eventType] || '官方进度';
}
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
  const url = https(e.sourceUrl) || gameLink(e.gameId);
  return '<a class="' + cls + '" href="' + esc(url) + '" data-event="' + esc(recordId(e)) + '">' + esc(text || eventTitle(e)) + '</a>';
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
function indexRecords(overview,detail,catalogue) {
  gameById = new Map(overview.games.map(g => [g.id,g]));
  const records = [...overview.games.flatMap(gameEvents), ...items(overview.featured), ...items(catalogue?.events), ...items(detail?.events)];
  eventById = new Map(records.filter(e => e?.eventId).map(e => [e.eventId,e]));
}
function discardExpiredNews(detail,t) {
  const visible = record => !(record.displayUntil < t);
  for (const [id,event] of eventById) if (!visible(event)) eventById.delete(id);
  if (detail) {
    detail.events = items(detail.events).filter(visible);
    detail.announcements = items(detail.announcements).filter(visible);
  }
  if (ui.dialog?.type === 'event' && !eventById.has(ui.dialog.id)) panel.close();
}
function attachPublishedPage() {
  const seedEl = $('page-data');
  if (!seedEl || !page.dataset.prerendered) return;
  try {
    const {overview,detail,catalogue,assets,eventImages,deploy,status,partial} = JSON.parse(seedEl.textContent);
    if (overview?.snapshotId !== page.dataset.prerendered || !Array.isArray(overview.games) ||
        (selected && (!sameSnapshot(overview,detail) || detail.game?.id !== selected))) return;
    indexRecords(overview,detail,catalogue);
    Object.assign(data,{overview,detail,assets:assets || {},eventImages:eventImages || {},workflowUrl:deploy?.workflowUrl || ''});
    partialSeed = partial !== false;
    publishedStatus = sameSnapshot(overview,status) ? status : null;
    renderNav();
    if (partialSeed) reconcilePublishedEnds(now(),false);
    mountPage();
    boundary = nextBoundary();
  } catch { /* Keep the complete HTML usable while the independent snapshot check runs. */ }
}
async function archivedShard(overview, stablePath) {
  if (!/^[a-f0-9]{24}$/.test(overview?.snapshotId) || !stablePath.startsWith('./data/v1/')) return null;
  const path = stablePath.replace('./data/v1/', './data/releases/' + overview.snapshotId + '/');
  return readJson(path).catch(() => null);
}
async function load(refresh = false) {
  if (refresh) {
    manualRequest = true;
    document.querySelectorAll('[data-refresh]').forEach(b => { b.disabled = true; b.setAttribute('aria-busy','true'); });
  }
  if (loading) return;
  loading = true;
  try {
    const detailURL = selected ? './data/v1/games/' + encodeURIComponent(selected) + '/index.json' : null;
    let [overview, detail, catalogue, assets, eventImages, deploy] = await Promise.all([
      readJson('./data/v1/overview.json', refresh, true),
      detailURL && /^[\w-]+$/.test(selected) ? readJson(detailURL, refresh).catch(() => null) : null,
      selected ? null : readJson('./data/v1/events.json',refresh).catch(() => null),
      readJson('./assets/games.json',refresh).catch(() => data.assets),
      readJson('./assets/events.json',refresh).catch(() => data.eventImages),
      readJson('./deployment.json',refresh).catch(() => ({ workflowUrl:data.workflowUrl }))
    ]);
    if (overview.schemaVersion !== 1 || !Array.isArray(overview.games) || !overview.games.length) throw new Error('invalid snapshot');
    const known = selected && overview.games.some(g => g.id === selected);
    if (selected && !known) throw new Error('unknown game');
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
    const hadSeed = partialSeed, requestedFilter = pendingList;
    const changed = first || (hadSeed && publishedEndsChanged) || !sameSnapshot(data.overview,overview) || data.partialAgenda !== partialAgenda ||
      JSON.stringify(data.eventImages) !== JSON.stringify(eventImages) || JSON.stringify(data.assets) !== JSON.stringify(assets);
    Object.assign(data,{ overview,detail,assets,eventImages,workflowUrl:deploy.workflowUrl || '',partialAgenda });
    if (changed) data.status = null;
    if (!sameSnapshot(overview,publishedStatus)) publishedStatus = null;
    partialSeed = false; publishedEndsChanged = false; pendingList = false;
    indexRecords(overview,detail,catalogue);
    discardExpiredNews(detail,now());
    const snapshotTime = epoch(overview.generatedAt);
    const clockChanged = hadSeed && Number.isFinite(snapshotTime) &&
      (beijingDay(now()) !== beijingDay(snapshotTime) || isStale(overview.lastVerifiedAt,now()) !== isStale(overview.lastVerifiedAt,snapshotTime) ||
       [...eventById.values()].some(event => timeState(event,now()) !== timeState(event,snapshotTime)));
    if (changed || clockChanged || now() >= boundary) render();
    else if (requestedFilter) updateSchedule();
    else if (hadSeed) boundary = nextBoundary();
    if (first && location.hash) requestAnimationFrame(() => {
      try { $(decodeURIComponent(location.hash.slice(1)))?.scrollIntoView(); } catch { /* invalid fragment */ }
    });
    if (manualRequest) toast(partialAgenda ? '已获取首页摘要，完整日程暂时无法读取。' : '已获取最新发布的数据' + (overview.health === 'partial' ? '，部分来源待恢复。' : '。'));
  } catch {
    if (building) page.dataset.renderError = 'snapshot-unavailable';
    else if (manualRequest || pendingList) toast('暂时无法获取更新，当前显示最近发布的内容。');
    if (pendingList) {
      pendingList=false; ui.schedule=document.querySelector('[data-tab][aria-pressed="true"]')?.dataset.tab || 'ending';
      ui.gameFilter=''; if ($('game-filter')) $('game-filter').value='';
      ui.more.clear();
    }
  } finally {
    loading = false; lastChecked = Date.now();
    if (manualRequest) document.querySelectorAll('[data-refresh]').forEach(b => { b.disabled = false; b.removeAttribute('aria-busy'); });
    manualRequest = false;
  }
}
const sectionTitles = {
  banners:'卡池', activities:'活动与免费领取', upcoming:'未来日程', cycles:'周期玩法',
  other:'版本与其他进度', milestones:'开发与测试进度', announcements:'官方公告'
};
function detailSections(g) {
  if (!canOperate(g)) return ['milestones','upcoming'];
  return items(g.detailSections).filter(id => Object.hasOwn(sectionTitles,id) && id !== 'announcements' &&
    (id !== 'banners' || !Array.isArray(g.supportedTypes) || g.supportedTypes.includes('banner')));
}
function renderNav() {
  renderNavigation(data.overview.games.map(g => {
    const entries = detailSections(g).filter(id => id !== 'other' && (canOperate(g) || id !== 'upcoming'));
    entries.push('announcements');
    return {id:g.id,name:g.name,href:gameLink(g.id),selected:g.id===selected,
      sections:entries.map(id => ({label:sectionTitles[id],href:gameLink(g.id,id)}))};
  }));
  if (!building) page.classList.add('nav-ready');
}
// A collapsed row can be present in HTML without its full record in the inline JSON.
function displayDeadline(e) {
  return Number.isFinite(e?.displayUntil) ? ' data-display-until="'+e.displayUntil+'"' : '';
}
function publishedEnd(e) {
  const age = displayDeadline(e);
  if (!building || !e || e.availabilityScope==='permanent' || e.cancelled || e.conflict || e.reviewRequired ||
      ['cancelled','postponed','conflict','unverified'].includes(e.status)) return age;
  if (Number.isFinite(e.openingNoticeUntil)) return age+' data-published-end="'+e.openingNoticeUntil+'"';
  const end=endpoint(e,'end'), maintenance=e.eventType==='maintenance' && !e.actualOpenConfirmed;
  if (!end.trusted && !(maintenance && end.confidence==='estimated')) return age;
  const value=Number.isFinite(end.exact) ? end.exact : end.day;
  return value ? age+' data-published-end="'+esc(value)+'"'+(maintenance?' data-open-unconfirmed':'') : age;
}
function hero(g,feature,secondary=false) {
  const art = verifiedEventArt(feature);
  const isPoster = Boolean(art);
  const heading = g.name;
  const title = eventTitle(feature);
  let summary = title || version(g) || (canOperate(g) ? '官方公告与游戏进度' : '开发进度与官方日程');
  let timing = feature ? eventTiming(feature) : '';
  if (feature?.eventType === 'launch' && feature.startDate && timeState(feature,now()) === 'upcoming') {
    const [year,month,day] = feature.startDate.split('-');
    const date = (year === beijingDay(now()).slice(0,4) ? '' : year + ' 年 ') + Number(month) + ' 月 ' + Number(day) + ' 日';
    const action = /公测/.test(feature.title) ? '开启公测' : '上线';
    summary = date + action;
    const distance = Math.round((Date.parse(feature.startDate)-Date.parse(beijingDay(now())))/DAY);
    timing = distance === 1 ? '明天' : distance + ' 天后';
  }
  const primary = gameLink(g.id);
  const action = '查看游戏进度';
  const next = localLink('schedule');
  const alt = '跨游戏日程';
  const ctas = '<div class="actions"><a class="button primary" href="' + primary + '">' + action + '</a><a class="button outline" href="' + next + '">' + alt + '</a></div>';
  const summaryEl = feature ? itemButton(feature,summary,'hero-record') : esc(summary);
  const image = art && sourceImg(art,title,'hero-img',!secondary);
  const label = secondary ? 'secondary-title' : 'hero-title';
  const tag = secondary ? 'h2' : 'h1';
  return '<section class="hero ' + (art ? 'with-art' : 'text-hero') + (isPoster ? ' poster-hero' : '') +
    (secondary ? ' secondary-feature' : '') + '" data-game-art="' + esc(g.id) + '"' + (feature ? ' data-event-id="'+esc(feature.eventId)+'"' : '') + publishedEnd(feature) + themeAttributes(art) + ' aria-labelledby="' + label + '">' +
    (art ? '<figure class="hero-media">' + image + '</figure>' : '') +
    '<div class="hero-copy"><' + tag + ' id="' + label + '">' + esc(heading) + '</' + tag + '><p>' + summaryEl + '</p>' +
    ctas + (timing ? '<div class="feature-time">' + timing + '</div>' : '') + '</div></section>';
}

function statusLabel(g) {
  if (!g?.lastVerifiedAt) return '来源待核实';
  if (isStale(g.lastVerifiedAt,now()) || g.health === 'error') return '数据可能过期';
  if (g.health === 'partial') return '部分来源待恢复';
  return '';
}
function eventTiming(e) {
  const s = timeState(e,now());
  if (e.isStale && !['ended','cancelled'].includes(s)) return '<span class="timing">当前状态待重新核实</span>';
  if (s==='scheduled_today') return '<span class="timing">'+STATES.scheduled_today+'</span>';
  if (e.startVersion && e.endVersion && !e.endTime && !e.endDate && ['upcoming','active'].includes(s)) {
    const span = e.originalTimeText || e.startCondition + '至' + e.endCondition;
    return '<span class="timing">' + esc(stateLabel(e,now()) + ' · ' + span) + '</span>';
  }
  const side = relevantSide(e,now());
  if (!side) return '<span class="timing">' + esc(stateLabel(e,now())) + '</span>';
  const p = endpoint(e,side);
  const verb = side==='end' && e.endIsExpected ? '预计结束' : s === 'deadline' ? '截止' : side === 'end' ? '结束' : '开始';
  if (p.trusted && Number.isFinite(p.exact) && p.exact > now()) {
    if (building) return '<span class="timing" data-ssr-deadline="'+p.exact+'" data-ssr-boundary="'+side+'" data-ssr-verb="'+verb+'">'+verb+'于 <time datetime="'+new Date(p.exact).toISOString()+'">'+esc(timeLabel(e,side,now()))+'</time></span>';
    return '<span class="timing" title="' + esc(timeLabel(e,side,now())) + '">距' + verb + ' <span class="digits" data-until="' + p.exact + '">' + countdownText(p.exact-now()) + '</span></span>';
  }
  const label = side==='start' && e.milestoneKind==='version_launch' ? '上线' : verb;
  return '<span class="timing">' + esc(timeLabel(e,side,now())) + (p.day || p.range ? ' ' + label : '') + '</span>';
}
function names(list) { return items(list).map(x => typeof x === 'string' ? x : [x.rarity ? x.rarity + '★' : '', x.name].filter(Boolean).join(' ')).filter(Boolean).join('、'); }
function bannerOptions(e) {
  const directed=e.title.includes('集录祈愿');
  const groups=items(e.selectableEquipmentGroups);
  const equipmentLabel=directed ? '可选定轨装备' : e.selectableEquipmentCount ? '可选装备（任选'+e.selectableEquipmentCount+'件）' : '可选装备';
  return [['可获取角色',names(e.availableCharacters)],['可获取装备',names(e.availableEquipment)],['可获取邦布',names(e.availableBangboo)],
    [directed?'可选定轨角色':'可选角色',names(e.selectableCharacters)],
    ...(groups.length ? groups.map((group,i)=>['自选装备组合 '+(i+1),names(group)]) : [[equipmentLabel,names(e.selectableEquipment)]]),
    ['可选项',names(e.choicePoolItems)]].filter(([,value])=>value);
}
function highlightCard(e) {
  const game=gameById.get(e.gameId), art=verifiedEventArt(e), href=https(e.sourceUrl) || gameLink(game.id);
  const title=eventTitle(e);
  const imageLink=art ? '<a class="tile-art" href="'+esc(href)+'" data-event="'+esc(e.eventId)+'" aria-label="'+esc(title)+'">'+sourceImg(art,'','tile-img')+'</a>' : '';
  return '<article class="game-tile highlight-card'+(art ? ' art-tile':' text-tile')+'" data-event-id="'+esc(e.eventId)+'" data-game-id="'+esc(game.id)+'"'+publishedEnd(e)+themeAttributes(art)+'>' +
    '<div class="tile-content"><p class="tile-meta">'+esc(game.name+' / '+typeName(e))+'</p><h3>'+itemButton(e,title,'highlight-title')+'</h3>' +
    '<p class="tile-timing">'+eventTiming(e)+'</p><div class="actions">'+itemButton(e,'查看事件','button primary') +
    '<a class="button outline" href="'+gameLink(game.id)+'">游戏详情</a></div></div>'+imageLink+'</article>';
}
function sectionHead(title,tail='') {
  return '<div class="section-head"><h2>' + esc(title) + '</h2>' + tail + '</div>';
}
function highlights(events,games) {
  const rows=rankHighlights(events,games,now());
  return '<section class="shelf" id="highlights"><div class="wrap">'+sectionHead('近期重点')+'</div>'+
    (rows.length ? '<div class="tile-grid">'+rows.map(highlightCard).join('')+'</div>' : '<p class="empty wrap">暂无符合近期范围的已核实重点。</p>')+'</section>';
}
function allGames(games) {
  const slides=games.map((g,i)=>{
    const src=picture(data.assets[g.id]?.gallerySrc);
    const theme=artTheme(src);
    const surface=typeof theme?.dark === 'boolean' ? ' data-surface="'+(theme.dark?'dark':'light')+'"' : '';
    const mark=galleryMarks[g.id];
    const title=mark && !failedImages.has(mark.file)
      ? '<span class="gallery-name">'+esc(g.name)+'</span><img class="gallery-wordmark" data-ink="'+esc(mark.ink)+
        '" style="--mark-scale:'+esc(mark.scale)+'" src="./wordmarks/'+esc(mark.file)+'" alt="'+esc(g.name)+'" aria-hidden="true" loading="lazy" decoding="async">'
      : esc(g.name);
    return '<article class="gallery-item'+(i===0 ? ' is-active':'')+(src ? '' : ' name-only')+'" data-gallery-game="'+esc(g.id)+'"'+surface+themeAttributes(src)+'>'+
      '<a class="gallery-game-link" href="'+gameLink(g.id)+'" aria-label="'+esc(g.name)+'">'+
      (src ? '<div class="gallery-picture">'+sourceImg(src,'','gallery-img')+'</div>' : '')+
      '<div class="gallery-caption"><h3 class="gallery-title">'+title+'</h3></div></a></article>';
  }).join('');
  return '<section class="game-gallery" id="games" aria-labelledby="gallery-heading" aria-roledescription="轮播"><div class="wrap"><h2 id="gallery-heading">全部游戏</h2></div>'+
    '<div class="gallery-stage">'+
    '<div data-gallery-viewport tabindex="0" aria-label="使用左右方向键浏览游戏"><div data-gallery-track>'+slides+'</div></div>'+
    galleryControls(games.map(game => game.name), '选择游戏')+'</div></section>';
}
function scheduleRow(e,section,group) {
  const g = gameById.get(e.gameId);
  const up = [names(e.upCharacters),names(e.upEquipment),names(e.upBangboo)].filter(Boolean).join(' / ');
  const gift = e.eventType==='reward' && e.reward;
  const options = section==='banners' ? bannerOptions(e).map(([label,roster])=>'<p class="up-list">'+esc(label)+' · '+esc(roster)+'</p>').join('') : '';
  const status = section==='banners' ? bannerLabel(e,now(),group) : '';
  const side = relevantSide(e,now());
  const point = side && endpoint(e,side);
  const launchDay = building && !e.isStale && e.milestoneKind==='version_launch' && pendingStart(timeState(e,now())) && point?.day;
  const absolute = point?.trusted && Number.isFinite(point.exact) ? '<span class="entry-date">' + esc(formatStamp(e[side+'Time'])) + (side === 'end' ? (e.endIsExpected ? ' 预计结束' : ' 截止') : ' 开始') + '</span>' : '';
  return '<li class="entry"'+publishedEnd(e)+(launchDay?' data-version-launch-day="'+esc(launchDay)+'"':'')+'><div class="entry-main"><div class="meta">' + esc([g?.name,typeName(e),status,e.isStale ? '数据可能过期':''].filter(Boolean).join(' / ')) + '</div>' +
    itemButton(e) + (up ? '<p class="up-list">UP · ' + esc(up) + '</p>' : '') +
    (gift ? '<p class="reward-detail">' + esc(gift) + '</p>' : '') +
    options + '</div><div class="entry-time">' + absolute + eventTiming(e) + '</div></li>';
}
function moreLabel(expanded,total) {
  return (expanded ? '收起' : '显示全部 ' + total + ' 项') + icon(expanded ? 'up' : 'right');
}
const bannerGroups=[
  ['open','开放中','当前无开放中的限时卡池'],
  ['announced','已官宣，尚未开放','暂无已官宣的待开放卡池。'],
  ['unconfirmed','开放状态待核实','暂无待核实的卡池。']
];
function groupBanners(rows,game,events,t) {
  const buckets={open:[],announced:[],unconfirmed:[]};
  for (const e of rows) buckets[bannerGroup(e,game,t,events)].push(e);
  return buckets;
}
function bannerLists(buckets) {
  return bannerGroups.filter(([key])=>key!=='unconfirmed' || buckets[key].length).map(([key,title,empty])=>
    '<div data-banner-group="'+key+'"><h3 class="precision-head">'+title+'</h3>'+
    paginate(buckets[key],'banners-'+key,e=>scheduleRow(e,'banners',key),empty)+'</div>').join('');
}
function paginate(rows,key,template,empty='暂无已核实的相关事项。',limit=6) {
  if (!rows.length) return '<p class="empty">' + esc(empty) + '</p>';
  const expanded = ui.more.has(key);
  const first = rows.slice(0,limit).map(template).join('');
  if (rows.length <= limit) return '<ul class="entries">'+first+'</ul>';
  const tail = rows.slice(limit).map(template).join('');
  const listId = 'list-'+esc(key);
  return '<div data-page-list="'+esc(key)+'" data-limit="'+limit+'" data-total="'+rows.length+'"><ul class="entries" id="'+listId+'">' +
    first+(expanded ? tail : '')+'</ul><template data-page-tail>'+(expanded ? '' : tail)+'</template>' +
    '<button type="button" class="text-link more" data-more="'+esc(key)+'" aria-controls="'+listId+'" aria-expanded="'+expanded+'">'+moreLabel(expanded,rows.length)+'</button></div>';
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
  const dateOnly = side ? lists.approximate.filter(e => !e.isStale &&
    (side==='start' ? pendingStart(timeState(e,now())) : ['active','deadline'].includes(timeState(e,now()))) &&
    relevantSide(e,now())===side && endpoint(e,side).trusted && endpoint(e,side).day) : [];
  const note = {ending:'按结束时刻排列，时间为北京时间。',starting:'按开始时刻排列，时间为北京时间。',approximate:'保留官方公布的时间精度，推算时间单独标注。',unknown:'事项的时间或实际状态仍需官方确认。'}[ui.schedule];
  return '<section class="band" id="schedule"><div class="wrap">' + sectionHead('跨游戏日程',filter) +
    '<div class="tabbar" aria-label="日程分类">' + tabs + '</div><p class="caption">' + note + (data.partialAgenda ? ' 完整日程暂时无法读取，当前仅显示首页摘要。' : '') + '</p>' +
    (list.length || !dateOnly.length ? paginate(list,'agenda-' + ui.schedule + '-' + ui.gameFilter,scheduleRow, '暂无' + tabNames[ui.schedule] + '的已核实事项。') : '') +
    (dateOnly.length ? '<h3 class="precision-head">仅公布日期</h3>' + paginate(dateOnly,'agenda-day-' + ui.schedule + ui.gameFilter,scheduleRow) : '') + '</div></section>';
}
function home() {
  const games = data.overview.games;
  const input = [...eventById.values()].filter(e => !statusLabel(gameById.get(e.gameId)).includes('过期'));
  const time = now();
  const pick = events => pickFeature(events,games,time,verifiedEventArt,{prioritizeBroadcasts:true});
  const feature = pick(input);
  const game = gameById.get(feature?.gameId) || games[0];
  const next = pick(input.filter(e => e.gameId !== game.id));
  const second = next && gameById.has(next.gameId) ? hero(gameById.get(next.gameId),next,true) : '';
  const remaining = input.filter(e => e !== feature && e !== next);
  return hero(game,feature) + second + highlights(remaining,games) + allGames(games) + scheduleArea();
}
function chapterIcon(id) {
  const paths = {
    banners:'<rect x="4" y="9" width="39" height="29" rx="4"/><path d="m24 14 2.3 5.5 6 1.2-4.4 4 .8 6-4.7-3-5 3 1-6-4.3-4 6-1.2z"/>',
    activities:'<rect x="5" y="19" width="38" height="8" rx="2"/><path d="M8 28v13h32V28M24 19v22M23 19c-9 0-14-2-13-7 1-5 8-7 13 7zm2 0c9 0 14-2 13-7-1-5-8-7-13 7z"/>',
    upcoming:'<rect x="6" y="9" width="36" height="32" rx="4"/><path d="M6 18h36M15 6v7m18-7v7m-18 12h5m7 0h5m-17 8h5"/>',
    cycles:'<path d="M8 21a16 16 0 0 1 27-10l5 5m-1-10 1 10-10-1M40 27a16 16 0 0 1-27 10l-5-5m1 10-1-10 10 1"/>',
    milestones:'<path d="M12 42V7m1 2c8-6 13 6 24 0v20c-11 6-16-6-24 0"/>',
    announcements:'<rect x="6" y="7" width="35" height="34" rx="4"/><path d="M12 15h21m-21 7h21m-21 7h15"/>',
    other:'<path d="m24 4 5 14 14 6-14 5-5 15-6-15-14-5 14-6z"/>'
  };
  return '<svg viewBox="0 0 48 48" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round">'+(paths[id] || paths.other)+'</svg>';
}
function categoryFeature(g,e) {
  const eventImage=verifiedEventArt(e), art=eventImage || gameArt(g);
  const headline=e ? itemButton(e,eventTitle(e),'category-story') : '<span>' + esc(version(g) || lifecycle(g)) + '</span>';
  return '<section id="detail-feature" class="category-feature"'+(e?' data-event-id="'+esc(e.eventId)+'"':'')+publishedEnd(e)+themeAttributes(art)+'><div class="category-copy"><h2>'+headline+'</h2>' +
    (e ? '<p>'+eventTiming(e)+'</p>' : '') + '<a class="button primary" href="'+localLink('announcements')+'">查看官方公告</a></div>' +
    (art ? '<figure class="category-media"' + (eventImage ? '' : ' data-game-kv') + '>' + sourceImg(art,eventImage ? eventTitle(e) : g.name+'官方主视觉','category-img',true) +
      '</figure>' : '') + '</section>';
}
const sourceNames = {'in-game':'游戏内公告', miyoushe:'米游社官方资讯', website:'游戏官网公告', launcher:'启动器资源', miyolive:'前瞻直播兑换码', youtube:'官方视频频道'};
function announcementRow(a) {
  const sources=[a,...items(a.additionalSources)];
  const attribution=sources.length > 1 ? ' · '+sources.map(s=>external(s.sourceUrl,sourceNames[s.adapterId] || s.adapterId)).join(' / ') : '';
  const noted=[...eventById.values()].filter(e => e.gameId === a.gameId &&
    (e.permanentContentNote || e.endedByRule===true || e.availabilityScope==='permanent') &&
    sources.some(s=>e.sourceUrl===s.sourceUrl && (e.eventId===s.id || e.eventId.startsWith(s.id+'-'))));
  const notes=noted.map(e=>{
    const scope=e.availabilityScope==='limited_rewards' ? '限时奖励' : e.availabilityScope==='permanent' ? '开放规则' : '版本时限';
    return '<p class="archive-timing">'+itemButton(e,scope+' · '+stateLabel(e,now()),'text-link')+'</p>';
  }).join('');
  return '<li class="entry"'+displayDeadline(a)+'><div class="entry-main"><div class="meta">' + esc(TYPES[a.eventType] || '官方公告') + ' · ' + esc(a.publishedAt ? formatStamp(a.publishedAt) : '发布时间待核实') + (a.isStale ? ' · 数据可能过期' : '') + attribution + '</div>' +
    external(a.sourceUrl,a.title,'news-link') + (a.description && a.description !== a.title ? '<p class="excerpt">' + esc(a.description) + '</p>' : '') + notes + '</div></li>';
}
function detailsPage() {
  const detail = data.detail;
  if (!gameById.has(selected) || !detail) throw new Error('missing detail snapshot');
  const g = { ...gameById.get(selected), ...detail.game }, events = items(detail.events);
  const ongoing = listedEvents(events,now());
  const scheduleGroups = schedule(ongoing,now());
  const future = [...scheduleGroups.starting, ...scheduleGroups.approximate.filter(e => pendingStart(timeState(e,now())))];
  const live = canOperate(g);
  const sections = detailSections(g);
  const openings = events.filter(e=>openingNoticeVisible(e,now()));
  if (live && openings.length && !sections.includes('other')) sections.push('other');
  const feature = sections.length > 0 && !statusLabel(g).includes('过期') && pickFeature(ongoing,[g],now());
  const byType = types => ongoing.filter(e => types.includes(e.eventType));
  const permanent = events.filter(e => !e.isStale && timeState(e,now()) === 'permanent' &&
    ['activity','reward','claim','web'].includes(e.eventType));
  const rowsBySection = {
    banners:events.filter(e=>listedBanner(e,g,now())),
    activities:byType(['activity','reward','web','shop','claim','code']).concat(permanent),
    upcoming:future,
    cycles:byType(['cycle']),
    other:byType(['version','maintenance','preload','livestream','development','test','launch']).concat(openings),
    milestones:ongoing
  };
  const visible = sections
    .filter(id => rowsBySection[id].length || (live ? id !== 'other' : id === 'milestones'))
    .map(id => [id,sectionTitles[id],rowsBySection[id]]);
  const nav = [...visible.map(([id,title]) => [id,title]),['announcements','官方公告']];
  const navMarkup = '<nav class="chapter-nav" aria-label="详情页分区"><div class="chapter-scroll">' + nav.map(([id,title],i) => '<a href="'+localLink(id)+'" style="--i:'+i+'">'+chapterIcon(id)+'<span>'+esc(title)+'</span></a>').join('') + '</div></nav>';
  const mark = page.dataset.wordmark;
  const title = mark && !failedImages.has(mark)
    ? '<span class="wordmark-name">'+esc(g.name)+'</span><img class="game-wordmark" src="./wordmarks/'+esc(mark)+'" alt="'+esc(g.name)+'">'
    : esc(g.name);
  const intro = '<header class="category-header"><h1 id="hero-title" aria-label="'+esc(g.name)+'">' + title + '</h1><p>' + esc(version(g) || lifecycle(g)) + '</p></header>';
  const empty = g.health === 'error' || g.health === 'unconfigured' ? '当前数据源未能提供可核实的记录。' : '暂无已核实的相关记录。';
  const phase = g.lifecycleSourceUrl ? external(g.lifecycleSourceUrl,lifecycle(g)) : esc(lifecycle(g));
  const progress = '<div class="detail-wrap wrap" id="progress"><div class="game-overview"><div><p class="meta">游戏状态</p><strong>' + phase + '</strong>' +
    (version(g) ? '<p>' + esc(version(g)) + '</p>' : '') + '</div><div><p class="meta">最近核实 · 北京时间</p><strong class="stamp">' + esc(formatStamp(g.lastVerifiedAt)) + '</strong>' +
    (statusLabel(g) ? '<p class="warning">' + esc(statusLabel(g)) + '</p>' : '') + '</div>' + external(g.officialUrl,'游戏官网') + '</div>' +
    visible.map(([id,title,rows]) => '<section class="detail-section" id="' + id + '">' + sectionHead(title) +
      (id==='banners' ? bannerLists(groupBanners(rows,g,events,now())) : paginate(rows,id,scheduleRow,empty)) + '</section>').join('') +
    '<section class="detail-section" id="announcements">' + sectionHead('官方公告') + paginate(items(detail.announcements),'notices',announcementRow,empty,8) + '</section></div>';
  return intro + navMarkup + categoryFeature(g,feature) + progress;
}
function footer() {
  const overview = data.overview;
  const freshness = isStale(overview.lastVerifiedAt,now()) ? ' · 数据可能过期' : '';
  return '<div class="wrap"><div class="footer-head"><a href="./" class="footer-brand" aria-label="HOYOPRO · 米哈游游戏进度首页"><picture><source media="(prefers-color-scheme: dark)" srcset="./brand/hoyopro-wordmark-white.svg"><img src="./brand/hoyopro-wordmark-original.svg" alt="" width="830" height="148"></picture><span>米哈游游戏进度</span></a></div>' +
    '<div class="footer-data"><p>最近成功核实（北京时间）<br><strong>' + esc(formatStamp(overview.lastVerifiedAt)) + esc(freshness) + '</strong></p>' +
    '<div class="footer-actions"><button type="button" class="secondary-action" data-refresh>' + icon('reload') + '获取最新已发布数据</button><a class="text-link" data-status href="./data/v1/status.json">数据来源与状态' + icon('right') + '</a></div></div>' +
    '<p class="legal">本网站由玩家制作，依据游戏官方公开资料汇总。游戏名称、图像及相关商标归各权利人所有。</p></div>';
}
function nextBoundary() {
  const t = now();
  const midnight = Date.parse(beijingDay(t) + 'T00:00:00+08:00') + DAY;
  let next = partialSeed ? Math.min(midnight,nextPublishedEnd) : midnight;
  function visit(v) { if (v > t && v < next) next = v; }
  for (const a of items(data.detail?.announcements)) visit(a.displayUntil + 1);
  for (const e of eventById.values()) {
    visit(e.displayUntil + 1);
    visit(e.openingNoticeUntil);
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
function publishedEmpty(list,message) {
  const note=document.createElement('p');
  note.className='empty';
  const key=list.closest('[data-banner-group]')?.dataset.bannerGroup;
  note.textContent=bannerGroups.find(([group])=>group===key)?.[2] || message;
  list.replaceWith(note);
}
function repairPublishedList(group) {
  const list=group.querySelector('.entries'),tail=group.querySelector('template').content;
  const button=group.querySelector('[data-more]'), limit=Number(group.dataset.limit);
  const total=list.childElementCount+tail.childElementCount;
  group.dataset.total=String(total);
  if (!total) { ui.more.delete(button.dataset.more); publishedEmpty(group,'暂无已核实的相关事项。'); return; }
  const expanded=button.getAttribute('aria-expanded')==='true';
  if (!expanded) {
    while (list.childElementCount<limit && tail.firstElementChild) list.append(tail.firstElementChild);
    activateTimers(list);
  }
  button.hidden=total<=limit;
  if (button.hidden) { ui.more.delete(button.dataset.more);button.setAttribute('aria-expanded','false'); }
  else button.innerHTML=moreLabel(expanded,total);
}
function reconcilePublishedBanners(t) {
  const section=$('banners');
  if (!section?.querySelector('[data-banner-group]') || !data.detail) return;
  const {game,events}=data.detail;
  const buckets=groupBanners(events.filter(e=>listedBanner(e,game,t)),game,events,t);
  const changed=bannerGroups.some(([key])=>{
    const group=section.querySelector('[data-banner-group="'+key+'"]');
    const roots=[group,group?.querySelector('template')?.content].filter(Boolean);
    const links=roots.flatMap(root=>[...root.querySelectorAll('[data-event]')]);
    return links.length!==buckets[key].length || links.some((link,i)=>link.dataset.event!==buckets[key][i].eventId);
  });
  if (!changed) return;
  for (const group of section.querySelectorAll('[data-banner-group]')) group.remove();
  section.insertAdjacentHTML('beforeend',bannerLists(buckets));
  activateTimers(section);
  if (ui.dialog?.type==='event' && eventById.get(ui.dialog.id)?.eventType==='banner') openEvent(ui.dialog.id,true);
  publishedEndsChanged=true;
}
function reconcilePublishedEnds(t,mountReplacement=true) {
  const today=beijingDay(t), expired=[],groups=new Set(),plainLists=new Set(),changedIds=new Set();
  discardExpiredNews(data.detail,t);
  nextPublishedEnd=Infinity;
  function inspect(root,tailGroup=null) {
    for (const node of root.querySelectorAll('[data-display-until],[data-published-end],[data-version-launch-day]')) {
      const displayUntil=Number(node.dataset.displayUntil), tooOld=displayUntil<t;
      if (displayUntil>=t) nextPublishedEnd=Math.min(nextPublishedEnd,displayUntil+1);
      const launchDay=node.dataset.versionLaunchDay;
      const value=launchDay || node.dataset.publishedEnd, stamp=Number(value);
      if (!tooOld && !value) continue;
      if (!tooOld && Number.isFinite(stamp) && stamp>t) { nextPublishedEnd=Math.min(nextPublishedEnd,stamp); continue; }
      if (!tooOld && !Number.isFinite(stamp) && value>=today) {
        if (value===today) {
          const time=node.querySelector('.timing');
          const record=eventById.get(node.dataset.eventId || node.querySelector('[data-event]')?.dataset.event);
          if (time && time.dataset.ssrBoundary!=='start' && (!record || timeState(record,t)!=='upcoming')) {
            const label=launchDay ? STATES.scheduled_today : '今天截止，具体时刻尚未核实';
            if (time.textContent!==label) publishedEndsChanged=true;
            time.textContent=label;
          }
        }
        continue;
      }
      const scope=tailGroup || node;
      changedIds.add(node.dataset.eventId || node.querySelector('[data-event]')?.dataset.event);
      if (!tooOld && node.hasAttribute('data-open-unconfirmed') && node.matches('li') &&
          (scope.closest('#other') || (scope.closest('#schedule') && ui.schedule==='unknown'))) {
        node.querySelector('.entry-time')?.replaceChildren('预计维护时段已过，实际开服待官方确认。');
        publishedEndsChanged=true;
        node.removeAttribute('data-published-end');
        continue;
      }
      expired.push(node);
      const group=tailGroup || node.closest('[data-page-list]');
      if (group) groups.add(group);
      else if (node.matches('li')) plainLists.add(node.parentElement);
    }
  }
  inspect(main);
  for (const template of main.querySelectorAll('[data-page-list] template[data-page-tail]')) {
    inspect(template.content,template.closest('[data-page-list]'));
  }
  // A published launch or livestream might have only a start. Reaching the announced
  // moment retires its future-facing feature, without asserting that it actually took place.
  const publishedAt=epoch(data.overview.generatedAt);
  for (const slot of main.querySelectorAll('.hero[data-event-id],.highlight-card[data-event-id],#detail-feature[data-event-id]')) {
    const e=eventById.get(slot.dataset.eventId);
    if (!e || expired.includes(slot) || !Number.isFinite(publishedAt) || !pendingStart(timeState(e,publishedAt))) continue;
    const start=endpoint(e,'start');
    const timing=slot.querySelector('.feature-time,.tile-timing,.category-copy > p');
    if (start.trusted && start.day===today) {
      if (timing) timing.textContent=timeState(e,t)==='scheduled_today' ? STATES.scheduled_today : '今天，具体时刻尚未核实';
    } else if (start.trusted && (start.exact<=t || (start.day && start.day<today))) {
      if (timeState(e,t)==='active') {
        if (timing) timing.innerHTML=eventTiming(e);
      } else {
        changedIds.add(e.eventId);expired.push(slot);
      }
    }
  }
  if (ui.dialog?.type==='event' && changedIds.has(ui.dialog.id)) openEvent(ui.dialog.id,true);
  if (!expired.length) { reconcilePublishedBanners(t); return; }
  publishedEndsChanged=true;

  // Keep the scroll layer inside content that will survive. A browser can otherwise retain
  // a position past the document bottom when a long group expires during background sleep.
  const oldY=window.scrollY, anchor=document.elementFromPoint(innerWidth/2,Math.min(innerHeight-1,110))?.closest('li,[data-more],section,footer');
  const anchorY=anchor?.getBoundingClientRect().top;
  const visible=[...expired.filter(node=>node.isConnected),...groups];
  if (oldY>0 && visible.length) {
    const first=Math.min(...visible.map(node=>node.getBoundingClientRect().top+oldY));
    scrollDocumentTo(Math.min(oldY,Math.max(0,first-innerHeight)));
  }
  const focused=document.activeElement;
  const focusSection=focused?.closest('section');
  const secondary=main.querySelector('.secondary-feature');
  let detailChanged=false;
  for (const node of expired) {
    if (node.id==='detail-feature') {
      const g=gameById.get(selected);
      if (g) { node.outerHTML=categoryFeature(g,null);detailChanged=true; }
      else node.remove();
    } else if (node.matches('.hero:not(.secondary-feature)')) {
      const survivor=secondary && !expired.includes(secondary) && eventById.get(secondary.dataset.eventId);
      const g=gameById.get(survivor?.gameId || node.dataset.gameArt) || data.overview.games[0];
      node.outerHTML=hero(g,survivor || null);
      if (survivor) {
        // Keep the promoted event's cutoff through subsequent partial-seed ticks.
        const promoted=main.querySelector('.hero');
        if (secondary.dataset.publishedEnd) promoted.dataset.publishedEnd=secondary.dataset.publishedEnd;
        promoted.toggleAttribute('data-open-unconfirmed',secondary.hasAttribute('data-open-unconfirmed'));
        secondary.remove();
      }
    } else node.remove();
  }
  for (const group of groups) repairPublishedList(group);
  for (const list of plainLists) if (list.isConnected && !list.childElementCount) publishedEmpty(list,'暂无已核实的相关事项。');
  reconcilePublishedBanners(t);
  const cards=$('highlights')?.querySelector('.tile-grid');
  if (cards && !cards.childElementCount) publishedEmpty(cards,'暂无符合近期范围的已核实重点。');
  if (detailChanged && mountReplacement) mountOfficialMedia(main.querySelector('#detail-feature .category-media[data-game-kv]'),data.assets[selected],gameById.get(selected)?.name);
  if (focused && (!focused.isConnected || focused.hidden)) {
    const destination=focusSection?.isConnected ? focusSection : main;
    destination.tabIndex=-1; destination.focus({preventScroll:true});
  }
  if (oldY>0) scrollDocumentTo(anchor?.isConnected ? window.scrollY+anchor.getBoundingClientRect().top-anchorY : oldY);
}
function mountSectionHeadings() {
  sectionObserver?.disconnect();
  const headings=[...main.querySelectorAll('.detail-section .section-head h2')];
  if (!headings.length) return;
  sectionObserver=new IntersectionObserver((entries,observer)=>{
    for (const {target,isIntersecting} of entries) {
      if (!isIntersecting || !target.isConnected) continue;
      observer.unobserve(target);
      enteredSections.add(target.closest('section').id);
      target.classList.remove('heading-pending');
      if (reducedMotion.matches) continue;
      const frames=Array.from({length:33},(_,i)=>{
        const x=i/32;
        return x<.5 ? 2*x*x : 1-2*(1-x)*(1-x);
      });
      target.animate(frames.map(value=>({opacity:value})),{duration:900});
      target.animate(frames.map(value=>({transform:'translateY('+((1-value)*30)+'px)'})),{duration:700});
    }
  },{rootMargin:'0px 0px -'+Math.round(innerHeight*.15)+'px 0px'});
  for (const title of headings) {
    title.getAnimations().forEach(a=>a.cancel());
    const pending=!reducedMotion.matches && !enteredSections.has(title.closest('section').id) && title.getBoundingClientRect().bottom>0;
    title.classList.toggle('heading-pending',pending);
    if (pending) sectionObserver.observe(title);
  }
}
function activateTimers(root) {
  for (const mark of root.querySelectorAll('.timing[data-ssr-deadline]')) {
    const end = Number(mark.dataset.ssrDeadline);
    if (!Number.isFinite(end) || end <= now()) continue;
    const digits = document.createElement('span');
    digits.className = 'digits'; digits.dataset.until = String(end); digits.textContent = countdownText(end - now());
    const verb = mark.dataset.ssrVerb || (mark.dataset.ssrBoundary === 'end' ? '结束' : '开始');
    mark.replaceChildren('距'+verb+' ',digits);
    delete mark.dataset.ssrDeadline; delete mark.dataset.ssrBoundary;
  }
}
function mountHighlights() {
  highlightObserver?.disconnect();
  const grid = $('highlights')?.querySelector('.tile-grid');
  if (!grid) return;
  function packColumns() {
    if (!matchMedia('(min-width:735px)').matches) return;
    const cards = [...grid.children];
    const heights = cards.map(card => card.getBoundingClientRect().height);
    // Keep ranked DOM and tab order. Lift the next card in the shorter column by the accumulated height difference.
    let difference = 0;
    for (let i=0; i<cards.length; i+=2) {
      cards[i].style.setProperty('--highlight-offset',Math.min(0,difference)+'px');
      cards[i+1]?.style.setProperty('--highlight-offset',Math.min(0,-difference)+'px');
      difference += heights[i] - (heights[i+1] || 0);
    }
  }
  packColumns();
  highlightObserver = new ResizeObserver(packColumns);
  for (const card of grid.children) highlightObserver.observe(card,{box:'border-box'});
}
function mountPage(galleryState) {
  activateTimers(main);
  mountSectionHeadings();
  for (const image of main.querySelectorAll('.poster-hero .hero-img:not([data-landscape])')) syncHeroSize(image);
  mountHighlights();
  releaseGallery = mountGallery($('games'), {state:galleryState});
  // Older artwork records may omit image dimensions.
  for (const img of main.querySelectorAll('.gallery-img:not([data-fit])')) {
    const applyFit = () => { img.dataset.fit = galleryFit(img.naturalWidth,img.naturalHeight); };
    if (img.naturalWidth) applyFit();
    else img.addEventListener('load',applyFit,{once:true});
  }
  if (selected) mountOfficialMedia(main.querySelector('#detail-feature .category-media[data-game-kv]'),data.assets[selected],gameById.get(selected)?.name);
}
function render() {
  if (partialSeed) return;
  renderNav();
  document.title = 'HOYOPRO';
  const focus = describeFocus();
  const scroll = window.scrollY;
  const anchor = document.elementFromPoint(innerWidth * .5,Math.min(innerHeight - 5,135))?.closest('section[id]');
  const anchorY = anchor?.getBoundingClientRect().top;
  const galleryState = releaseGallery();
  unmountOfficialMedia();
  const chapterShown = Boolean(main.querySelector('.chapter-nav'));
  main.innerHTML = selected ? detailsPage() : home();
  $('footer').innerHTML = footer();
  if (building) {
    page.dataset.renderedSnapshot = data.overview.snapshotId;
    return;
  }
  if (chapterShown) main.querySelector('.chapter-nav')?.classList.add('already-entered');
  mountPage(galleryState);
  boundary = nextBoundary();
  if (scroll > 0 && anchor && $(anchor.id) && Number.isFinite(anchorY)) scrollDocumentTo(window.scrollY+$(anchor.id).getBoundingClientRect().top-anchorY);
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
  if (t >= boundary) {
    if (!partialSeed) { discardExpiredNews(data.detail,t); render(); return; }
    reconcilePublishedEnds(t);
    boundary = nextBoundary();
  }
  for (const el of document.querySelectorAll('[data-until]')) {
    if (partialSeed && Number(el.dataset.until)<=t) { el.closest('.timing')?.replaceChildren('已到公布时刻'); continue; }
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
  let workflowState = scheduleUnknown;
  function paint(status) {
    const sources = status ? items(status.sources).filter(s => !gameId || s.gameId === gameId) : gameId ? gameSources() : [];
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
      (records ? '<h3>官方来源</h3><ul class="source-list">' + records + '</ul>' : '<p class="muted">暂无已核实的来源状态记录。</p>') +
      (workflowApi ? external(data.workflowUrl,'前往 GitHub Actions 发起采集') : '<p class="dialog-note">仓库维护者可在 GitHub Actions 工作流中发起重新采集。</p>'),refresh);
  }
  paint(data.status || publishedStatus);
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
    ['游戏',gameById.get(e.gameId)?.name], ['类型',typeName(e)], ['当前状态',listedBanner(e,gameById.get(e.gameId),now()) ?
      bannerLabel(e,now(),bannerGroup(e,gameById.get(e.gameId),now(),[...eventById.values()])) : stateLabel(e,now())],
    ['时间适用范围',e.availabilityScope==='limited_rewards' ? '限时奖励' : e.availabilityScope==='permanent' ? '永久开放内容' : null],
    ['限时结束后',e.permanentContentNote],
    ['所属版本',e.startVersion && e.endVersion && e.startVersion!==e.endVersion ? e.startVersion+' 至 '+e.endVersion : e.version],
    ['适用服务器',e.server],['开始',timeLabel(e,'start',now())],[e.endIsExpected?'预计结束':'结束',timeLabel(e,'end',now())],
    ['UP 角色',names(e.upCharacters)],['UP 装备',names(e.upEquipment)],
    ['奖励',Array.isArray(e.rewards) ? names(e.rewards) : e.rewards || (e.eventType==='reward' && e.reward)],
    ['UP 邦布',names(e.upBangboo)],...bannerOptions(e),
    ['参与条件',e.conditions],['核实时间',e.lastVerifiedAt ? formatStamp(e.lastVerifiedAt) : null]
  ].filter(([,v]) => v && typeof v !== 'object');
  const art = verifiedEventArt(e) || eventArt(e);
  const artSource = art && items(e.editorialAssets).find(a => data.eventImages[a.url]?.src === art)?.sourceUrl;
  const evidence = e.sourceText && e.sourceText !== e.description;
  let code = '';
  const codes = [...new Set([e.code,...items(e.codes)].filter(Boolean))];
  if (codes.length && !e.isStale && timeState(e,now())==='active') code = codes.map(value => '<div class="redeem"><code>' + esc(value) + '</code><button type="button" class="text-link" data-copy="' + esc(value) + '">复制兑换码</button></div>').join('');
  const title = eventTitle(e);
  setDialog('event',title,(art ? sourceImg(art,title,'dialog-img') : '') + '<p class="event-timer">' + eventTiming(e) + '</p>' +
    (e.description ? '<p class="description">' + esc(e.description) + '</p>' : '') + code +
    '<dl class="facts">' + facts.map(([k,v]) => '<div><dt>' + k + '</dt><dd>' + esc(v) + '</dd></div>').join('') + '</dl>' +
    (e.isStale ? '<p class="warning">此记录可能已过期。</p>' : '') +
    (evidence ? '<details class="evidence"><summary>查看原文依据</summary><blockquote>' + esc(e.sourceText) + '</blockquote></details>' : '') +
    external(e.sourceUrl,'查看官方原文') +
    (artSource && artSource !== e.sourceUrl ? '<p>'+external(artSource,'查看配图原文')+'</p>' : '') +
    (e.supplyTableImageUrl ? '<p>'+external(e.supplyTableImageUrl,'查看官方补给时间表')+'</p>' : '') +
    (e.versionPeriodUpcoming && e.startConditionSourceUrl && e.startConditionSourceUrl!==e.sourceUrl ? '<p>'+external(e.startConditionSourceUrl,'查看当前版本依据')+'</p>' : '') +
    (e.startConditionMet && e.startConditionSourceUrl!==e.sourceUrl && e.startConditionSourceUrl ? '<p>'+external(e.startConditionSourceUrl,e.startCondition==='公测开服后'?'查看公测开服依据':'查看版本开放依据')+'</p>' : '') +
    (e.actualOpenSourceUrl && e.actualOpenSourceUrl!==e.sourceUrl ? '<p>'+external(e.actualOpenSourceUrl,'查看官方开服确认')+'</p>' : '') +
    (e.endConditionSourceUrl && e.endConditionSourceUrl!==e.sourceUrl ? '<p>'+external(e.endConditionSourceUrl,'查看版本时限依据')+'</p>' : ''),refresh);
}
function updateSchedule() {
  if (needFullLists()) return;
  const section = $('schedule');
  if (!section) return;
  const focus = describeFocus();
  section.outerHTML = scheduleArea();
  restoreFocus(focus);
}
function scrollDocumentTo(top) {
  const doc = document.scrollingElement || document.documentElement;
  const max = Math.max(0,doc.scrollHeight-document.documentElement.clientHeight);
  window.scrollTo({left:window.scrollX,top:Math.max(0,Math.min(top,max)),behavior:'instant'});
}
function toggleList(button,keyboard) {
  const group=button.closest('[data-page-list]');
  if (!group) return;
  const list=group.querySelector('.entries'), tail=group.querySelector('template').content;
  const limit=Number(group.dataset.limit), key=button.dataset.more;
  const collapse=button.getAttribute('aria-expanded') === 'true';
  const old=button.getBoundingClientRect(), previousTop=window.scrollY;
  const view=window.visualViewport;
  const min=(view?.offsetTop || 0)+document.querySelector('.global').offsetHeight+12;
  const max=(view?.offsetTop || 0)+(view?.height || innerHeight)-old.height-12;
  const targetY=Math.max(min,Math.min(old.top,max));

  cancelAnimationFrame(listFrame);
  page.classList.add('list-resizing');
  if (collapse) {
    const retained=list.children[limit-1], firstExtra=list.children[limit];
    if (!retained || !firstExtra) { page.classList.remove('list-resizing'); return; }
    // Move the viewport into the retained document before removing a long tail. WebKit can
    // otherwise keep a composited scroll position past the new bottom for multiple frames.
    const removedHeight=list.lastElementChild.getBoundingClientRect().bottom-retained.getBoundingClientRect().bottom;
    scrollDocumentTo(previousTop+old.top-removedHeight-targetY);
    const range=document.createRange();
    range.setStartBefore(firstExtra); range.setEndAfter(list.lastElementChild);
    tail.append(range.extractContents());
    ui.more.delete(key);
  } else {
    list.append(tail);
    ui.more.add(key);
    activateTimers(list);
  }
  button.setAttribute('aria-expanded',String(!collapse));
  button.innerHTML=moreLabel(!collapse,Number(group.dataset.total));
  if (collapse) {
    button.focus({preventScroll:true});
    scrollDocumentTo(window.scrollY+button.getBoundingClientRect().top-targetY);
  } else {
    if (keyboard) list.children[limit]?.querySelector('a[href],button')?.focus({preventScroll:true});
    scrollDocumentTo(previousTop);
  }
  listFrame=requestAnimationFrame(()=>{
    if (collapse && button.isConnected) {
      const rect=button.getBoundingClientRect();
      if (rect.top<min-1 || rect.top>max+1) scrollDocumentTo(window.scrollY+rect.top-targetY);
    }
    page.classList.remove('list-resizing');
  });
}
function needFullLists() {
  if (data.overview && !partialSeed) return false;
  pendingList=true;
  load();
  return true;
}
function runTicker() {
  if (building) return;
  clearInterval(ticker);
  if (!document.hidden) {
    tick();
    ticker = setInterval(tick,1000);
    if (data.overview && Date.now()-lastChecked >= 300000) load();
  }
}
document.addEventListener('click',e => {
  // Outside the inset ::backdrop the modal's inert document targets <html>.
  if (panel.open && (e.target === panel || e.target === page)) { panel.close(); return; }
  const record=e.target.closest('a[data-event]');
  if (record) {
    if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || !eventById.has(record.dataset.event)) return;
    e.preventDefault(); openEvent(record.dataset.event); return;
  }
  const statusLink=e.target.closest('a[data-status]');
  if (statusLink) {
    if (!data.overview || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    e.preventDefault(); openStatus(); return;
  }
  const button = e.target.closest('button'); if (!button) return;
  const a = button.dataset;
  if ('event' in a) openEvent(a.event);
  else if ('status' in a && data.overview) openStatus();
  else if ('close' in a) panel.close();
  else if ('refresh' in a) load(true);
  else if ('tab' in a) { ui.schedule = a.tab; updateSchedule(); }
  else if ('more' in a) toggleList(button,e.detail === 0);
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
    syncHeroSize(image);
    const stage = image.closest('.poster-hero');
    const ratio = image.naturalWidth / image.naturalHeight;
    stage.classList.toggle('wide-poster',ratio>=1.7);
    stage.classList.toggle('slim-poster',ratio>3.5);
  }
},true);
document.addEventListener('error',e => {
  const el = e.target;
  if (el instanceof HTMLImageElement && el.matches('.game-wordmark,.gallery-wordmark')) {
    failedImages.add(el.getAttribute('src').split('/').pop());
    el.remove();
    return;
  }
  if (!(el instanceof HTMLImageElement) || !el.matches('.hero-img,.tile-img,.dialog-img,.category-img,.gallery-img')) return;
  const src = el.dataset.artKey || el.getAttribute('src');
  if (src) failedImages.add(src);
  if (el.matches('.hero-img')) {
    const host = el.closest('.hero');
    const event = eventById.get(host.dataset.eventId), alternative = verifiedEventArt(event);
    if (alternative) {
      changeTheme(host,alternative);
      el.parentElement.innerHTML=sourceImg(alternative,eventTitle(event),'hero-img',!host.classList.contains('secondary-feature'));
      return;
    }
    changeTheme(host,null);
    host.classList.remove('with-art','poster-hero','wide-poster');
    host.classList.add('text-hero');
    el.parentElement.remove();
  }
  else if (el.matches('.category-img')) {
    const g=gameById.get(selected), fallback=gameArt(g), frame=el.closest('.category-media');
    if (frame && fallback && fallback!==src) {
      changeTheme(frame.closest('.category-feature'),fallback);
      frame.dataset.gameKv='';
      frame.innerHTML=sourceImg(fallback,g.name+'官方主视觉','category-img',true);
      mountOfficialMedia(frame,data.assets[selected],g.name);
    } else if (frame) { changeTheme(frame.closest('.category-feature'),null); frame.remove(); }
  }
  else if (el.matches('.gallery-img')) {
    const host=el.closest('.gallery-item');
    changeTheme(host,null);
    host.classList.add('name-only');
    el.closest('.gallery-picture')?.remove();
  }
  else if (el.matches('.tile-img')) {
    const card=el.closest('.highlight-card');
    if (card) {
      const event=eventById.get(card.dataset.eventId), alternative=verifiedEventArt(event);
      if (alternative) {
        changeTheme(card,alternative);
        el.parentElement.innerHTML=sourceImg(alternative,'','tile-img');
        return;
      }
      changeTheme(card,null);card.classList.remove('art-tile');card.classList.add('text-tile');
    }
    el.closest('.tile-art')?.remove();
  }
  else el.remove();
},true);
document.addEventListener('visibilitychange',runTicker);
reducedMotion.addEventListener('change',mountSectionHeadings);
let headingResizeFrame = 0;
window.addEventListener('resize',()=>{
  if (!selected || headingResizeFrame) return;
  headingResizeFrame=requestAnimationFrame(()=>{ headingResizeFrame=0; mountSectionHeadings(); });
});
window.addEventListener('pageshow',runTicker);
if (!building) {
  for (const mark of main.querySelectorAll('.game-wordmark,.gallery-wordmark')) {
    if (mark.complete && !mark.naturalWidth) {
      failedImages.add(mark.getAttribute('src').split('/').pop());
      mark.remove();
    }
  }
  attachPublishedPage();
  setInterval(() => { if (!document.hidden && Date.now()-lastChecked >= 300000) load(); }, 60000);
  runTicker();
}
load();
