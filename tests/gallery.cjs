// Exercise the shared controller with native browser input and the production gallery styles.
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const http = require('node:http');
const path = require('node:path');
const { chromium, webkit } = require('playwright');

const publicDir = path.join(__dirname, '../public');
const count = 10;
function fixtureGallery(id) {
  const slides = Array.from({length:count}, (_, i) =>
    '<article class="gallery-item" id="'+id+'-slide-'+i+'"><a href="#item-'+i+'">游戏 '+i+'</a></article>').join('');
  return '<section id="'+id+'" class="game-gallery"><div class="gallery-stage"><div data-gallery-viewport tabindex="0"><div data-gallery-track>'+slides+'</div></div>'+
    '</div></section>';
}
function markBounds(button) {
  const mask=button.firstElementChild, rect=mask.getBoundingClientRect();
  const clip=getComputedStyle(mask,'::before').transform;
  const inset=clip==='none' ? 0 : new DOMMatrixReadOnly(clip).m41;
  return {left:rect.left+inset,right:rect.right,width:rect.width-inset,y:rect.y,height:rect.height};
}
const fixture = '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Gallery test</title>'+
  '<link rel="stylesheet" href="/style.css"><link rel="stylesheet" href="/gallery.css">'+
  '<style>body{margin:0}.game-gallery{padding:0}.gallery-item{flex:0 0 72%;height:240px;background:#ddd}.after{height:160vh}</style>'+
  fixtureGallery('gallery')+'<div class="after"></div>'+fixtureGallery('second')+
  '<script type="module">import {mountGallery,galleryControls} from "/gallery.mjs";'+
  'window.markBounds='+markBounds.toString()+';'+
  'for (const el of document.querySelectorAll(".gallery-stage")) {'+
    'el.insertAdjacentHTML("beforeend",galleryControls(Array.from(el.querySelectorAll("article"),card=>card.textContent)));}'+
  'window.remount=(state,dwellMs=2500)=>{window.unmount=mountGallery(document.querySelector("#gallery"),{dwellMs,state});};window.remount();'+
  'window.unmountSecond=mountGallery(document.querySelector("#second"),{dwellMs:2500});</script>';

const server = http.createServer(async (req,res) => {
  const pathname = new URL(req.url, 'http://localhost').pathname;
  if (pathname==='/') return res.writeHead(200, {'content-type':'text/html;charset=utf-8'}).end(fixture);
  if (!/^\/[\w-]+\.(mjs|css)$/.test(pathname)) return res.writeHead(404).end();
  try {
    const bytes = await fs.readFile(path.join(publicDir,pathname.slice(1)));
    res.writeHead(200, {'content-type':pathname.endsWith('.css')?'text/css':'text/javascript'}).end(bytes);
  } catch {res.writeHead(404).end();}
});

async function centered(page, index, timeout=4500) {
  const host='#gallery';
  await page.waitForFunction(({index,host})=>{
    const gallery=document.querySelector(host);
    const slide=gallery.querySelectorAll('.gallery-item:not([data-gallery-clone])')[index];
    const frame=gallery.querySelector('[data-gallery-viewport]');
    const viewport=frame.getBoundingClientRect();
    const box=slide.getBoundingClientRect();
    const padding=getComputedStyle(frame).scrollPaddingLeft;
    const inset=padding.endsWith('%')?frame.clientWidth*parseFloat(padding)/100:parseFloat(padding)||0;
    const offset=getComputedStyle(slide).scrollSnapAlign.endsWith('start') ? box.x-viewport.x-inset
      : box.x+box.width/2-viewport.x-viewport.width/2;
    return gallery.dataset.galleryActive===String(index) && frame.style.scrollSnapType!=='none' && Math.abs(offset)<1.5;
  },{index,host},{timeout}).catch(async error=>{
    console.error('Gallery did not snap to slide',index,await page.locator(host).evaluate(el=>({
      active:el.dataset.galleryActive,playing:el.dataset.playing,visible:el.dataset.galleryVisible,
      selected:el.querySelector('[aria-selected="true"]')?.dataset.galleryIndex,
      scrollLeft:el.querySelector('[data-gallery-viewport]').scrollLeft
    })));
    throw error;
  });
  assert.equal(await page.locator(host+' [role=tab][aria-selected=true]').getAttribute('data-gallery-index'),String(index));
}

