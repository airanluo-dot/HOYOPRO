// The HTTP document must carry usable, game-specific content before app.js or JSON can arrive.
const assert = require('node:assert/strict');

function deferred() {
  let resolve;
  const promise = new Promise(r => { resolve = r; });
  return {promise, resolve};
}
function apiPath(url) {
  return /\/data\/(?:v1|releases\/[^/]+)\//.test(new URL(url).pathname);
}
const waiting = /正在读取已发布数据|正在加载(?:页面|游戏进度|游戏数据)|请启用 JavaScript 以查看最新进度/;

async function assertStaticAppearance(page, scheme) {
  await page.waitForFunction(dark => {
    const root = getComputedStyle(document.documentElement);
    const rgb = root.backgroundColor.match(/[\d.]+/g)?.slice(0,3).map(Number);
    const logo = document.querySelector('.home img');
    const file = dark ? 'hoyopro-wordmark-white.svg' : 'hoyopro-wordmark-original.svg';
    return rgb?.length === 3 && rgb.every(channel => dark ? channel < 60 : channel > 230)
      && root.colorScheme.includes(dark ? 'dark' : 'light') && logo?.currentSrc.endsWith(file);
  }, scheme === 'dark', {timeout:5000});
}

async function assertReadable(page, games, game, snapshotId, checkFirstViewport=true) {
  assert.equal(await page.title(),'HOYOPRO','The initial browser tab title is the site name on every route');
  const heading = page.locator('#hero-title');
  await heading.waitFor({state:'visible',timeout:5000});
  if (game) {
    const title = page.getByRole('heading', {level:1, name:game.name, exact:true});
    assert.equal(await title.getAttribute('id'), 'hero-title', `Wrong first heading on ${page.url()}`);
    const mark = title.locator('img');
    if (await mark.count()) {
      assert.equal(await mark.getAttribute('alt'), game.name);
      await mark.evaluate(img => img.decode());
    } else {
      assert.equal((await title.innerText()).trim(), game.name);
    }
  } else {
    const text = (await heading.innerText()).trim();
    assert.ok(games.some(g => g.name === text), `Unrecognized homepage feature: ${text}`);
  }
  assert.equal(await page.locator('html').getAttribute('data-prerendered'), snapshotId,
    'Page and its published data must come from the same snapshot');
  assert.doesNotMatch(await page.locator('main').innerText(), waiting);
  assert.equal(await page.locator('.hero-media figcaption,.category-media figcaption,.gallery-credit').count(),0,
    'Artwork has no visible source badge or redundant key-visual hint');
  const galleryLabels=await page.locator('.gallery-caption .meta').allTextContents();
  assert.ok(galleryLabels.every(label=>!label.includes('图为')));
  assert.equal(await page.locator('.boot:visible,.boot-brand:visible,[data-loading-screen]:visible').count(),0);
  const nav = await page.locator('#global-nav a[href]').evaluateAll(els =>
    els.map(a => [a.textContent.trim(),new URL(a.href).pathname]));
  assert.deepEqual(nav.map(x => x[0]),games.map(g => g.name),'Ten correctly ordered links must exist without hydration');
  nav.forEach(([,href],i) => assert.ok(href.endsWith('/games/' + games[i].id + '/'),href));

  if (checkFirstViewport) {
    const visibility = await heading.evaluate(el => {
      const r = el.getBoundingClientRect();
      const onScreen = r.width > 2 && r.height > 2 && r.bottom > 0 && r.top < innerHeight;
      const x = Math.min(innerWidth-1,Math.max(1,r.left+r.width/2));
      const y = Math.min(innerHeight-1,Math.max(1,r.top+r.height/2));
      const hit = document.elementFromPoint(x,y);
      let opaque = true;
      for (let p=el; p; p=p.parentElement) {
        if (+getComputedStyle(p).opacity === 0) opaque = false;
      }
      return {onScreen,opaque,uncovered:!!hit && (el.contains(hit) || hit.contains(el))};
    });
    assert.deepEqual(visibility,{onScreen:true,opaque:true,uncovered:true},'First heading must paint without an overlay');
  }
  if (!game) {
    const tiles = await page.locator('#games .gallery-item:not([data-gallery-clone]) h3').allTextContents();
    assert.deepEqual(tiles.map(s=>s.trim()),games.map(g=>g.name));
    assert.ok((await page.locator('#schedule').innerText()).trim().length > 0);
  } else {
    const announcements = await page.locator('#announcements').innerText();
    assert.ok(announcements.includes('官方公告'));
    if (game.noticeTitle) {
      const normalize = value => value.replace(/\s+/g,' ').trim();
      assert.ok(normalize(announcements).includes(normalize(game.noticeTitle)),'Show actual published notices before JS');
      const sources = await page.locator('#announcements a[href]').evaluateAll(anchors=>anchors.map(a=>a.href));
      assert.ok(sources.includes(new URL(game.noticeUrl).href),'Source links must be usable before JS');
    }
  }
}

