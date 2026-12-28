// Run against a real static server mounted below a repository-like prefix.
// Production routes use the delivered evidence. Visual baselines use isolated fixture responses.
const { chromium, webkit } = require('playwright');
const { PNG } = require('pngjs');
const assert = require('node:assert/strict');
const {installHomeFixture,assertGameGallery}=require('./home-fixture.cjs');
const fs = require('node:fs/promises');
const path = require('node:path');
const http = require('node:http');
const root = path.resolve(__dirname, '../public');
const prefix = '/project/';
const mime = {'.html':'text/html','.css':'text/css','.mjs':'text/javascript','.js':'text/javascript','.webp':'image/webp','.mp4':'video/mp4','.json':'application/json','.svg':'image/svg+xml'};
const server = http.createServer(async (req, res) => {
  const u = new URL(req.url, 'http://localhost');
  if (!u.pathname.startsWith(prefix)) { res.writeHead(404).end(); return; }
  const file = path.resolve(root, '.' + u.pathname.slice(prefix.length-1), u.pathname.endsWith('/') ? 'index.html' : '');
  if (!file.startsWith(root + path.sep)) { res.writeHead(403).end(); return; }
  try { const bytes = await fs.readFile(file); res.writeHead(200, {'content-type':mime[path.extname(file)] || 'application/octet-stream'}).end(bytes); }
  catch { res.writeHead(404).end(); }
});
const viewport = [ {width:1291,height:858}, {width:820,height:900}, {width:390,height:844}, {width:320,height:720} ];
const resultDir = path.resolve(process.env.HOYO_SCREENSHOTS || 'test-results');
async function layout(page) {
  const x = await page.evaluate(() => ({screen:innerWidth, body:document.documentElement.scrollWidth, nav:document.querySelector('.global').getBoundingClientRect().height}));
  assert.ok(x.body <= x.screen + 1, `horizontal overflow at ${x.screen}, document ${x.body}`);
  assert.ok(x.nav === 44 || x.nav === 48, `Unexpected nav height ${x.nav}`);
}
async function visualBaseline(page,size,section,record) {
  await page.evaluate(async name=>{
    if (name==='home') window.scrollTo(0,0);
    else document.getElementById(name).scrollIntoView({block:'start',behavior:'instant'});
    const images=[...document.querySelectorAll('main img')].filter(img=>{
      const rect=img.getBoundingClientRect();
      return rect.top<innerHeight && rect.bottom>0 && rect.left<innerWidth && rect.right>0;
    });
    await Promise.all(images.map(img=>img.decode()));
    await new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)));
  },section);
  const fileName=section+'-'+size.width;
  const bytes=await page.screenshot({path:path.join(resultDir,'fixture-'+fileName+'.png'),animations:'disabled'});
  const png=PNG.sync.read(bytes),cells=[];
  // Compare tile means to avoid cross-platform subpixel font and antialiasing differences.
  for(let j=0;j<24;j++)for(let i=0;i<16;i++){
    const rgb=[0,0,0];let count=0;
    for(let y=Math.floor(j*png.height/24);y<(j+1)*png.height/24;y+=3){
      for(let x=Math.floor(i*png.width/16);x<(i+1)*png.width/16;x+=3){
        const p=4*(y*png.width+x);
        for(let k=0;k<3;k++) rgb[k]+=png.data[p+k];
        count++;
      }
    }
    cells.push(...rgb.map(value=>Math.round(value/count)));
  }
  const baseline=path.join(__dirname,'visual',fileName+'.json');
  if(record) {await fs.writeFile(baseline,JSON.stringify(cells)+'\n');return;}
  const expected=JSON.parse(await fs.readFile(baseline,'utf8'));
  assert.equal(expected.length,cells.length);
  const diffs=cells.map((value,i)=>Math.abs(value-expected[i]));
  assert.ok(diffs.reduce((a,b)=>a+b,0)/diffs.length<9 && diffs.filter(d=>d>45).length/diffs.length<.055,
    'Visual baseline changed for '+fileName+'. Inspect the supplied screenshot before accepting.');
}
async function checkHighlightLayout(page, expected, desktop) {
  const {ids, boxes, gap}=await page.locator('#highlights .highlight-card').evaluateAll(async (cards,desktop)=>{
    // A taller second card distinguishes independent columns from a shared grid row.
    const title=cards[1].querySelector('.highlight-title'), original=title.textContent;
    if (desktop) title.textContent=original.repeat(40);
    await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
    const boxes=cards.map(card=>card.getBoundingClientRect().toJSON());
    if (desktop) title.textContent=original;
    return {ids:cards.map(card=>card.dataset.eventId),boxes,gap:parseFloat(getComputedStyle(cards[0].parentElement).rowGap)};
  },desktop);
  assert.deepEqual(ids,expected);
  const [first,second,third]=boxes;
  if (desktop) {
    assert.ok(second.height>first.height+gap,'The fixture needs a taller right column.');
    assert.ok(second.left>first.right && Math.abs(second.top-first.top)<=1);
    assert.ok(Math.abs(third.left-first.left)<=1 && Math.abs(third.top-first.bottom-gap)<=1,
      'The third ranked card must sit immediately below the first.');
  } else {
    for (const [i,card] of boxes.entries()) {
      assert.ok(Math.abs(card.left-first.left)<=1 && Math.abs(card.width-first.width)<=1);
      if (i) assert.ok(Math.abs(card.top-boxes[i-1].bottom-gap)<=1,'Mobile highlights must stack in ranked order.');
    }
  }
}
async function visual(page, base, reference) {
  const fixture=await installHomeFixture(page);
  await page.goto(base);
  await page.locator('.hero-img[data-art-key="'+fixture.address('preferred')+'"]').first().waitFor();
  await assertGameGallery(page,fixture.games,fixture.maps);
  for(const [i,expected] of [fixture.a,fixture.b].entries()) {
    const hero=page.locator('main > .hero').nth(i);
    assert.equal(await hero.getAttribute('data-event-id'),expected.eventId);
    const expectedImage=fixture.address(i===0 ? 'preferred':'secondary');
    assert.equal(await hero.locator('.hero-img').getAttribute('data-art-key'),expectedImage);
  }
  for(const e of [fixture.foreign,fixture.raw]) assert.equal(await page.locator('#highlights [data-event-id="'+e.eventId+'"] img').count(),0);
  assert.equal(await page.locator('#games [data-gallery-game="'+fixture.games.at(-1).id+'"]:not([data-gallery-clone]) .gallery-img').count(),0);
  assert.deepEqual(await page.locator('main > section').evaluateAll(es=>es.map(e=>e.id||'hero')),['hero','hero','highlights','games','schedule']);
  for (const size of [viewport[0],viewport[2]]) {
    await page.setViewportSize(size);
    await layout(page);
    await checkHighlightLayout(page,fixture.expected,size.width===viewport[0].width);
    for (const [game,fit] of [['ggz','contain'],['tears','cover']]) {
      const slide=page.locator('#games [data-gallery-game="'+game+'"]:not([data-gallery-clone])');
      const image=await slide.locator('.gallery-img').evaluate(async img=>{
        img.loading='eager';
        if (!img.complete) await new Promise((resolve,reject)=>{
          img.addEventListener('load',resolve,{once:true});
          img.addEventListener('error',reject,{once:true});
        });
        return {landscape:img.naturalWidth>img.naturalHeight,fit:getComputedStyle(img).objectFit};
      });
      assert.deepEqual(image,{landscape:fit==='cover',fit},game+' artwork at '+size.width+'px');
    }
    const cards=await page.locator('#games .gallery-item').evaluateAll(slides=>slides.map(slide=>({
      width:slide.offsetWidth,height:slide.offsetHeight,
      imageHeight:slide.querySelector('.gallery-picture')?.offsetHeight,
      captionHeight:slide.querySelector('.gallery-caption').offsetHeight
    })));
    for (const card of cards) {
      assert.equal(card.width,cards[0].width,'Gallery originals and edge copies must share a width.');
      assert.equal(card.height,cards[0].height,'Gallery artwork and name-only slides must share a height.');
      if (card.imageHeight!==undefined) {
        assert.ok(Math.abs(card.imageHeight-card.width*9/16)<=1,'The gallery artwork area must be 16:9.');
        assert.ok(Math.abs(card.imageHeight+card.captionHeight-card.height)<=1,'The title must have its own row below the artwork.');
      }
    }
    for (const section of ['home','highlights','games']) await visualBaseline(page,size,section,reference);
  }
  // Trigger genuine resource failures. Only the fallback associated with the same event may appear.
  const primary=page.locator('main > .hero').first(),card=page.locator('#highlights [data-event-id="'+fixture.c.eventId+'"]');
  await page.route('**/assets/test-preferred.webp',r=>r.abort('failed'));
  await page.reload();
  await primary.locator('[data-art-key="'+fixture.address('narrow')+'"]').waitFor();
  await card.scrollIntoViewIfNeeded();
  await card.locator('[data-art-key="'+fixture.address('narrow')+'"]').waitFor();
  await page.route('**/assets/test-narrow.webp',r=>r.abort('failed'));
  await page.reload();
  await primary.locator('[data-event="'+fixture.a.eventId+'"]').waitFor();
  await primary.evaluate(el=>el.scrollIntoView());
  await page.waitForFunction(()=>document.querySelector('main > .hero')?.classList.contains('text-hero'));
  await card.scrollIntoViewIfNeeded();
  await page.waitForFunction(id=>!document.querySelector('#highlights [data-event-id="'+id+'"] img'),fixture.c.eventId);
  assert.equal(await primary.locator('img').count(),0);
  assert.equal(await card.locator('img').count(),0);
  assert.equal(await primary.getAttribute('data-art-theme'),null);

}
async function main() {
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  const base=`http://127.0.0.1:${server.address().port}${prefix}`;
  const browser=await chromium.launch();
  try {
    const page=await browser.newPage({viewport:viewport[0],locale:'zh-CN',reducedMotion:'reduce'});
    const errors=[];page.on('pageerror',e=>errors.push(e.message));
    await fs.mkdir(resultDir,{recursive:true});
    await page.goto(base, {waitUntil:'domcontentloaded'}); await page.locator('#hero-title').waitFor();
    const links=await page.locator('#global-nav a').evaluateAll(els=>els.map(a=>[a.textContent,a.href]));
    const live=JSON.parse(await fs.readFile(path.join(root,'data/v1/games.json')));
    assert.equal(links.length,live.games.length);
    await page.waitForFunction(()=>document.documentElement.classList.contains('nav-ready'));
    assert.equal(await page.title(),'HOYOPRO');
    for (const [i,[name,url]] of links.entries()) {
      await page.locator('#global-nav .global-link').nth(i).press('ArrowDown');
      const primary=page.locator('#nav-flyout-content .flyout-main-link');
      assert.equal(await primary.textContent(),name);
      assert.equal(await primary.evaluate(link=>link.href),url);
      await page.keyboard.press('Escape');
    }
    await assertGameGallery(page,live.games,JSON.parse(await fs.readFile(path.join(root,'assets/games.json'))));
    assert.equal(await page.getByText('管理常驻游戏').count(),0);
    for (const size of viewport) {
      await page.setViewportSize(size); await layout(page);
      await page.locator('.hero-img').evaluateAll(imgs=>Promise.all(imgs.map(img=>img.decode().catch(()=>{}))));
      await page.screenshot({path:path.join(resultDir,`home-${size.width}.png`),animations:'disabled'});
    }
    await page.locator('#menu').click(); await page.locator('#global-nav a').last().click();
    await page.waitForFunction(name=>document.querySelector('#hero-title')?.textContent===name,live.games.at(-1).name);
    for(const [name,url] of links) {
      await page.goto(url,{waitUntil:'domcontentloaded'}); await page.locator('#hero-title').waitFor();
      assert.equal(await page.locator('#hero-title').textContent(),name); assert.equal(await page.title(),'HOYOPRO'); await layout(page);
      assert.equal(await page.locator('#announcements').count(),1);
    }
    await page.goto(links[0][1]); await page.locator('#hero-title').waitFor(); await page.reload(); await page.locator('#announcements').waitFor({state:'attached'});
    await page.setViewportSize(viewport[0]); await page.screenshot({path:path.join(resultDir,'detail.png')});
    await page.goto(base); await page.locator('#hero-title').waitFor();
    await page.locator('[data-tab=starting]').click(); await page.locator('#game-filter').selectOption('petit');
    assert.equal(await page.locator('[data-tab=starting]').getAttribute('aria-pressed'),'true');
    await page.locator('[data-status]').click(); await page.locator('#panel .source-list').waitFor(); await page.keyboard.press('Escape');
    const first=page.locator('[data-event]').first(); if(await first.count()) { await first.click(); await page.locator('#panel[open]').waitFor(); assert.ok(await page.locator('#panel a[href^="https://"]').count()>0); await page.keyboard.press('Escape'); }
    await page.locator('[data-refresh]').click(); await page.waitForFunction(()=>document.querySelector('#notice')?.textContent.includes('已发布') || document.querySelector('#notice')?.textContent.includes('最新发布'));
    // A returning visitor may still have pre-release preferences in this origin.
    const before = await page.locator('#games .gallery-item:not([data-gallery-clone]) h3').allTextContents();
    await page.evaluate(()=>localStorage.setItem('hoyo-progress:pins:v1','["zzz"]'));
    await page.reload({waitUntil:'domcontentloaded'}); await page.locator('#hero-title').waitFor();
    assert.deepEqual(await page.locator('#games .gallery-item:not([data-gallery-clone]) h3').allTextContents(),before);
    assert.equal(before.length,live.games.length);
    // A failed refresh preserves the already displayed release and reports the failure.
    const hero = await page.locator('#hero-title').textContent();
    await page.route('**/overview.json', r=>r.abort('internetdisconnected'));
    await page.locator('[data-refresh]').click(); await page.locator('#notice').filter({hasText:'当前显示最近发布的内容'}).waitFor();
    assert.equal(await page.locator('#hero-title').textContent(),hero);
    await page.unroute('**/overview.json');
    assert.deepEqual(errors,[]);
    await require('./first-paint.cjs')(browser,base);
    await require('./seed-expiry.cjs')(browser,base);
    const checkListCollapse = require('./list-collapse.cjs');
    const checkMobileNavigation = require('./mobile-navigation.cjs');
    const checkViewportEdges = require('./viewport-edges.cjs');
    await checkMobileNavigation(browser,base);
    await checkViewportEdges(browser,base);
    await checkListCollapse(browser,base);
    const safariEngine = await webkit.launch();
    try {
      await checkMobileNavigation(safariEngine,base);
      await checkViewportEdges(safariEngine,base);
      await checkListCollapse(safariEngine,base);
    } finally { await safariEngine.close(); }
    await require('./workflow-status.cjs')(browser,base);
    await require('./motion.cjs')(browser,base);
    await require('./art-fill.cjs')(browser,base);
    const sourceDetail=JSON.parse(await fs.readFile(path.join(root,'data/v1/games/genshin/index.json'),'utf8'));
    await page.route('**/data/v1/games/genshin/index.json',r=>r.fulfill({json:{...sourceDetail,snapshotId:'old-release'}}));
    await page.route('**/data/releases/*/games/genshin/index.json',r=>r.fulfill({json:sourceDetail}));
    await page.goto(base+'?game=genshin'); await page.locator('#hero-title').waitFor();
    assert.equal(await page.locator('#hero-title').textContent(),links[0][0]);
    const visualPage=await browser.newPage({viewport:viewport[0],locale:'zh-CN',reducedMotion:'reduce'});
    try {await visual(visualPage,base,process.argv.includes('--update-visual'));} finally {await visualPage.close();}
    console.log('Passed all direct game routes, 4 screen sizes, reload, common editorial homepage, navigation, calendar, source dialog, refresh, and desktop/mobile visual baselines.');
  } finally { await browser.close(); }
}
main().catch(e=>{console.error(e);process.exitCode=1;}).finally(()=>server.close());