const activeTab='#gallery [data-gallery-index][aria-selected="true"]';
function fillProgress(tab) {
  const clock = tab.querySelector('.gallery-progress').getAnimations()[0];
  return clock.currentTime / clock.effect.getTiming().duration;
}
async function progress(page) {
  return page.locator(activeTab).evaluate(fillProgress);
}
async function progressing(page, lowerBound) {
  await page.waitForFunction(({selector,lowerBound})=>{
    const fill=getComputedStyle(document.querySelector(selector+' .gallery-progress'));
    return 1 + new DOMMatrixReadOnly(fill.transform).m41 / parseFloat(fill.width) > lowerBound;
  },{selector:activeTab,lowerBound});
}
async function playing(page, expected) {
  await page.waitForFunction(expected=>document.querySelector('#gallery').dataset.playing===String(expected),expected);
}

async function playback(browser,url) {
  const page=await browser.newPage({viewport:{width:1120,height:720}, reducedMotion:'no-preference'});
  try {
    await page.goto(url);
    await centered(page,0);
    await progressing(page,.1);
    const fillScale=await page.locator(activeTab+' .gallery-progress').evaluate(fill=>
      fill.getBoundingClientRect().width / fill.offsetWidth);
    assert.ok(Math.abs(fillScale-1)<.01,'The running fill must be painted at its displayed width');
    // Click where the sticky control is painted. Auto-scrolling an animated button into view
    // can move this short fixture out of its playback window before pointerup.
    async function pressPlayPause() {
      await page.locator('#gallery [data-gallery-viewport]').evaluate(el=>
        el.scrollIntoView({block:'center',behavior:'instant'}));
      const hit=await page.waitForFunction(()=>{
        const gallery=document.querySelector('#gallery');
        const button=gallery.querySelector('[data-gallery-play]');
        const box=button.getBoundingClientRect();
        const x=box.left+box.width/2, y=box.top+box.height/2;
        if (gallery.dataset.galleryVisible==='true' && button.contains(document.elementFromPoint(x,y))) return {x,y};
        return false;
      },null,{timeout:5000});
      const {x,y}=await hit.jsonValue();
      await hit.dispose();
      await page.mouse.click(x,y);
    }
    await pressPlayPause();
    await playing(page,false);
    const paused=await progress(page);
    const painted=await page.locator(activeTab+' .gallery-progress').evaluate(el=>{
      const fill=getComputedStyle(el);
      return 1 + new DOMMatrixReadOnly(fill.transform).m41 / parseFloat(fill.width);
    });
    assert.ok(Math.abs(painted-paused)<.035,'The visible fill represents the same playhead as slide advancement');
    await page.waitForTimeout(140);
    assert.equal(await progress(page),paused,'A paused slide keeps its visible progress');
    await pressPlayPause();
    await progressing(page,paused+.04);
    await page.evaluate(()=>scrollTo(0,innerHeight));
    await playing(page,false);
    const offscreen=await progress(page);
    await page.waitForTimeout(110);
    assert.equal(await progress(page),offscreen,'Scrolling out of view freezes the timeline');
    await page.evaluate(()=>scrollTo(0,0));
    await progressing(page,offscreen+.03);
    await page.evaluate(()=>window.dispatchEvent(new Event('blur')));
    await playing(page,false);
    await page.evaluate(()=>window.dispatchEvent(new Event('focus')));
    await playing(page,true);

    // Start from a known paused slide. Record positions inside the page so a slow
    // automation round trip cannot skip over the 1s transition being tested.
    await page.evaluate(()=>{
      window.unmount();
      window.remount({index:0,elapsed:0,wantsPlay:false});
    });
    await centered(page,0);
    const sawHandoff=await page.locator('#gallery').evaluate(gallery=>new Promise(resolve=>{
      const tabs=gallery.querySelectorAll('[data-gallery-index]');
      const rail=gallery.querySelector('[data-gallery-viewport]');
      const card=rail.querySelector('.gallery-item:not([inert])');
      const startX=card.getBoundingClientRect().left, parked=rail.scrollLeft;
      const started=performance.now();
      function sample() {
        const widths=[tabs[0],tabs[1]].map(tab=>window.markBounds(tab).width);
        const moved=startX-card.getBoundingClientRect().left;
        if (moved>20 && widths.every(w=>w>8 && w<48)) return resolve(rail.scrollLeft===parked);
        if (performance.now()-started>1800) return resolve(false);
        requestAnimationFrame(sample);
      }
      tabs[1].focus({preventScroll:true});
      tabs[1].click();
      requestAnimationFrame(sample);
    }));
    assert.ok(sawHandoff,'The artwork moves and the tabs share the pill while native scroll stays parked');
    await page.keyboard.press('ArrowRight'); // Interrupt the first transition.
    await centered(page,2);
    await playing(page,false);
    const handoffError=await page.locator('#gallery').evaluate(gallery=>new Promise((resolve,reject)=>{
      const rail=gallery.querySelector('[data-gallery-viewport]');
      const card=rail.querySelector('.gallery-item:not([inert])');
      const startX=card.getBoundingClientRect().left, origin=rail.scrollLeft;
      const scrollTo=rail.scrollTo.bind(rail), started=performance.now();
      gallery.querySelector('[data-gallery-index="3"]').click();
      function sample() {
        if(startX-card.getBoundingClientRect().left<20) {
          if(performance.now()-started>2000) return reject(Error('The slide did not start moving'));
          return requestAnimationFrame(sample);
        }
        // The compositor can apply the first wheel delta before our passive listener runs.
        scrollTo({left:rail.scrollLeft+32,behavior:'instant'});
        const before=card.getBoundingClientRect().left;
        const expected=origin+startX-before;
        let committed;
        rail.scrollTo=options=>{committed=options.left;scrollTo(options);};
        rail.dispatchEvent(new WheelEvent('wheel',{deltaX:32,bubbles:true}));
        delete rail.scrollTo;
        resolve(Math.max(Math.abs(committed-expected),Math.abs(card.getBoundingClientRect().left-before)));
      }
      requestAnimationFrame(sample);
    }));
    assert.ok(handoffError<1.5,'Taking over a moving slide preserves the first native wheel delta');
    await page.keyboard.press('Home');
    await centered(page,0);
    await page.keyboard.press('ArrowLeft');
    await centered(page,count-1);
    await pressPlayPause(); // Completing the last slide loops automatically.
    assert.equal(await page.locator('#gallery').getAttribute('data-playing'),'true','Last slide must actually begin playback after the trusted click');
    await centered(page,0,10000); // Includes the entire last slide's dwell and animated wrap.
    await playing(page,true);
    await progressing(page,.025);
    assert.equal(await page.locator('#gallery .gallery-item:not([inert])').count(),1);
    const copies=page.locator('#gallery [data-gallery-track] > [data-gallery-clone]');
    const names=Array.from({length:count},(_,i)=>'游戏 '+i);
    assert.deepEqual(await copies.allTextContents(),[...names,...names]);
    assert.ok(await copies.evaluateAll(items=>items.every(el=>el.inert && el.getAttribute('aria-hidden')==='true')));
    assert.equal(await page.locator('#second').getAttribute('data-gallery-active'),'0');
    await page.setViewportSize({width:390,height:844});
    await centered(page,0);
    const saved=await page.evaluate(()=>window.unmount());
    assert.equal(await page.locator('#gallery [data-gallery-clone]').count(),0);
    assert.equal(await page.locator('#second [data-gallery-track] > [data-gallery-clone]').count(),count*2);
    assert.equal(await page.locator('#gallery').getAttribute('data-playing'),null);
    await page.evaluate(saved=>window.remount(saved),saved);
    await centered(page,0);
    assert.ok(await progress(page)>=saved.elapsed/2500-.02,'Rebuilding the gallery must keep its elapsed playback time');
    await playing(page,true);
  } finally {await page.close();}
}

