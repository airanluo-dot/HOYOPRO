/* Produce GitHub Pages documents from the same front-end templates and verified
 * snapshot as the browser. All browser requests are intercepted inside this process. */
'use strict';
const { chromium } = require('playwright');
const fs = require('node:fs/promises');
const path = require('node:path');
const { gzipSync } = require('node:zlib');
const { createHash } = require('node:crypto');
const assert = require('node:assert/strict');

const ROOT = path.resolve(__dirname, '..');
const PUBLIC = path.join(ROOT, 'public');
const ORIGIN = 'http://prerender.invalid';
const PREFIX = '/project/';
const MIME = {
  '.js':'text/javascript', '.mjs':'text/javascript', '.json':'application/json', '.css':'text/css',
  '.svg':'image/svg+xml', '.webp':'image/webp', '.png':'image/png', '.ico':'image/x-icon',
  '.mp4':'video/mp4', '.webmanifest':'application/manifest+json'
};
const JSON_FILE = file => fs.readFile(path.join(PUBLIC,file), 'utf8').then(JSON.parse);
const select = (obj, keys) => Object.fromEntries(keys.filter(k=>obj?.[k] !== undefined).map(k=>[k,obj[k]]));
const safeJSON = value => JSON.stringify(value).replace(/[<>&\u2028\u2029]/g, ch=>'\\u'+ch.charCodeAt(0).toString(16).padStart(4,'0'));
const routeFor = id => id ? './games/'+id+'/' : './';
const headerKeys = ['schemaVersion','snapshotId','generatedAt','lastVerifiedAt'];
const gameKeys = ['id','name','lifecycle','officialUrl','health','lastVerifiedAt','supportedTypes','currentVersion','currentVersionName','currentVersionStale','versionSourceUrl','versionServer'];
const recordKeys = ['eventId','id','gameId','eventType','title','description','version','versionName','server','timezone','startTime','endTime','startDate','endDate','startTimePrecision','endTimePrecision','startTimeConfidence','endTimeConfidence','startCondition','startConditionMet','startConditionServer','timeRange','isStale','status','priority','requiresConfirmation','actualOpenConfirmed','actualOpenSourceUrl','sourceUrl','sourceText','availabilityScope','permanentContentNote','startEvidenceState','endEvidenceState','endedByRule','versionPeriodActive','limitedToVersion','endCondition','endConditionSourceUrl','startConditionSourceUrl','calendarYearBasis','originalTimeText','endIsExpected','expectedEndTime','milestoneKind','phase','selectableCharacters','selectableEquipment','selectableEquipmentGroups','selectableEquipmentCount','choicePoolItems','supplyTableImageUrl','bannerFamilyScope','bannerFamilyNote','bannerAnnounced','startAfterDate','availableCharacters','availableEquipment','availableBangboo','upBangboo','windowEvidenceUrl','windowEvidenceText','editorialAssets','upCharacters','upEquipment','code','codes','reward','rewards','conditions','publishedAt','lastVerifiedAt'];

function pageSeed(snapshot, detail, ids) {
  const {overview, catalogue, status, assets, eventImages, deploy} = snapshot;
  const header = select(overview, headerKeys);
  const keep = e => ids.has(e.eventId || e.id);
  const thin = e => {
    const record = select(e, recordKeys);
    // Reserve long-form descriptions and audit trails for the full JSON shard.
    for (const key of ['description','sourceText']) if (record[key]?.length > 380) record[key] = record[key].slice(0,379)+'…';
    return record;
  };
  const games = overview.games.map(g=>({...select(g,gameKeys),events:[]}));
  const homeRecords = detail ? [] : catalogue.events.filter(keep).map(thin);
  const bannerVersions = new Set(detail?.events.filter(e=>e.eventType==='banner' && keep(e)).map(e=>e.version).filter(Boolean));
  const detailRecords = detail ? detail.events.filter(e=>keep(e) || (bannerVersions.has(e.version) && e.status==='upcoming' &&
    (e.eventType==='maintenance' || e.milestoneKind==='version_launch'))).map(thin) : [];
  return {
    partial:true, overview:{...header,health:overview.health,games,featured:[],starting:[],ending:[]},
    catalogue:detail ? null : {...header,events:homeRecords},
    detail:detail ? {...header,game:select(detail.game,gameKeys),events:detailRecords,
      announcements:detail.announcements.filter(keep).map(thin),sources:detail.sources} : null,
    assets,eventImages,deploy,status
  };
}