module.exports = async function firstPaint(browser, base) {
  const request = await browser.newContext();
  let games, snapshotId;
  try {
    const registry = await (await request.request.get(new URL('data/v1/overview.json',base).href)).json();
    snapshotId = registry.snapshotId;
    games = await Promise.all(registry.games.map(async game => {
      const data = await (await request.request.get(new URL('data/v1/games/'+game.id+'/index.json',base).href)).json();
      return {id:game.id,name:game.name,noticeTitle:data.announcements[0]?.title,noticeUrl:data.announcements[0]?.sourceUrl};
    }));
  } finally {
    await request.close();
  }
  assert.equal(games.length,10);
  const direct = g => g ? new URL('games/'+g.id+'/',base).href : base;
  const options = {viewport:{width:1291,height:858},locale:'zh-CN'};
  const staticContext = await browser.newContext({...options,javaScriptEnabled:false,colorScheme:'dark'});
  try {
    const page = await staticContext.newPage();
    await staticContext.route('**/*',route =>
      new URL(route.request().url()).origin !== new URL(base).origin || apiPath(route.request().url())
        ? route.abort() : route.continue());
    for (const game of [null,...games]) {
      const response = await page.goto(direct(game),{waitUntil:'domcontentloaded'});
      assert.equal(response.status(),200);
      await assertReadable(page,games,game,snapshotId);
      await assertStaticAppearance(page,'dark');
    }
    // Detail layouts differ on narrow screens for running and pre-release games.
    await page.setViewportSize({width:390,height:844});
    for (const game of [games[0],games.at(-1)]) {
      await page.goto(direct(game),{waitUntil:'domcontentloaded'});
      await assertReadable(page,games,game,snapshotId);
    }
    // Opening the detail link uses an ordinary document navigation without JS click handlers.
    await page.goto(base);
    await assertStaticAppearance(page,'dark');
    await page.locator('.unbound-menu').click();
    await page.locator('#global-nav .global-link').last().click();
    assert.equal(new URL(page.url()).pathname,new URL(direct(games.at(-1))).pathname);
  } finally {
    await staticContext.close();
  }

  // Hold module delivery at the network boundary, even while CSS and native HTML have arrived.
  const context = await browser.newContext({...options,viewport:{width:390,height:844}});
  const releaseScripts = deferred();
  let offline = true;
  let blockedJSON = 0;
  const errors = [];
  try {
    await context.route('**/*',async route => {
      const req = route.request();
      if (new URL(req.url()).origin !== new URL(base).origin) return route.abort();
      if (req.resourceType() === 'script') await releaseScripts.promise;
      if (offline && apiPath(req.url())) { blockedJSON++; return route.abort(); }
      return route.continue();
    });
    const page = await context.newPage();
    page.on('pageerror',err => errors.push(err.message));
    await page.goto(base,{waitUntil:'commit'});
    await assertReadable(page,games,null,snapshotId);
    await page.emulateMedia({colorScheme:'dark'});
    await assertStaticAppearance(page,'dark');
    await page.emulateMedia({colorScheme:'light'});
    await assertStaticAppearance(page,'light');
    // A cached poster in an older document can finish loading before app.js starts.
    const [cachedPoster] = await page.locator('.poster-hero .hero-img').elementHandles();
    if (cachedPoster) await cachedPoster.evaluate(async img=>{
      img.loading='eager';
      await img.decode();
      for (const attribute of ['width','height','data-landscape']) img.removeAttribute(attribute);
    });
    // Observe the actual frames while enhancement, a failed refresh, and recovery run.
    await page.evaluate(() => {
      window.firstPaintRegressions = [];
      function sample() {
        const h = document.querySelector('#hero-title');
        const splash = document.querySelector('main .boot,main .boot-brand');
        if ((!h || !h.getBoundingClientRect().height || splash) && !window.firstPaintRegressions.length)
          window.firstPaintRegressions.push(splash ? 'brand/loading placeholder' : 'empty primary content');
        window.firstPaintFrame = requestAnimationFrame(sample);
      }
      window.firstPaintFrame = requestAnimationFrame(sample);
    });
    releaseScripts.resolve();
    await page.waitForLoadState('domcontentloaded');
    if (cachedPoster) await page.waitForFunction(img=>{
      const width=Number(img.getAttribute('width')), height=Number(img.getAttribute('height'));
      return !img.isConnected || (width>0 && height>0 && img.hasAttribute('data-landscape')===(width>height));
    },cachedPoster);
    const refresh = page.locator('[data-refresh]').first();
    // An accepted click that actually issued an offline request exercises the error path even if
    // the initial load worked entirely from embedded data.
    const failed = page.waitForEvent('requestfailed',{predicate:req=>apiPath(req.url())});
    await refresh.click();
    await failed;
    assert.ok(blockedJSON > 0);
    await assertReadable(page,games,null,snapshotId,false);
    offline = false;
    const success = page.waitForResponse(r => apiPath(r.url()) && r.ok());
    await refresh.click();
    await success;
    await page.locator('[data-tab="starting"]').click();
    assert.equal(await page.locator('[data-tab="starting"]').getAttribute('aria-pressed'),'true');
    assert.deepEqual(await page.evaluate(()=>{
      cancelAnimationFrame(window.firstPaintFrame);
      return window.firstPaintRegressions;
    }),[]);
    assert.deepEqual(errors,[]);
  } finally {
    releaseScripts.resolve();
    await context.close();
  }

  const legacy = await browser.newContext(options);
  try {
    const page = await legacy.newPage();
    // A stored legacy link must not depend on the main module bundle to select the right document.
    await legacy.route('**/*',route => {
      const req = route.request();
      return req.resourceType()==='script' || apiPath(req.url()) || new URL(req.url()).origin !== new URL(base).origin
        ? route.abort() : route.continue();
    });
    const g = games.at(-1);
    const destination = direct(g)+'#announcements';
    await page.goto(base+'?game='+encodeURIComponent(g.id)+'#announcements',{waitUntil:'commit'});
    await page.waitForURL(destination);
    await assertReadable(page,games,g,snapshotId,false);
  } finally {
    await legacy.close();
  }
};