async function wheel(browser,url) {
  const page=await browser.newPage({viewport:{width:1120,height:740}, reducedMotion:'no-preference'});
  try {
    await page.goto(url);
    await centered(page,0);
    await playing(page,true);
    const frame=page.locator('#gallery [data-gallery-viewport]');
    const bounds=await frame.boundingBox();
    await page.mouse.move(bounds.x+bounds.width/2,bounds.y+bounds.height/2);
    const originalScroll=await page.evaluate(()=>scrollY);
    const forward=[55,110,180,175,115,75,40,22,11,6,3,1];
    async function sendWheel(direction) {
      for(const dx of forward) {
        await page.mouse.wheel(direction*dx,0);
        await page.waitForTimeout(14);
      }
    }
    // Some automation ports dispatch delta-only wheel packets without a release phase.
    // Measure what the same snap rail does without any JS controller for this input.
    await frame.evaluate(el=>{
      const bare=el.cloneNode(true), x=el.scrollLeft;
      window.unmount();
      window.originalRail=el;
      el.replaceWith(bare);
      bare.scrollLeft=x;
    });
    const nativeSnapped={};
    for (const direction of [1,-1]) {
      await sendWheel(direction);
      await frame.evaluate(el=>new Promise(resolve=>{
        let previous=el.scrollLeft, idle=performance.now();
        function sample(now) {
          if(el.scrollLeft!==previous) {previous=el.scrollLeft;idle=now;}
          if(now-idle>=350) resolve(); else requestAnimationFrame(sample);
        }
        requestAnimationFrame(sample);
      }));
      nativeSnapped[direction]=await frame.evaluate(el=>{
        const r=el.getBoundingClientRect(),middle=r.left+el.clientWidth/2;
        return [...el.querySelectorAll('.gallery-item')].some(slide=>{
          const b=slide.getBoundingClientRect();return Math.abs(b.left+b.width/2-middle)<1.5;
        });
      });
    }
    await frame.evaluate(el=>{el.replaceWith(window.originalRail);window.remount({index:0,elapsed:0,wantsPlay:true});});
    await centered(page,0);
    await frame.evaluate(el=>{
      el.addEventListener('wheel',event=>{
        const trace=window.wheelTrace;
        if (!trace) return;
        trace.lastWheel=performance.now();
        trace.input+=event.deltaX;
      },{passive:true});
      el.addEventListener('scroll',()=>{
        const trace=window.wheelTrace;
        if (!trace) return;
        const offset=el.scrollLeft-trace.origin;
        trace.minimum=Math.min(trace.minimum,offset);
        trace.maximum=Math.max(trace.maximum,offset);
        trace.lastScroll=performance.now();
      },{passive:true});
    });
    // A two-finger sweep has a burst of sideways deltas followed by a shrinking inertia tail.
    async function sweep(direction) {
      const start=await frame.evaluate(el=>{
        window.wheelTrace={origin:el.scrollLeft,minimum:0,maximum:0,input:0,lastScroll:0,lastWheel:0};
        return Number(el.closest('section').dataset.galleryActive);
      });
      await sendWheel(direction);
      // Native wheel acceleration and inertia vary across macOS, GTK and Chromium.
      // Verify movement, an idle scrollport and a real selected slide, allowing different distances.
      await page.waitForFunction(({start,direction})=>{
        const trace=window.wheelTrace;
        const gallery=document.getElementById('gallery');
        const moved=direction>0 ? trace.maximum>8 : trace.minimum< -8;
        return trace.input*direction>0 && moved && performance.now()-Math.max(trace.lastWheel,trace.lastScroll)>300
          && Number(gallery.dataset.galleryActive)!==start && gallery.dataset.playing==='false';
      },{start,direction},{timeout:8000}).catch(async error=>{
        console.error('Native wheel did not settle',await frame.evaluate(el=>({
          ...window.wheelTrace,scrollLeft:el.scrollLeft,active:el.closest('section').dataset.galleryActive,
          playing:el.closest('section').dataset.playing,pageY:scrollY
        })));
        throw error;
      });
      const selected=Number(await page.locator('#gallery').getAttribute('data-gallery-active'));
      const nearest=await frame.evaluate(el=>{
        const r=el.getBoundingClientRect(),middle=r.left+el.clientWidth/2;
        const items=[...el.querySelectorAll('.gallery-item')];
        const distance=item=>{const b=item.getBoundingClientRect();return Math.abs(b.left+b.width/2-middle);};
        return items.reduce((a,b)=>distance(a)<distance(b)?a:b).textContent;
      });
      assert.equal(nearest,'游戏 '+selected,'Even between snap points the pager follows the physically nearest card');
      if (nativeSnapped[direction]) await centered(page,selected);
    }
    await sweep(1);
    await playing(page,false);
    assert.equal(await page.evaluate(()=>scrollY),originalScroll);
    await sweep(-1);
    assert.equal(await page.evaluate(()=>scrollY),originalScroll);

    // Move by a measured native scroll stride at each edge to isolate the wrap from wheel acceleration.
    // Fresh scrolling node: a wheel stream without a platform end phase can remain latched.
    await page.reload();
    await page.evaluate(()=>{window.unmount();window.remount({index:0,elapsed:0,wantsPlay:false});});
    await centered(page,0);
    async function stride(direction) {
      await frame.evaluate((el,direction)=>{
        const [first,second]=el.querySelectorAll('.gallery-item:not([data-gallery-clone])');
        const distance=second.getBoundingClientRect().x-first.getBoundingClientRect().x;
        el.scrollBy({left:direction*distance,behavior:'instant'});
      },direction);
    }
    await stride(-2);
    await centered(page,count-2);
    await stride(3);
    await centered(page,1);
    await stride(-1);
    await centered(page,0);
    const zoomReserved=await frame.evaluate(el=>{
      const event=new WheelEvent('wheel',{deltaY:-10,ctrlKey:true,bubbles:true,cancelable:true});
      return el.dispatchEvent(event);
    });
    assert.ok(zoomReserved,'Pinch-to-zoom must remain a browser gesture');
    await page.mouse.wheel(0,370);
    await page.waitForFunction(y=>scrollY>y+60,originalScroll);
    assert.equal(await page.locator('#gallery').getAttribute('data-gallery-active'),'0');
  } finally {await page.close();}
}

