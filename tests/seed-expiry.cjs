// All full API shards are unavailable. First verify a real published window, then exercise
// a deliberately small, reproducible mix of visible/tail, day-only and estimated boundaries.
const assert = require('node:assert/strict');

function attachScenario({baseTime,day,home}) {
  const el=document.getElementById('page-data'), seed=JSON.parse(el.textContent);
  const game=home ? seed.overview.games[0] : seed.detail.game;
  const exact=baseTime+4000, later=baseTime+60000, wholeDay=24*3600000;
  const event=(id,title,cutoff)=>({
    eventId:id,gameId:game.id,eventType:'activity',title,description:title,sourceUrl:game.officialUrl,
    priority:1,status:'active',startTime:new Date(baseTime-wholeDay).toISOString(),startTimePrecision:'minute',
    startTimeConfidence:'official',endTime:new Date(cutoff).toISOString(),endTimePrecision:'second',endTimeConfidence:'official'
  });
  const cover=(stage,item,cutoff)=>{
    stage.dataset.eventId=item.eventId;
    stage.dataset.gameArt=item.gameId;
    stage.dataset.publishedEnd=String(cutoff);
    const copy=stage.querySelector('.hero-record,.category-story,h2');
    if(copy)copy.textContent=item.title;
  };
  if(home) {
    const primary=document.querySelector('main .hero:not(.secondary-feature)');
    let secondary=document.querySelector('main .secondary-feature');
    if(!secondary) {
      secondary=primary.cloneNode(true);
      secondary.classList.add('secondary-feature');
      secondary.querySelector('#hero-title')?.removeAttribute('id');
      primary.after(secondary);
    }
    const first=event('offline-story-one','限时重点一',exact);
    const next=event('offline-story-two','限时重点二',later);
    cover(primary,first,exact);cover(secondary,next,later);
    const launchDay=new Date(Date.parse(day)+wholeDay).toISOString().slice(0,10);
    const release={eventId:'offline-version',gameId:'zzz',eventType:'version',milestoneKind:'version_launch',
      priority:0,status:'upcoming',startDate:launchDay,startTimePrecision:'day',startTimeConfidence:'official',
      title:'3.4版本「长日终尽」上线',requiresConfirmation:true};
    const card=document.createElement('article');
    card.className='highlight-card';card.dataset.eventId=release.eventId;
    card.innerHTML='<p class="tile-timing"><span class="timing">'+launchDay+' 上线</span></p>';
    document.querySelector('#highlights').append(card);
    const agenda=document.createElement('ul');
    agenda.innerHTML='<li data-version-launch-day="'+launchDay+'"><span class="timing">'+launchDay+' 上线</span></li>';
    document.querySelector('#schedule').append(agenda);
    seed.overview.featured=[first,next,release];
    el.textContent=JSON.stringify(seed);
    return;
  }
  const row=(id,cutoff,maintenance=false)=>{
    const li=document.createElement('li');
    li.className='entry';li.dataset.fixture=id;li.dataset.publishedEnd=String(cutoff);
    if(maintenance)li.setAttribute('data-open-unconfirmed','');
    const link=document.createElement('a');link.href=game.officialUrl;link.dataset.event=id;link.textContent=id;
    const wrap=document.createElement('div');wrap.className='entry-time';
    const line=document.createElement('span');line.className='timing';line.textContent='已公布的边界';wrap.append(line);
    li.append(link,wrap);return li;
  };
  const host=document.getElementById('activities');
  // Keep the exact pagination wrapper and controls emitted by the current renderer.
  const group=document.querySelector('[data-page-list]').cloneNode(true);
  group.dataset.pageList='activities';group.dataset.limit='2';group.dataset.total='6';
  const list=group.querySelector('.entries'), tail=group.querySelector('template[data-page-tail]');
  const toggle=group.querySelector('[data-more]');toggle.dataset.more='activities';
  toggle.setAttribute('aria-expanded','false');toggle.textContent='显示全部 6 项';toggle.hidden=false;
  list.replaceChildren(row('visible-expires',exact),row('kept-a',later+wholeDay));
  const oldNews=row('missing-record-in-tail',later);
  oldNews.dataset.displayUntil=String(exact);
  tail.content.replaceChildren(oldNews,row('calendar-day',day),
    row('kept-b',later+wholeDay),row('kept-c',later+wholeDay));
  host.replaceChildren(host.querySelector('.section-head').cloneNode(true),group);
  let other=document.getElementById('other');
  if(!other){other=document.createElement('section');other.id='other';document.getElementById('progress').append(other);}
  const maintenance=document.createElement('ul');maintenance.className='entries';
  maintenance.append(row('maintenance-estimate',exact,true));other.append(maintenance);
  const notice=document.createElement('li');
  notice.dataset.displayUntil=String(exact);notice.textContent='刚满九周的公告';
  document.querySelector('#announcements .entries').append(notice);
  const feature=event('offline-detail-feature','示例焦点即将截止',exact);
  cover(document.getElementById('detail-feature'),feature,exact);
  const banner={...event('offline-banner','时限祈愿',baseTime+18000),eventType:'banner',startTime:new Date(exact).toISOString()};
  seed.detail.events.push(feature,event('visible-expires','前台限时活动',exact),banner);
  // There is intentionally no catalogue record for the truncated tail and date-only rows.
  el.textContent=JSON.stringify(seed);
}

