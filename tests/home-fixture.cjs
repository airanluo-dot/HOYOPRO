// All fixtures are intercepted in the browser. No simulated record is published by the collector.
const fs = require('node:fs/promises');
const path = require('node:path');
const assert = require('node:assert/strict');
const fixedTime = '2030-02-05T04:00:00.000Z';
const ms = Date.parse(fixedTime), hour = 3600000;
const instant = offset => new Date(ms+offset*hour).toISOString();
const header = {schemaVersion:1,snapshotId:'f10aaed38b76a419de239b0f',generatedAt:fixedTime,lastVerifiedAt:fixedTime};
const palette = {seed:'#6487af',background:'#bcdaff',foreground:'#14202f',link:'#294e72',dark:false};
const warm = {seed:'#d7a566',background:'#ffe3bf',foreground:'#2c2116',link:'#65410f',dark:false};
const source = id=>'https://fixture.invalid/notices/'+id;
const original = id=>'https://fixture.invalid/art/'+id+'.webp';
const address = id=>'assets/test-'+id+'.webp';
const localImage=(id,theme=palette)=>({src:address(id),small:address(id),theme,hasText:true});
function event(id,gameId,title,priority,startHours,endHours) {
  return {
    eventId:id,gameId,title,priority,eventType:'banner',description:title,sourceUrl:source(id),
    startTime:instant(startHours),endTime:instant(endHours),startTimePrecision:'minute',endTimePrecision:'minute',
    startTimeConfidence:'official',endTimeConfidence:'official',assets:[],editorialAssets:[],
    status:startHours>0 ? 'upcoming':'active',isStale:false,lastVerifiedAt:fixedTime
  };
}
function association(e,image) {
  return {url:original(image),sourceUrl:e.sourceUrl,method:'section_heading',evidence:e.title};
}
async function installHomeFixture(page) {
  await page.clock.setFixedTime(new Date(fixedTime));
  const root = path.join(__dirname,'../public');
  const registry=JSON.parse(await fs.readFile(path.join(root,'data/v1/games.json'))).games;
  const games=registry.map(g=>({id:g.id,name:g.name,officialUrl:g.officialUrl,lifecycle:g.lifecycle,detailSections:g.detailSections,currentVersion:null,currentVersionName:null,health:'ok',lastVerifiedAt:fixedTime,latestAnnouncement:null,events:[]}));
  const a=event('fixture-release',games[0].id,'版本更新已开启',0,-12,36);
  a.eventType='version';
  const b=event('fixture-feature',games[1].id,'第二期活动跃迁',1,-12,9);
  const c=event('fixture-same-game',games[0].id,'另一项已核实的限时活动',1,-6,3);
  const foreign=event('fixture-crosslisted',games[2].id,'即将开启的官方活动',1,48,72);
  const raw=event('fixture-uncorroborated',games[3].id,'已公布的下一项日程',1,72,96);
  const incidental=event('fixture-incidental',games[4].id,'普通公告',3,-2,12);
  const ended=event('fixture-ended',games[5].id,'截止窗口已经过去',0,-24,-2);
  const distant=event('fixture-distant',games[0].id,'已公布的远期日程',0,24*30,24*31);
  a.editorialAssets=['secondary','narrow','preferred'].map(id=>association(a,id));
  a.assets=a.editorialAssets.map(({url})=>({url,alt:a.title}));
  c.editorialAssets=['narrow','preferred'].map(id=>association(c,id));
  b.editorialAssets=[association(b,'secondary')];b.assets=[{url:original('secondary'),alt:b.title}];
  foreign.editorialAssets=[association(foreign,'secondary')];
  raw.assets=[{url:original('preferred'),alt:raw.title}];
  const all=[a,b,c,foreign,raw,incidental,ended,distant];
  for(const game of games) game.events=all.filter(record=>record.gameId===game.id);
  const maps=Object.fromEntries(games.map(g=>{
    const kv=localImage('game-'+g.id);
    return [g.id,{...kv,gallerySrc:kv.src,gallerySmall:kv.small}];
  }));
  // An archived image may exist although no current game KV has been verified.
  maps[games.at(-1).id].gallerySrc=null;
  maps[games.at(-1).id].gallerySmall=null;
  maps.starrail.motion=maps.tears.motion={src:'assets/test-paired.mp4',source:'https://fixture.invalid/paired-film'};
  const editorial={
    [original('preferred')]:{...localImage('preferred'),eventIds:[a.eventId,c.eventId],preferredFor:[a.eventId,c.eventId]},
    [original('narrow')]:{...localImage('narrow'),eventIds:[a.eventId,c.eventId],preferredFor:[]},
    [original('secondary')]:{...localImage('secondary',warm),eventIds:[b.eventId],preferredFor:[b.eventId]}
  };
  const overview={...header,games,featured:[a,b],starting:[],ending:[],health:'ok'};
  const respond=(r,json)=>r.fulfill({contentType:'application/json',headers:{Date:new Date(ms).toUTCString()},body:JSON.stringify(json)});
  await page.route('**/data/v1/overview.json',r=>respond(r,overview));
  await page.route('**/data/v1/events.json',r=>respond(r,{...header,events:all}));
  await page.route('**/assets/games.json',r=>respond(r,maps));await page.route('**/assets/events.json',r=>respond(r,editorial));
  await page.route('**/data/v1/games/*/index.json',r=>{
    const id=new URL(r.request().url()).pathname.split('/').at(-2),g=games.find(g=>g.id===id);
    return respond(r,{...header,game:g,events:g.events,announcements:[],sources:[]});
  });
  const bytes={normal:await fs.readFile(path.join(__dirname,'visual/art.webp')),wide:await fs.readFile(path.join(__dirname,'fixtures/editorial-wide.webp')),
    paired:await fs.readFile(path.join(__dirname,'fixtures/paired-poster.webp')),strip:await fs.readFile(path.join(__dirname,'fixtures/editorial-strip.webp')),portrait:await fs.readFile(path.join(__dirname,'fixtures/editorial-portrait.webp'))};
  await page.route(/\/assets\/test-[\w-]+\.webp(?:\?.*)?$/,r=>{
    const name=new URL(r.request().url()).pathname.split('/').at(-1);
    const file=name==='test-secondary.webp'?'wide':name==='test-narrow.webp'?'strip':name==='test-game-ggz.webp'?'portrait': ['test-game-tears.webp','test-game-starrail.webp'].includes(name)?'paired':'normal';
    return r.fulfill({contentType:'image/webp',body:bytes[file]});
  });
  await page.route('**/assets/test-paired.mp4',r=>r.fulfill({contentType:'video/mp4',path:path.join(__dirname,'fixtures/paired-motion.mp4')}));
  return {games,maps,editorial,expected:[c,foreign,raw].map(e=>e.eventId),a,b,c,foreign,raw,address};
}
async function assertGameGallery(page,games,art) {
  const slides=page.locator('#games .gallery-item:not([data-gallery-clone])');
  assert.equal(await slides.count(),games.length);
  assert.deepEqual(await slides.evaluateAll(items=>items.map(item=>item.textContent.trim())),games.map(g=>g.name));
  for(const [i,g] of games.entries()){
    const link=slides.nth(i).locator('a');
    assert.equal(await link.count(),1);
    assert.ok(new URL(await link.evaluate(a=>a.href)).pathname.endsWith('/games/'+g.id+'/'));
    assert.equal(await link.getAttribute('aria-label'),g.name);
    const title=link.locator('h3 .gallery-wordmark');
    if (require('../config/wordmarks.json')[g.id]) assert.equal(await title.getAttribute('src'),'./wordmarks/'+g.id+'.svg');
    else assert.equal(await link.locator('h3').innerText(),g.name);
    if (art) {
      const image=link.locator('.gallery-img'), expected=art[g.id]?.gallerySrc;
      assert.equal(await image.count(),expected ? 1:0,g.name+' must only show its verified current KV.');
      if(expected) assert.equal(await image.getAttribute('data-art-key'),expected);
    }
  }
}
module.exports={installHomeFixture,assertGameGallery};