async function holdBetweenSnaps(browser,url) {
  const page=await browser.newPage({viewport:{width:1307,height:806}});
  try {
    await page.goto(url);
    await centered(page,0);
    await page.evaluate(()=>{window.unmount();window.remount({index:0,elapsed:0,wantsPlay:false});});
    await centered(page,0);
    // Park the native scrollport between snap targets to model a finger holding still.
    // A scroll notification or a 200ms gap must not hand control back to script.
    const frame=page.locator('#gallery [data-gallery-viewport]');
    const cycles=await frame.evaluate(el=>{
      const lefts=[...el.querySelectorAll('[data-gallery-track] > .gallery-item')].map(card=>card.getBoundingClientRect().left);
      const count=el.querySelectorAll('.gallery-item:not([data-gallery-clone])').length;
      return [lefts[count]-lefts[0],lefts[count*2]-lefts[count]];
    });
    for (const length of cycles) assert.ok(Math.abs(length-Math.round(length))<.04,
      'Equivalent artwork must land on the same pixel grid at both joins');
    const start=await frame.evaluate(el=>{
      const items=el.querySelectorAll('.gallery-item:not([data-gallery-clone])');
      const stride=items[1].getBoundingClientRect().left-items[0].getBoundingClientRect().left;
      const nativeScrollTo=el.scrollTo.bind(el);
      window.corrections=[];
      el.scrollTo=(...args)=>{window.corrections.push(args);return nativeScrollTo(...args);};
      el.style.scrollSnapType='none';
      nativeScrollTo({left:el.scrollLeft+stride*.65,behavior:'instant'});
      return el.scrollLeft;
    });
    await page.waitForFunction(()=>document.querySelector('#gallery')?.dataset.galleryActive==='1');
    await page.waitForTimeout(300);
    const held=await frame.evaluate(el=>{
      const tabs=el.closest('section').querySelectorAll('[data-gallery-index]');
      return {position:el.scrollLeft,corrections:window.corrections.length,
        widths:[tabs[0],tabs[1]].map(dot=>window.markBounds(dot).width)};
    });
    assert.equal(held.corrections,0,'The controller must not force a snap during a short hold');
    assert.ok(Math.abs(held.position-start)<1);
    assert.ok(Math.abs(held.widths[0]-(8+40*.35))<1 && Math.abs(held.widths[1]-(8+40*.65))<1,
      'Pagination follows the actual position between the two cards');
    await frame.evaluate(el=>{el.style.removeProperty('scroll-snap-type');});
    await page.waitForFunction(()=>{
      const host=document.getElementById('gallery'), rail=host.querySelector('[data-gallery-viewport]');
      const box=rail.getBoundingClientRect(), middle=box.left+rail.clientWidth/2;
      const item=host.querySelector('.gallery-item:not([inert])').getBoundingClientRect();
      return Math.abs(item.left+item.width/2-middle)<1.5;
    });
    assert.equal(await page.evaluate(()=>window.corrections.length),0,'Ordinary native snapping needs no scripted scroll');
  } finally {await page.close();}
}

