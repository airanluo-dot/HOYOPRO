// Interaction coverage uses a local gallery with no requests to Apple or game services.
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const http = require('node:http');
const path = require('node:path');
const { chromium } = require('playwright');
const modulePath = path.join(__dirname, '../public/gallery.mjs');
const games=Array.from({length:10},(_,i)=>'游戏 '+(i+1));
const slides = games.map((n,i) => '<article class="gallery-item" id="slide-'+i+'"><a href="#item-'+i+'">'+n+'</a></article>').join('');
const buttons = games.map((_,i) => '<button role="tab" data-gallery-index="'+i+'">项目 '+(i+1)+'</button>').join('');
const fixture = '<!doctype html><meta name="viewport" content="width=device-width"><title>Gallery test</title><style>' +
  '*{box-sizing:border-box}body{margin:0}.frame{overflow:hidden;width:100%}.rail{position:relative;display:flex;gap:12px;width:100%}' +
  '.gallery-item{flex:0 0 72%;height:240px;background:#dedede}.after{height:150vh}button{min-width:44px;min-height:44px}</style>' +
  '<section id="gallery"><div class="frame" data-gallery-viewport><div class="rail" data-gallery-track>'+slides+'</div></div>' +
  '<div role="tablist">'+buttons+'</div><button data-gallery-prev>上一项</button><button data-gallery-play>播放</button><button data-gallery-next>下一项</button>' +
  '</section><div class="after"></div><script type="module">import {mountGallery} from "/gallery.mjs";window.unmount=mountGallery(document.querySelector("section"));</script>';
const server = http.createServer(async (req,res) => {
  res.setHeader('content-type',req.url==='/gallery.mjs'?'text/javascript':'text/html; charset=utf-8');
  res.end(req.url==='/gallery.mjs'?await fs.readFile(modulePath):fixture);
});
(async()=>{
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  const b=await chromium.launch();
  const url='http://127.0.0.1:'+server.address().port+'/';
  async function centered(page,index) {
    await page.waitForFunction(i=>{
      const viewport=document.querySelector('[data-gallery-viewport]').getBoundingClientRect();
      const el=document.querySelectorAll('.gallery-item:not([data-gallery-clone])')[i].getBoundingClientRect();
      return Math.abs((el.x+el.width/2)-(viewport.x+viewport.width/2)) < 1.5;
    },index,{timeout:2500});
    assert.equal(await page.locator('[role=tab][aria-selected=true]').getAttribute('data-gallery-index'),String(index));
  }
  try{
    const page=await b.newPage({viewport:{width:1120,height:720}});
    await page.goto(url);await centered(page,0);
    await page.locator('[data-gallery-prev]').click();await centered(page,9);
    await page.locator('[data-gallery-next]').click();await centered(page,0);
    await page.locator('[data-gallery-index="1"]').click();
    await page.waitForTimeout(90);await page.keyboard.press('ArrowRight');await centered(page,2);
    await page.keyboard.press('Home');await centered(page,0);
    assert.equal(await page.locator('[data-gallery-clone]').count(),2);
    assert.equal(await page.locator('.gallery-item:not([inert])').count(),1);
    await page.setViewportSize({width:390,height:844});await centered(page,0);
    // Explicit play runs after a user action, while out-of-view content pauses.
    await page.locator('[data-gallery-play]').click();
    await page.waitForFunction(()=>document.querySelector('#gallery').dataset.playing==='true');
    await page.waitForFunction(()=>document.querySelector('#gallery').dataset.galleryActive==='1', null, {timeout:7000});
    await centered(page,1);
    await page.evaluate(()=>window.scrollTo(0,document.body.scrollHeight));
    await page.waitForFunction(()=>document.querySelector('#gallery').dataset.playing==='false');
    await page.evaluate(()=>window.unmount());
    assert.equal(await page.locator('[data-gallery-clone]').count(),0);
    await page.close();

    const phone=await b.newPage({viewport:{width:390,height:844},hasTouch:true,isMobile:true,reducedMotion:'reduce'});
    await phone.goto(url);await centered(phone,0);
    assert.equal(await phone.locator('[data-gallery-play]').isDisabled(),true);
    assert.equal(await phone.locator('#gallery').getAttribute('data-playing'),'false');
    const cdp=await phone.context().newCDPSession(phone);
    const touch=(type,x)=>cdp.send('Input.dispatchTouchEvent',{type,touchPoints:x==null?[]:[{x,y:100}]});
    await touch('touchStart',290);
    for(const x of [278,247,198,153,112,75]) {await touch('touchMove',x);await phone.waitForTimeout(16);}
    await touch('touchEnd');
    await centered(phone,1);
    assert.equal(await phone.locator('[data-gallery-track]').evaluate(el=>getComputedStyle(el).transitionDuration),'0s');
    await phone.close();
    console.log('Gallery centering, wrapping, interruption, keyboard, autoplay, visibility, touch and reduced motion passed.');
  }finally{await b.close();server.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
