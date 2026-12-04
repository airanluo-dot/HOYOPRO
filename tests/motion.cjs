const assert = require('node:assert/strict');
const {installHomeFixture}=require('./home-fixture.cjs');

const reference = [
  {width:1291,height:858,nav:44,radius:28,headline:56,cta:44},
  {width:820,height:900,nav:48,radius:28,headline:48,cta:44},
  {width:390,height:844,nav:48,radius:20,headline:32,cta:36}
];
async function checkMotion(browser,base) {
  const page = await browser.newPage({viewport:{width:1291,height:858},reducedMotion:'no-preference',locale:'zh-CN'});
  try {
    const fixture=await installHomeFixture(page);
    await page.goto(base,{waitUntil:'domcontentloaded'});
    await page.locator('main > .hero[data-event-id="'+fixture.a.eventId+'"] .hero-img').first().waitFor();
    for(const c of reference) {
      await page.setViewportSize({width:c.width,height:c.height});
      const measured=await page.evaluate(()=>{
        const hero=document.querySelector('.hero');
        return {
          nav:document.querySelector('.global').getBoundingClientRect().height,
          headline:parseFloat(getComputedStyle(hero.querySelector('h1')).fontSize),
          cta:hero.querySelector('.button').getBoundingClientRect().height,
          widths:[...document.querySelectorAll('.hero, #highlights .tile-grid')].map(el=>el.getBoundingClientRect().width),
          radii:[...document.querySelectorAll('.hero, .highlight-card')].map(el=>getComputedStyle(el).borderRadius)
        };
      });
      for(const prop of ['nav','headline','cta']) assert.ok(Math.abs(measured[prop]-c[prop])<=1,`${c.width}px ${prop}: ${measured[prop]} vs reference ${c[prop]}`);
      for(const width of measured.widths) assert.ok(Math.abs(width-c.width*.875)<=1,'Home cards use detail page gutters.');
      for(const radius of measured.radii) assert.equal(radius,c.radius+'px','Home cards use detail page corners.');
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
    const gallery=page.locator('#games');await gallery.waitFor();await gallery.scrollIntoViewIfNeeded();
    const pager=gallery.locator('[data-gallery-index]');
    const viewport=gallery.locator('[data-gallery-viewport]');
    const start=await viewport.locator('.gallery-item:not([data-gallery-clone])').nth(1).evaluate(el=>el.getBoundingClientRect().x);
    await pager.nth(1).click();
    await viewport.evaluate((el,start)=>new Promise((resolve,reject)=>{
      const began=performance.now();
      function sample() {
        const target=el.querySelectorAll('.gallery-item:not([data-gallery-clone])')[1].getBoundingClientRect();
        const bounds=el.getBoundingClientRect();
        const remaining=Math.abs(target.x+target.width/2-bounds.x-bounds.width/2);
        if (Math.abs(target.x-start)>1 && remaining>2) return resolve();
        if (performance.now()-began>2000) return reject(Error('Expected an intermediate gallery animation frame'));
        requestAnimationFrame(sample);
      }
      sample();
    }),start);
    await page.emulateMedia({reducedMotion:'reduce'});
    await pager.nth(2).click();
    const reducedDistance=await viewport.evaluate(el=>{
      const card=el.querySelectorAll('.gallery-item:not([data-gallery-clone])')[2].getBoundingClientRect();
      const bounds=el.getBoundingClientRect();
      return Math.abs(card.x+card.width/2-bounds.x-bounds.width/2);
    });
    assert.ok(reducedDistance<2,'Reduced motion centers the requested slide immediately.');
    await page.setViewportSize({width:390,height:844});await page.locator('#menu').click();
    assert.equal(await page.locator('.nav-row').first().evaluate(e=>getComputedStyle(e).transitionDuration),'0s');
    await page.keyboard.press('Escape');
    // Ensure a matched official film remains a still image until explicitly requested under reduced motion.
    await page.goto(base+'?game=starrail',{waitUntil:'domcontentloaded'});
    await page.locator('#detail-feature .category-img[data-art-key="'+fixture.address('secondary')+'"]').waitFor();
    assert.equal(await page.locator('.official-film').count(),0,'A game film cannot replace an event-specific image.');
    await page.goto(base+'?game=tears',{waitUntil:'domcontentloaded'});
    await page.locator('#detail-feature [data-game-kv] .category-img[data-art-key="'+fixture.address('game-tears')+'"]').waitFor();
    const film=page.locator('.official-film');await film.waitFor({state:'attached'});
    assert.equal(await film.getAttribute('src'),null);
    await page.locator('.film-control').scrollIntoViewIfNeeded();await page.locator('.film-control').click();
    await page.waitForFunction(()=>document.querySelector('.official-film')?.currentTime>0,{},{timeout:12000});
    await page.locator('.film-control').click();assert.equal(await film.evaluate(el=>el.paused),true);
  } finally {await page.close();}
}
module.exports=checkMotion;