async function verifyEndIndicators(browser,url) {
  const page=await browser.newPage({reducedMotion:'reduce'});
  try {
    for(const width of [1307,390,320]) {
      await page.setViewportSize({width,height:806});
      await page.goto(url);
      await centered(page,0);
      for(const index of [8,9,0]) {
        const tab=page.locator('#gallery [data-gallery-index]').nth(index);
        await tab.evaluate(el=>el.click());
        await centered(page,index);
        const state=await tab.evaluate(button=>{
          const list=button.parentElement;
          const bounds=list.getBoundingClientRect();
          const marks=[...list.querySelectorAll('button')].map(window.markBounds);
          const selected=window.markBounds(button);
          return {visible:marks.every(r=>r.left>=bounds.left+4 && r.right<=bounds.right-4),
            width:selected.width,fillWidth:button.querySelector('.gallery-progress').offsetWidth,overflow:list.scrollWidth-list.clientWidth,
            rightCapHit:button.contains(document.elementFromPoint(selected.right-1,selected.y+selected.height/2))};
        });
        assert.ok(state.visible && state.overflow<=1 && state.rightCapHit,'Clipped pager at '+width+', tab '+index+': '+JSON.stringify(state));
        assert.ok(Math.abs(state.width-(width<735?32:48))<1);
        assert.ok(Math.abs(state.width-state.fillWidth)<1,'The active pill must retain native resolution at every viewport width');
      }
    }
  } finally {await page.close();}
}

