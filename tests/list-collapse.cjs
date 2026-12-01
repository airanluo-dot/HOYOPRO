// User interaction happens at the expanded list's real bottom. Nothing scrolls or focuses
// the page between collapsing it and measuring the viewport/composited screenshot.
const assert = require('node:assert/strict');
const {PNG} = require('pngjs');

async function frame(page) {
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
}

async function inspect(page, selector) {
  return page.evaluate(selector => {
    const button = document.querySelector(selector);
    const scrolling = document.scrollingElement, vv = window.visualViewport;
    const viewport = {x:vv?.offsetLeft || 0,y:vv?.offsetTop || 0,width:vv?.width || innerWidth,height:vv?.height || innerHeight};
    const stickyBottom = Math.max(viewport.y, document.querySelector('.global')?.getBoundingClientRect().bottom || 0);
    const clip = rect => {
      const left=Math.max(viewport.x,rect.left),top=Math.max(stickyBottom,rect.top);
      const right=Math.min(viewport.x+viewport.width,rect.right),bottom=Math.min(viewport.y+viewport.height,rect.bottom);
      return right-left>3 && bottom-top>4 ? {x:left-viewport.x,y:top-viewport.y,w:right-left,h:bottom-top} : null;
    };
    const list = button?.closest('[data-page-list]')?.querySelector('ul') || button?.previousElementSibling;
    const rows = list ? [...list.children].filter(e=>e.tagName==='LI') : [];
    const rect = button?.getBoundingClientRect();
    const hit = rect && document.elementFromPoint(rect.left+rect.width/2,rect.top+rect.height/2);
    const textRects = [];
    // Text ranges exclude full-width backgrounds, the sticky header, media and the footer.
    for (const el of [button,...rows.flatMap(r=>[...r.querySelectorAll('.news-link,.record-link')])].filter(Boolean)) {
      const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
      for (let node=walker.nextNode();node;node=walker.nextNode()) {
        if (!node.textContent.trim()) continue;
        const range=document.createRange(); range.selectNodeContents(node);
        for (const box of range.getClientRects()) {
          const area=clip(box);
          if (area) textRects.push(area);
        }
      }
    }
    return {scroll:scrolling.scrollTop,windowScroll:scrollY,height:scrolling.scrollHeight,
      max:Math.max(0,scrolling.scrollHeight-scrolling.clientHeight),visualTop:vv?.pageTop ?? scrollY,
      visualMax:Math.max(0,scrolling.scrollHeight-viewport.height),viewport,rows:rows.length,
      label:button?.textContent.trim(),expanded:button?.getAttribute('aria-expanded'),
      buttonVisible:!!hit && button.contains(hit),buttonFocused:document.activeElement === button,
      buttonY:rect && rect.top-viewport.y,buttonHeight:rect?.height,href:location.href,
      sameButton:window.__collapseRefs?.button===button,sameMain:window.__collapseRefs?.main===document.querySelector('main'),
      sameHero:window.__collapseRefs?.hero===document.querySelector('#hero-title'),textRects};
  },selector);
}