// Capture static semantics, not pointer/scroll state or clocks observed by Chromium.
function freezeDocument({route, snapshotId, records, canonicalPage, versions}) {
  const doc = document.documentElement.cloneNode(true);
  const q = selector => doc.querySelector(selector);
  if (!q('#hero-title') || q('main .boot') || q('main [data-gallery-clone]')) throw new Error('Unready or interactive render captured');
  const tails = [...doc.querySelectorAll('template')].map(el=>el.content);
  const all = selector => [doc,...tails].flatMap(root=>[...root.querySelectorAll(selector)]);
  // Collapsed tail anchors work natively. Only visible records require immediate JS detail handlers.
  const bannerTailLinks=[...doc.querySelectorAll('#banners template[data-page-tail]')].flatMap(t=>[...t.content.querySelectorAll('[data-event]')]);
  const ids = [...new Set([...doc.querySelectorAll('[data-event]'),...bannerTailLinks].map(el=>el.dataset.event).filter(Boolean))];
  const beijing = stamp => new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).format(new Date(stamp)).replaceAll('/','.');
  for (const a of all('[href^="#"]')) a.setAttribute('href', route+a.getAttribute('href'));
  for (const el of all('[data-event]')) {
    const row = records[el.dataset.event];
    if (row && /^https:\/\//.test(row.sourceUrl || '') && el.tagName === 'BUTTON') {
      const anchor = document.createElement('a');
      anchor.className=el.className;anchor.dataset.event=el.dataset.event;anchor.href=row.sourceUrl;
      anchor.target='_blank';anchor.rel='noopener noreferrer';anchor.innerHTML=el.innerHTML;el.replaceWith(anchor);
    }
  }
  for (const digits of all('[data-until]')) {
    const clock = digits.closest('.timing') || digits;
    const value = Number(digits.dataset.until);
    if (!Number.isFinite(value)) throw new Error('Invalid countdown');
    const end = clock.textContent.includes('结束');
    const time = document.createElement('time');
    time.setAttribute('datetime',new Date(value).toISOString());time.textContent=beijing(value);
    clock.replaceChildren(document.createTextNode(end ? '结束于 ' : '开始于 '),time);
    clock.dataset.ssrDeadline=String(value);clock.dataset.ssrBoundary=end?'end':'start';
  }
  for (const el of all('.timing')) {
    if (el.childNodes.length===1 && el.firstChild.nodeType===Node.TEXT_NODE)
      el.textContent=el.textContent.replace(/（(?:今天|明天|昨天|\d+\s*天[前后])）/g,'');
  }
  for (const el of all('.feature-time')) {
    if (!/^(今天|明天|昨天|\d+\s*天[前后])$/.test(el.textContent.trim())) continue;
    const row=records[el.closest('section')?.querySelector('[data-event]')?.dataset.event];
    if (row?.startDate) {
      const time=document.createElement('time');time.dateTime=row.startDate;time.textContent=row.startDate+' 开始';el.replaceChildren(time);
    }
  }
  for (const el of all('.heading-pending, .already-entered')) el.classList.remove('heading-pending','already-entered');
  for (const el of all('main[inert], footer[inert], #global-nav[inert]')) el.removeAttribute('inert');
  const dialog=q('#panel');
  if (dialog) dialog.removeAttribute('open');
  q('#panel-body')?.replaceChildren();
  q('#notice')?.setAttribute('hidden','');
  q('#notice')?.replaceChildren();
  q('#footer [data-refresh]')?.removeAttribute('disabled');
  doc.classList.remove('nav-ready','nav-locked');
  doc.querySelector('header.global')?.removeAttribute('inert');
  doc.removeAttribute('data-build');doc.removeAttribute('data-rendered-snapshot');
  const entry=q('head script[type="module"][src]');
  const map={imports:{}};
  for(const [name,version] of Object.entries(versions)) {
    if(name.endsWith('.mjs')) map.imports['./'+name]='./'+name+'?v='+version;
  }
  const mapping=document.createElement('script');mapping.type='importmap';
  mapping.textContent=JSON.stringify(map);entry.before(mapping);
  for(const el of [entry,...all('head link[rel="stylesheet"]')]) {
    const attr=el===entry?'src':'href', url=el.getAttribute(attr);
    const key=url.replace(/^\.\//,'');
    if(versions[key]) el.setAttribute(attr,url+'?v='+versions[key]);
  }
  doc.dataset.prerendered=snapshotId;
  const head=q('head');
  if (q('title')?.textContent !== 'HOYOPRO') throw new Error('Unexpected browser title');
  const og=q('meta[property="og:title"]');if (og) og.content='HOYOPRO';
  let canonical=q('link[rel="canonical"]');
  if (!canonical){canonical=document.createElement('link');canonical.rel='canonical';head.append(canonical);}
  canonical.setAttribute('href',canonicalPage);
  return {markup:doc.outerHTML,ids};
}