async function continuousRunway(browser,url) {
  const page=await browser.newPage({viewport:{width:1307,height:806}});
  try {
    await page.goto(url);
    await centered(page,0);
    await page.evaluate(()=>{window.unmount();window.remount({index:9,elapsed:0,wantsPlay:false});});
    await centered(page,9);
    const result=await page.locator('#gallery [data-gallery-viewport]').evaluate(async rail=>{
      const cards=[...rail.querySelectorAll('.gallery-item')];
      const real=cards.filter(card=>!card.hasAttribute('data-gallery-clone'));
      const stride=real[1].getBoundingClientRect().x-real[0].getBoundingClientRect().x;
      const count=real.length;
      const frame=()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
      const box=rail.getBoundingClientRect(),middle=box.left+rail.clientWidth/2;
      function phase() {
        let nearest, offset=Infinity;
        for(const card of cards) {
          const r=card.getBoundingClientRect();
          const distance=r.left+r.width/2-middle;
          if(Math.abs(distance)<Math.abs(offset)) {nearest=card;offset=distance;}
        }
        return real.findIndex(card=>card.textContent===nearest.textContent)-offset/stride;
      }
      rail.style.scrollSnapType='none'; // Sample the trajectory while contact is still active.
      let maxError=0;
      for(const direction of [1,-1]) {
        for(let i=0;i<count*4;i++) {
          const before=phase(), step=direction*.69;
          rail.scrollBy({left:stride*step,behavior:'instant'});
          await frame();
          const delta=(phase()-before+count*1.5)%count-count/2;
          maxError=Math.max(maxError,Math.abs(delta-step));
        }
      }
      // A packet large enough to reach either physical limit must leave room for the next one.
      const headroom=[];
      for(const end of [true,false]) {
        rail.scrollTo({left:end?rail.scrollWidth:0,behavior:'instant'});
        await frame();
        headroom.push(Math.min(rail.scrollLeft,rail.scrollWidth-rail.clientWidth-rail.scrollLeft)/stride);
      }
      rail.style.removeProperty('scroll-snap-type');
      return {maxError,headroom};
    });
    assert.ok(result.maxError<.006,'Continuous fast travel lost part of an input: '+JSON.stringify(result));
    assert.ok(result.headroom.every(value=>value>=1),'A physical end stop remained visible: '+JSON.stringify(result));
  } finally {await page.close();}
}