function paintScore(bytes, state) {
  const png = PNG.sync.read(bytes);
  const sx=png.width/state.viewport.width, sy=png.height/state.viewport.height;
  const lightness = i => {
    const rgb=.2126*png.data[i]+.7152*png.data[i+1]+.0722*png.data[i+2];
    return 255+(rgb-255)*png.data[i+3]/255;
  };
  let best=0;
  for (const r of state.textRects) {
    const bins=new Uint32Array(256);
    const left=Math.max(0,Math.floor(r.x*sx)),right=Math.min(png.width,Math.ceil((r.x+r.w)*sx));
    const top=Math.max(0,Math.floor(r.y*sy)),bottom=Math.min(png.height,Math.ceil((r.y+r.h)*sy));
    for (let y=top;y<bottom;y++) for(let x=left;x<right;x++) {
      const idx=(y*png.width+x)*4;
      bins[Math.round(lightness(idx))]++;
    }
    const count=(right-left)*(bottom-top);
    if(count<24)continue;
    let sum=0,low=0,high=255;
    for(let i=0;i<256;i++){sum+=bins[i];if(sum>=Math.max(4,count*.02)){low=i;break;}}
    sum=0;
    for(let i=255;i>=0;i--){sum+=bins[i];if(sum>=Math.max(4,count*.15)){high=i;break;}}
    best=Math.max(best,high-low);
  }
  // Independent of DOM geometry, count ink below the fixed global bar. A white viewport
  // with an intact header must not pass merely because the DOM claims an announcement exists.
  let bodyInk=0;
  for(let y=Math.ceil(64*sy);y<png.height-4;y+=2) for(let x=8;x<png.width-8;x+=2) {
    const i=(y*png.width+x)*4;
    if (lightness(i)<170) bodyInk++;
  }
  return {score:best,bodyInk};
}

async function activate(page, selector, input) {
  const button=page.locator(selector);
  if (input==='keyboard') {
    await button.focus(); await page.keyboard.press('Enter');
  } else {
    const pos=await button.evaluate(el=>{
      const b=el.getBoundingClientRect();
      return {x:b.left+b.width/2,y:b.top+b.height/2};
    });
    if(input==='touch')await page.touchscreen.tap(pos.x,pos.y); else await page.mouse.click(pos.x,pos.y);
  }
}