function snapshotRecordMap(catalogue, detail) {
  const records=detail ? [...detail.events,...detail.announcements] : catalogue.events;
  return Object.fromEntries(records.map(e=>[e.eventId || e.id,select(e,['sourceUrl','startDate'])]));
}

// Match the reference lockup's visual area (1.60 squared line heights).
// Measure once at publication so the first paint and hydrated title agree.
async function sizeWordmark(image) {
  await image.decode();
  const canvas = document.createElement('canvas');
  const sample = 256 / Math.max(image.naturalWidth, image.naturalHeight);
  canvas.width = Math.max(1, Math.round(image.naturalWidth * sample));
  canvas.height = Math.max(1, Math.round(image.naturalHeight * sample));
  const ctx = canvas.getContext('2d');
  ctx.drawImage(image, 0, 0, canvas.width, canvas.height);
  const pixels = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
  const fullColor = document.documentElement.dataset.wordmarkInk === 'color';
  let ink = 0, left = canvas.width, right = -1, top = canvas.height, bottom = -1;
  for (let y = 0; y < canvas.height; y++) {
    for (let x = 0; x < canvas.width; x++) {
      const i = (y * canvas.width + x) * 4;
      const alpha = pixels[i + 3] / 255;
      // Dark shadows in full-color art carry less weight than its lettering.
      const brightness = fullColor ? (0.21 * pixels[i] + 0.72 * pixels[i + 1] + 0.07 * pixels[i + 2]) / 255 : 1;
      ink += alpha * (0.35 + 0.65 * brightness);
      if (alpha < 0.1) continue;
      left = Math.min(left, x); right = Math.max(right, x);
      top = Math.min(top, y); bottom = Math.max(bottom, y);
    }
  }
  if (right < left) return;
  // Thin lettering still occupies the space between its strokes.
  const bounds = (right - left + 1) * (bottom - top + 1);
  const area = (0.8 * ink + 0.2 * bounds) / canvas.height ** 2;
  const scale = Math.min(1.8, Math.sqrt(1.60 / area));
  document.documentElement.style.setProperty('--wordmark-scale', scale.toFixed(2));
}