async function touch(browser,url) {
  const phone=await browser.newPage({viewport:{width:390,height:844},hasTouch:true,isMobile:true,reducedMotion:'reduce'});
  try {
    await phone.goto(url);
    await centered(phone,0);
    await playing(phone,false);
    const toggle=phone.locator('#gallery [data-gallery-play]');
    assert.equal(await toggle.isEnabled(),true);
    await toggle.tap();await playing(phone,true);
    await toggle.tap();await playing(phone,false);
    const cdp=await phone.context().newCDPSession(phone);
    const finger=(type,x)=>cdp.send('Input.dispatchTouchEvent',{type,touchPoints:x==null?[]:[{x,y:100}]});
    await finger('touchStart',285);
    for(const x of [269,245,208,173,136,111,93,85]) {
      await finger('touchMove',x);
      await phone.waitForTimeout(23);
    }
    await finger('touchEnd');
    await centered(phone,1);
    await playing(phone,false);
    assert.equal(await phone.evaluate(()=>location.hash),'','A swipe must not open a slide link');
    await phone.locator('#gallery .gallery-item:not([data-gallery-clone]) a').nth(1).tap();
    assert.equal(await phone.evaluate(()=>location.hash),'#item-1','Tapping the settled active card follows its link');
  } finally {await phone.close();}
}

async function scrollIntent(browser,url) {
  const page=await browser.newPage({viewport:{width:1120,height:740},reducedMotion:'no-preference'});
  try {
    await page.goto(url);
    await centered(page,0);
    await page.evaluate(()=>{window.unmount();window.remount({index:0,wantsPlay:true},30000);});
    await playing(page,true);
    const rail=page.locator('#gallery [data-gallery-viewport]');
    const x=await rail.evaluate(el=>el.scrollLeft);
    const box=await rail.boundingBox();
    await page.mouse.move(box.x+box.width*.5,box.y+box.height*.5);
    // An upward/downward swipe can begin with a tiny sideways twitch and end
    // with several horizontal-only momentum packets.
    for (const [dx,dy] of [[2,0],[0,10],[2,34],[-1,41],[1,15],[1,4],[3,1],[2,0]]) {
      await page.mouse.wheel(dx,dy);
    }
    await page.waitForFunction(()=>scrollY>5);
    await rail.evaluate(el=>{const r=el.getBoundingClientRect();scrollBy(0,r.top+r.height*.7);});
    await page.waitForTimeout(100);
    assert.equal(await page.locator('#gallery').getAttribute('data-playing'),'true','Partial visibility preserves ongoing playback');
    await page.evaluate(()=>scrollTo(0,0));
    await playing(page,true);
    assert.equal(await page.locator('#gallery').getAttribute('data-gallery-active'),'0');
    assert.ok(Math.abs(await rail.evaluate(el=>el.scrollLeft)-x)<1.5);
    await progressing(page,0);
    await page.waitForTimeout(350);
    await page.mouse.wheel(48,1);
    await playing(page,false);
    await page.evaluate(()=>scrollTo(0,innerHeight));await page.waitForTimeout(80);
    await page.evaluate(()=>scrollTo(0,0));await page.waitForTimeout(80);
    assert.equal(await page.locator('#gallery').getAttribute('data-playing'),'false','Returning must preserve an intentional pause');
  } finally {await page.close();}
}