async function probeCase(browser, base, options) {
  const {viewport,input}=options;
  const context=await browser.newContext({viewport,screen:viewport,deviceScaleFactor:1,
    isMobile:input==='touch',hasTouch:input==='touch',locale:'zh-CN'});
  const errors=[],rounds=[];
  try {
    const page=await context.newPage();
    page.setDefaultTimeout(6000);
    page.on('pageerror',e=>errors.push(e.message));
    const published=await (await context.request.get(new URL('data/v1/overview.json',base).href)).json();
    const testTime=new Date(published.generatedAt);
    await context.route('**/*',async route=>{
      const url=new URL(route.request().url());
      if (url.origin!==new URL(base).origin || (options.dataOffline && /\/data\/(?:releases|v1)\//.test(url.pathname))) return route.abort();
      // The app calibrates its clock from this response. Use the same instant as the browser.
      if (url.pathname.endsWith('/data/v1/overview.json')) {
        const response=await route.fetch();
        return route.fulfill({response,headers:{...response.headers(),date:testTime.toUTCString()}});
      }
      return route.continue();
    });
    await page.clock.setFixedTime(testTime);
    const home=options.surface==='schedule';
    const url=home ? base : new URL(options.route || 'games/genshin/',base).href;
    await page.goto(url,{waitUntil:'load'});
    const selector=home ? '#schedule button[data-more^="agenda-ending-"]' : '#announcements [data-more="notices"]';
    const button=page.locator(selector);
    await button.waitFor();
    // Wait for complete-data hydration so a boot-time background refresh isn't mistaken for a click.
    await page.waitForFunction(() => !document.querySelector('[data-refresh]')?.disabled);
    let documentRequests=0;
    page.on('request',req=>{if(req.isNavigationRequest() && req.frame()===page.mainFrame())documentRequests++;});
    await button.evaluate(el=>{window.__collapseRefs={button:el,main:document.querySelector('main'),hero:document.querySelector('#hero-title')};});
    for (let i=0;i<(options.repeats || 2);i++) {
      await button.evaluate(el=>el.scrollIntoView({behavior:'instant',block:'center'}));await frame(page);
      const collapsed=await inspect(page,selector);
      await activate(page,selector,input);
      await page.waitForFunction(sel=>document.querySelector(sel)?.getAttribute('aria-expanded')==='true',selector);
      await frame(page);
      const expanded=await inspect(page,selector);
      // Go all the way down first, exactly as a reader who has finished the expanded list.
      await page.evaluate(()=>scrollTo({top:document.scrollingElement.scrollHeight,behavior:'instant'}));await frame(page);
      const atBottom=await inspect(page,selector);
      if (!atBottom.buttonVisible) {
        // Other sections or a large mobile footer can put the actual control just above the viewport.
        await button.evaluate(el=>el.scrollIntoView({behavior:'instant',block:'center'}));await frame(page);
      }
      const beforeCollapse=await inspect(page,selector);
      assert.ok(beforeCollapse.buttonVisible,'Collapse must be activated by a real, hit-testable control');
      await activate(page,selector,input);
      await page.waitForFunction(sel=>document.querySelector(sel)?.getAttribute('aria-expanded')==='false',selector);
      await frame(page);
      const immediate=await inspect(page,selector);
      const png=await page.screenshot({scale:'css'});
      const {score,bodyInk}=paintScore(png,immediate);
      if (options.onPaint) await options.onPaint(i, png);
      await frame(page);
      const settled=await inspect(page,selector);
      rounds.push({collapsed,expanded,atBottom,beforeCollapse,immediate,settled,score,bodyInk});
    }
    return {engine:browser.browserType().name(),version:browser.version(),viewport,input,url,
      surface:options.surface || "notices",documentRequests,errors,rounds};
  } finally { await context.close(); }
}

function verify(result) {
  assert.deepEqual(result.errors,[]);
  assert.equal(result.documentRequests,0,'Pagination must not trigger navigation');
  for(const r of result.rounds) {
    assert.ok(r.expanded.rows>r.collapsed.rows,'Expand once must show the complete list');
    assert.ok(Math.abs(r.expanded.scroll-r.collapsed.scroll)<=4,'Expanding changed the reader’s scroll position');
    const advertised=r.collapsed.label.match(/([0-9]+)\s*项/);
    if(advertised)assert.equal(r.expanded.rows,Number(advertised[1]));
    assert.ok(Math.abs(r.atBottom.scroll-r.atBottom.max)<=3,'Test did not reach the true document bottom');
    if (result.surface==='notices')
      assert.ok(r.beforeCollapse.scroll>r.collapsed.max+15,'Test must collapse below the old document bounds');
    for(const state of [r.immediate,r.settled]) {
      const reason=JSON.stringify({engine:result.engine,viewport:result.viewport,scroll:state.scroll,
        windowScroll:state.windowScroll,max:state.max,visualTop:state.visualTop,visualMax:state.visualMax,
        buttonY:state.buttonY,rows:state.rows,paint:r.score});
      assert.ok(state.scroll>=-3 && state.scroll<=state.max+3 && state.windowScroll<=state.max+3 &&
        state.visualTop>=-3 && state.visualTop<=state.visualMax+3,'Viewport outside the shortened document: '+reason);
      assert.ok(state.buttonVisible && state.textRects.length,'Collapsed list must still be visible and hit-testable: '+reason);
      assert.equal(state.rows,r.collapsed.rows);
      assert.equal(state.href,result.url);
      assert.ok(state.sameMain && state.sameHero && state.sameButton,'Pagination replaced unrelated content or the active control: '+reason);
      if(result.input==='keyboard')assert.equal(state.buttonFocused,true,'Keyboard focus must stay on the toggle');
    }
    assert.ok(r.score>36 && r.bodyInk>12,'The composited screenshot must show actual text in the shortened list/control');
  }
}

module.exports = async function listCollapse(browser,base) {
  const cases=[
    {viewport:{width:1291,height:858},input:'mouse'},
    {viewport:{width:390,height:844},input:'touch'},
    {viewport:{width:320,height:568},input:'touch',dataOffline:true},
    {viewport:{width:820,height:900},input:'keyboard'},
    {viewport:{width:390,height:844},input:'touch',surface:'schedule',repeats:1}
  ];
  for(const item of cases) verify(await probeCase(browser,base,item));
};
module.exports.probeCase=probeCase;
module.exports.verify=verify;
