const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');

// Apple CN home, measured at these CSS viewports from the public 2026-11-30 response.
const reference = [
  {width:1291,height:858,nav:44,hero:692,headline:56,cta:44},
  {width:820,height:900,nav:48,hero:650,headline:48,cta:44},
  {width:390,height:844,nav:48,hero:500,headline:32,cta:36}
];
function fixtureUrl(k){ return path.join(__dirname,'../public/data/v1',k); }
async function checkMotion(browser,base) {
  const page = await browser.newPage({viewport:{width:1291,height:858},reducedMotion:'no-preference',locale:'zh-CN'});
  try {
    const overview = JSON.parse(await fs.readFile(fixtureUrl('overview.json')));
    const archive = JSON.parse(await fs.readFile(fixtureUrl('events.json')));
    const now=Date.now(),stamp=new Date(now).toISOString();
    const records=overview.games.slice(0,3).map((game,i)=>({
      ...archive.events.find(e=>e.gameId===game.id),eventId:'isolated-motion-'+i,gameId:game.id,
      title:'测试专用日程'+(i+1),eventType:'banner',priority:1,status:'active',reviewRequired:false,conflict:false,isStale:false,
      startTime:new Date(now-3600000).toISOString(),endTime:new Date(now+86400000+i*60000).toISOString(),
      startTimeConfidence:'official',endTimeConfidence:'official',startTimePrecision:'second',endTimePrecision:'second',
      startDate:null,endDate:null,isEstimated:false,assets:[],lastVerifiedAt:stamp
    }));
    for(const game of overview.games) Object.assign(game,{events:records.filter(e=>e.gameId===game.id),lastVerifiedAt:stamp});
    Object.assign(overview,{featured:records,starting:[],ending:records,lastVerifiedAt:stamp});
    await page.route('**/overview.json',r=>r.fulfill({json:overview}));
    await page.route('**/data/v1/events.json',r=>r.fulfill({json:{...archive,events:records}}));
    await page.goto(base,{waitUntil:'domcontentloaded'});await page.locator('#hero-title').waitFor();
    for(const c of reference) {
      await page.setViewportSize({width:c.width,height:c.height});
      const measured=await page.evaluate(()=>{const hero=document.querySelector('.hero');return {nav:document.querySelector('.global').getBoundingClientRect().height,hero:hero.getBoundingClientRect().height,headline:parseFloat(getComputedStyle(document.querySelector('#hero-title')).fontSize),cta:hero.querySelector('.button').getBoundingClientRect().height};});
      for(const prop of ['nav','hero','headline','cta']) assert.ok(Math.abs(measured[prop]-c[prop])<=1,`${c.width}px ${prop}: ${measured[prop]} vs reference ${c[prop]}`);
    }
    await page.locator('#menu').click();await page.waitForFunction(()=>document.documentElement.classList.contains('nav-locked'));
    const delays=await page.locator('.nav-row').evaluateAll(nodes=>nodes.map(n=>parseFloat(getComputedStyle(n).transitionDelay)));
    assert.ok(Math.abs(delays[0]-.20)<.005 && Math.abs(delays.at(-1)-.38)<.005,'Menu item stagger differs from the source timing.');
    await page.locator('.nav-drill').first().click(); await page.locator('#nav-back').click();
    await page.keyboard.press('Escape');assert.equal(await page.locator('#menu').getAttribute('aria-expanded'),'false');
    await page.setViewportSize({width:1291,height:858});
    await page.locator('#global-nav .global-link').first().hover();await page.waitForFunction(()=>document.querySelector('.global').classList.contains('sub-open'));
    const timing=await page.locator('#nav-curtain').evaluate(e=>({duration:getComputedStyle(e).transitionDuration,delay:getComputedStyle(e).transitionDelay}));
    assert.ok(timing.duration.includes('0.32s')&&timing.delay.includes('0.08s'));
    await page.keyboard.press('Escape');
    const gallery=page.locator('#feature-gallery');await gallery.waitFor();await gallery.scrollIntoViewIfNeeded();
    await page.locator('[data-gallery-next]').click();await page.waitForFunction(()=>document.querySelector('#feature-gallery').dataset.galleryActive==='1');
    const transition=await page.locator('[data-gallery-track]').evaluate(e=>getComputedStyle(e).transitionDuration);
    assert.ok(transition.includes('1s'),'Gallery uses the measured one-second move.');
    await page.emulateMedia({reducedMotion:'reduce'});await page.locator('[data-gallery-next]').click();
    assert.equal(await page.locator('[data-gallery-track]').evaluate(e=>getComputedStyle(e).transitionDuration),'0s');
    await page.setViewportSize({width:390,height:844});await page.locator('#menu').click();
    assert.equal(await page.locator('.nav-row').first().evaluate(e=>getComputedStyle(e).transitionDuration),'0s');
    await page.keyboard.press('Escape');
    // Ensure a matched official film remains a still image until explicitly requested under reduced motion.
    const detail=JSON.parse(await fs.readFile(fixtureUrl('games/tears/index.json')));detail.events=[];
    await page.route('**/data/v1/games/tears/index.json',r=>r.fulfill({json:detail}));
    await page.goto(base+'?game=tears',{waitUntil:'domcontentloaded'});
    const film=page.locator('.official-film');await film.waitFor({state:'attached'});
    assert.equal(await film.getAttribute('src'),null);
    await page.locator('.film-control').scrollIntoViewIfNeeded();await page.locator('.film-control').click();
    await page.waitForFunction(()=>document.querySelector('.official-film')?.currentTime>0,{},{timeout:12000});
    await page.locator('.film-control').click();assert.equal(await film.evaluate(el=>el.paused),true);
  } finally {await page.close();}
}
module.exports=checkMotion;