async function previewClicks(browser,url,mobile=false) {
  const page=await browser.newPage({viewport:{width:mobile?390:1307,height:806},
    hasTouch:mobile,isMobile:mobile,reducedMotion:'reduce'});
  try {
    await page.goto(url);
    await centered(page,0);
    const rail=page.locator('#gallery [data-gallery-viewport]');
    async function point(direction, viewport=rail) {
      return viewport.evaluate((el,d)=>{
        const current=el.querySelector('.gallery-item:not([inert])');
        const neighbor=d<0?current.previousElementSibling:current.nextElementSibling;
        const r=neighbor.getBoundingClientRect(),v=el.getBoundingClientRect();
        const left=Math.max(v.left,r.left),right=Math.min(v.right,r.right);
        if(right-left<1) throw Error('Missing exposed side card');
        return {x:(left+right)/2,y:r.top+r.height*.5};
      },direction);
    }
    if (!mobile) {
      const {x,y}=await point(1);
      await page.mouse.move(x,y);await page.mouse.down();
      await page.mouse.move(x-14,y);await page.mouse.move(x,y);await page.mouse.up();
      assert.equal(await page.locator('#gallery').getAttribute('data-gallery-active'),'0','Dragging is not a preview click');
    }
    for (const [direction,index] of [[-1,9],[1,0],[1,1]]) {
      const {x,y}=await point(direction);
      if(mobile) await page.touchscreen.tap(x,y); else await page.mouse.click(x,y);
      await centered(page,index);
      assert.equal(await page.evaluate(()=>location.hash),'','Clicking a peek must not open its link');
    }
    await playing(page,false);
    const current=rail.locator('.gallery-item:not([inert]) a');
    if (mobile) await current.tap(); else await current.click();
    assert.equal(await page.evaluate(()=>location.hash),'#item-1','The current card retains its normal link');
    assert.equal(await page.locator('#second').getAttribute('data-gallery-active'),'0');
    const other=page.locator('#second [data-gallery-viewport]');
    await other.evaluate(el=>el.scrollIntoView({block:'center',behavior:'instant'}));
    const {x,y}=await point(-1,other);
    if(mobile) await page.touchscreen.tap(x,y); else await page.mouse.click(x,y);
    await page.waitForFunction(()=>document.getElementById('second').dataset.galleryActive==='9');
    assert.equal(await page.locator('#gallery').getAttribute('data-gallery-active'),'1','Galleries handle preview input independently');
  } finally {await page.close();}
}

(async()=>{
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  const url='http://127.0.0.1:'+server.address().port+'/';
  try {
    for (const engine of [chromium,webkit]) {
      const browser=await engine.launch();
      try {
        await playback(browser,url);
        await wheel(browser,url);
        await holdBetweenSnaps(browser,url);
        await verifyEndIndicators(browser,url);
        await continuousRunway(browser,url);
        await scrollIntent(browser,url);
        await previewClicks(browser,url);
        await previewClicks(browser,url,true);
        if (engine===chromium) await touch(browser,url);
        console.log(engine.name()+': gallery playback, live progress, looping, native wheel and lifecycle passed.');
      } finally {await browser.close();}
    }
  } finally {server.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