async function main() {
  const template=await fs.readFile(path.join(ROOT,'templates/page.html'),'utf8');
  const wordmarks=JSON.parse(await fs.readFile(path.join(ROOT,'config/wordmarks.json'),'utf8'));
  const [overview,catalogue,status,assets,eventImages,deploy]=await Promise.all([
    'data/v1/overview.json','data/v1/events.json','data/v1/status.json','assets/games.json','assets/events.json','deployment.json'
  ].map(JSON_FILE));
  const snapshot={overview,catalogue,status,assets,eventImages,deploy};
  const ids=overview.games.map(g=>g.id);
  assert(ids.length===10 && new Set(ids).size===10 && ids.every(id=>/^[a-z][a-z0-9_-]+$/.test(id)));
  for(const shard of [overview,catalogue,status]) assert(shard.schemaVersion===1 && shard.snapshotId===overview.snapshotId);
  const details=await Promise.all(ids.map(id=>JSON_FILE('data/v1/games/'+id+'/index.json')));
  details.forEach((detail,i)=>assert(detail.snapshotId===overview.snapshotId && detail.game.id===ids[i]));
  const options={headless:true};
  if (process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE) options.executablePath=process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE;
  const browser=await chromium.launch(options);
  // Identical input snapshots must yield the same offline presentation, even on a later day.
  const started=new Date(overview.generatedAt);
  assert(Number.isFinite(started.getTime()),'Snapshot generation time is unavailable');
  const ready=[];
  const fileCache=new Map();
  const versions={};
  for(const name of (await fs.readdir(PUBLIC)).filter(n=>/^[-a-z0-9]+\.(?:m?js|css)$/.test(n)).sort()) {
    const filename=path.join(PUBLIC,name), body=await fs.readFile(filename);
    fileCache.set(filename,Promise.resolve(body));
    versions[name]=createHash('sha256').update(body).digest('hex').slice(0,16);
  }
  async function capture(id,detail) {
    const route=routeFor(id);
    const base=id?'../../':'./';
    const mark=wordmarks[id];
    if(mark) {
      assert(/^[a-z0-9-]+\.(?:webp|png|svg)$/.test(mark.file) && ['light','dark','color'].includes(mark.ink));
      await fs.access(path.join(PUBLIC,'wordmarks',mark.file));
    }
    const markAttrs=mark ? ' data-wordmark="'+mark.file+'" data-wordmark-ink="'+mark.ink+'"' : '';
    const shell=template.replace('__WORDMARK_ATTR__',markAttrs).replaceAll('__GAME_ID__',id).replaceAll('__BASE_HREF__',base).replaceAll('__ROUTE_HREF__',route).replaceAll('__GAME_IDS_JSON__',safeJSON(ids));
    const page=await browser.newPage({viewport:{width:1440,height:900},locale:'zh-CN',timezoneId:'Asia/Shanghai',reducedMotion:'reduce',serviceWorkers:'block'});
    const problems=[];
    page.on('pageerror',e=>problems.push(e.message));
    try{
      await page.clock.setFixedTime(started);
      await page.addInitScript(()=>{
        // Build-time network isolation is not evidence that a remote poster failed on the visitor's device.
        window.addEventListener('error', e=>{
          if(e.target instanceof HTMLImageElement && new URL(e.target.currentSrc || e.target.src,document.baseURI).origin!==location.origin) e.stopImmediatePropagation();
        },true);
      });
      const startURL=ORIGIN+PREFIX+route.slice(2);
      await page.route('**/*',async request=>{
        try {
          const req=request.request(), url=new URL(req.url());
          if(url.origin!==ORIGIN || !url.pathname.startsWith(PREFIX)) return request.abort();
          if(req.resourceType()==='document')
            return request.fulfill({status:200,contentType:'text/html; charset=utf-8',body:shell});
          const rel=decodeURIComponent(url.pathname.slice(PREFIX.length));
          const filename=path.resolve(PUBLIC,rel);
          if(!filename.startsWith(PUBLIC+path.sep) || !MIME[path.extname(rel)]) return request.abort();
          if(!fileCache.has(filename)) fileCache.set(filename,fs.readFile(filename));
          const body=await fileCache.get(filename);
          return request.fulfill({status:200,contentType:MIME[path.extname(rel)],body});
        }catch{await request.abort().catch(()=>{});}
      });
      await page.goto(startURL,{waitUntil:'domcontentloaded',timeout:15000});
      await page.waitForFunction(key=>document.documentElement.dataset.renderedSnapshot===key,overview.snapshotId,{timeout:15000});
      if (mark) await page.locator('.game-wordmark').evaluate(sizeWordmark);
      await page.evaluate(async()=>{
        // Poster aspect classes must depend on the same file on every render, regardless of decode timing.
        await Promise.all([...document.querySelectorAll('.poster-hero .hero-img')].map(async image=>{
          if (new URL(image.currentSrc || image.src,document.baseURI).origin!==location.origin) return;
          const loading=image.getAttribute('loading');
          image.loading='eager';
          try {
            await image.decode();
            const ratio=image.naturalWidth/image.naturalHeight, section=image.closest('.poster-hero');
            section.classList.toggle('wide-poster',ratio>=1.7);
            section.classList.toggle('slim-poster',ratio>3.5);
          } finally {
            if(loading===null) image.removeAttribute('loading'); else image.setAttribute('loading',loading);
          }
        }));
      });
      const result=await page.evaluate(freezeDocument,{route,snapshotId:overview.snapshotId,records:snapshotRecordMap(catalogue,detail),canonicalPage:route,versions});
      if(problems.length) throw new Error(problems.join('\n'));
      const seed=pageSeed(snapshot,detail,new Set(result.ids));
      const script='<script type="application/json" id="page-data">'+safeJSON(seed)+'</script>';
      const markup='<!doctype html>\n'+result.markup.replace('</body>',()=>script+'\n</body>')+'\n';
      assert(!markup.includes('data-build="prerender"') && !markup.includes('class="boot"') && !markup.includes('__GAME_ID__'));
      assert(!markup.includes(ORIGIN),'A virtual build URL leaked into published HTML');
      assert((markup.match(/id="page-data"/g)||[]).length===1);
      return {filename:path.join(PUBLIC,id?'games/'+id+'/index.html':'index.html'),markup};
    }finally{await page.close();}
  }
  try{
    const pages=[['',null],...ids.map((id,i)=>[id,details[i]])];
    for(let i=0;i<pages.length;i+=3) ready.push(...await Promise.all(pages.slice(i,i+3).map(args=>capture(...args))));
  }finally{await browser.close();}
  assert.equal((await JSON_FILE('data/v1/overview.json')).snapshotId,overview.snapshotId,'Snapshot changed during rendering');
  for(const [name,version] of Object.entries(versions)) {
    const current=await fs.readFile(path.join(PUBLIC,name));
    assert.equal(createHash('sha256').update(current).digest('hex').slice(0,16),version,'Site code changed during rendering, rerun');
  }
  // Publish only after all outputs and the current source batch are verified. Keep
  // backups outside the public directory so a local rename failure can be rolled back.
  const staging=await fs.mkdtemp(path.join(ROOT,'.render-pages-'));
  const installed=[];
  try{
    for(const [index,page] of ready.entries()){
      page.next=path.join(staging,index+'.next');page.backup=path.join(staging,index+'.previous');
      await fs.writeFile(page.next,page.markup);
      try{await fs.copyFile(page.filename,page.backup);}
      catch(error){if(error.code!=='ENOENT') throw error;page.backup=null;}
      await fs.mkdir(path.dirname(page.filename),{recursive:true});
    }
    for(const page of ready){await fs.rename(page.next,page.filename);installed.push(page);}
  }catch(error){
    for(const page of installed.reverse()){
      if(page.backup) await fs.rename(page.backup,page.filename);
      else await fs.rm(page.filename,{force:true});
    }
    throw error;
  }finally{await fs.rm(staging,{recursive:true,force:true});}
  console.log('Prerendered '+ready.length+' pages, snapshot '+overview.snapshotId+'. Largest compressed response '+Math.ceil(Math.max(...ready.map(p=>gzipSync(p.markup).length))/1024)+' KiB.');
}
main().catch(error=>{console.error(error);process.exitCode=1;});