async function exercise(browser,base,home) {
  const context=await browser.newContext({locale:'zh-CN',reducedMotion:'reduce',viewport:{width:820,height:900}});
  try {
    const address=new URL(home?'./':'games/genshin/',base).href;
    const html=await (await context.request.get(address)).text();
    const match=html.match(/<script\b[^>]*\bid="page-data"[^>]*>([\s\S]*?)<\/script>/);
    assert.ok(match,'An inline partial snapshot must be present before the module loads');
    const seed=JSON.parse(match[1]);assert.equal(seed.partial,true);
    const day=new Date(Date.parse(seed.overview.generatedAt)+8*3600000).toISOString().slice(0,10);
    const t=Date.parse(day+'T23:59:40+08:00');
    const fixture='<script>('+attachScenario.toString()+')('+JSON.stringify({baseTime:t,day,home})+')</script>';
    const errors=[];let offlineRequests=0;
    await context.route('**/*',async route=>{
      const req=route.request(), url=new URL(req.url());
      if (req.isNavigationRequest() && url.href===address) return route.fulfill({contentType:'text/html; charset=utf-8',body:html.replace('</body>',fixture+'</body>')});
      if (/\/data\/(?:v1|releases)\//.test(url.pathname)) {offlineRequests++;return route.abort();}
      if (url.origin!==new URL(base).origin) return route.abort();
      return route.continue();
    });
    const page=await context.newPage();page.on('pageerror',e=>errors.push(e.message));
    await page.clock.setFixedTime(new Date(t));
    await page.goto(address,{waitUntil:'load'});
    // Explicitly exercise the user's failure mode even if this release defers its first fetch.
    await page.locator('[data-refresh]').first().click();
    await page.waitForFunction(()=>!document.querySelector('[data-refresh]')?.disabled);
    assert.ok(offlineRequests>0);
    if(home){
      const current='.hero:not(.secondary-feature)';
      assert.equal(await page.locator(current).getAttribute('data-event-id'),'offline-story-one');
      await page.clock.setFixedTime(new Date(t+5000));
      await page.waitForFunction(sel=>document.querySelector(sel)?.dataset.eventId==='offline-story-two',current);
      assert.equal(await page.locator(current).getAttribute('data-published-end'),String(t+60000));
      await page.clock.setFixedTime(new Date(t+61000));
      await page.waitForFunction(sel=>!document.querySelector(sel)?.dataset.eventId,current);
      assert.equal(await page.locator('#hero-title').isVisible(),true);
      const release=page.locator('[data-event-id="offline-version"]');
      assert.equal(await release.locator('.tile-timing').innerText(),'今日上线，具体时间待官方确认');
      const launchRow=page.locator('#schedule [data-version-launch-day]');
      assert.equal(await launchRow.innerText(),'今日上线，具体时间待官方确认');
      await page.clock.setFixedTime(new Date(t+61000+86400000));
      await release.waitFor({state:'detached'});
      assert.equal(await launchRow.count(),0);
    } else {
      const group=page.locator('#activities [data-page-list="activities"]');
      const summary=()=>group.evaluate(el=>({
        front:[...el.querySelector('.entries').children].map(n=>n.dataset.fixture),
        tail:[...el.querySelector('template').content.children].map(n=>n.dataset.fixture),
        total:Number(el.dataset.total),label:el.querySelector('[data-more]').textContent
      }));
      const archive=()=>page.locator('#announcements').evaluate(el=>({
        direct:[...el.querySelectorAll('a[href]')].map(a=>a.href),
        tail:el.querySelector('template')?.content.querySelectorAll('a[href]').length || 0
      }));
      const originalArchive=await archive();
      const bannerGroup=()=>page.locator('#banners').evaluate(section=>[...section.querySelectorAll('[data-banner-group]')].find(group=>
        [group,group.querySelector('template')?.content].some(root=>root?.querySelector('[data-event="offline-banner"]')))?.dataset.bannerGroup);
      assert.equal(await bannerGroup(),'announced');
      assert.ok(originalArchive.direct.length);
      const notice=page.getByText('刚满九周的公告',{exact:true});
      assert.deepEqual((await summary()).front,['visible-expires','kept-a']);
      assert.ok((await summary()).tail.includes('missing-record-in-tail'));
      assert.equal(await page.locator('[data-fixture="maintenance-estimate"]').count(),1);
      await page.clock.setFixedTime(new Date(t+4000));
      assert.equal(await notice.count(),1);
      await page.clock.setFixedTime(new Date(t+5000));
      await page.waitForFunction(()=>document.querySelector('#activities [data-page-list]')?.dataset.total==='4');
      assert.equal(await notice.count(),0);
      assert.equal(await bannerGroup(),'open');
      let s=await summary();assert.deepEqual(s.front,['kept-a','calendar-day']);
      assert.deepEqual(s.tail,['kept-b','kept-c']);assert.match(s.label,/4\s*项/);
      assert.match(await page.locator('[data-fixture="calendar-day"] .timing').innerText(),/今天截止/);
      assert.match(await page.locator('[data-fixture="maintenance-estimate"]').innerText(),/实际开服待官方确认/);
      assert.doesNotMatch(await page.locator('#detail-feature').innerText(),/示例焦点即将截止/);
      assert.deepEqual(await archive(),originalArchive);
      // Midnight in Beijing is a date boundary, unlike the unannounced clock time of the previous day.
      await page.clock.setFixedTime(new Date(t+21000));
      await page.waitForFunction(()=>document.querySelector('#activities [data-page-list]')?.dataset.total==='3');
      assert.equal(await bannerGroup(),undefined);
      s=await summary();assert.deepEqual(s.front,['kept-a','kept-b']);assert.deepEqual(s.tail,['kept-c']);
      assert.match(s.label,/3\s*项/);
      await group.locator('[data-more]').click();
      assert.deepEqual((await summary()).front,['kept-a','kept-b','kept-c']);
      assert.deepEqual(await archive(),originalArchive);
    }
    assert.deepEqual(errors,[]);
  } finally {await context.close();}
}

module.exports=async function seedExpiry(browser,base){
  const context=await browser.newContext({locale:'zh-CN'});
  try {
    const detailUrl=new URL('games/genshin/',base).href;
    const api=await (await context.request.get(new URL('data/v1/games/genshin/index.json',base).href)).json();
    await context.route('**/*',r=>/\/data\/(?:v1|releases)\//.test(new URL(r.request().url()).pathname) ||
      new URL(r.request().url()).origin!==new URL(base).origin ? r.abort() : r.continue());
    const page=await context.newPage();
    await page.clock.setFixedTime(new Date(api.generatedAt));
    await page.goto(detailUrl,{waitUntil:'load'});
    const published=await page.locator('#banners li[data-published-end]').evaluateAll(nodes=>nodes.map(n=>({
      id:n.querySelector('[data-event]')?.dataset.event,end:Number(n.dataset.publishedEnd)
    })));
    const pair=published.find(c=>api.events.some(e=>e.eventId===c.id && e.endTime && Date.parse(e.endTime)===c.end && c.end>Date.parse(api.generatedAt)));
    // A live fixture may legitimately have no verified active banners; controlled windows below
    // still exercise the complete contract. When one exists its real marker must be accurate.
    if(api.events.some(e=>e.eventType==='banner'&&e.status==='active'&&!e.isStale&&e.endTime&&Date.parse(e.endTime)>Date.parse(api.generatedAt))){
      assert.ok(pair,'Published active Genshin banners must include the trusted source end in HTML');
      const original=page.locator('#announcements a[href]').first();const href=await original.getAttribute('href');
      await page.clock.setFixedTime(new Date(pair.end+1000));
      await page.waitForFunction(id=>![...document.querySelectorAll('#banners [data-event]')].some(a=>a.dataset.event===id),pair.id);
      assert.equal(await original.getAttribute('href'),href);
    }
  } finally {await context.close();}
  await exercise(browser,base,false);
  await exercise(browser,base,true);
};
