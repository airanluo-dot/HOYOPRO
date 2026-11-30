const assert = require('node:assert/strict');
const {PNG} = require('pngjs');
const fs = require('node:fs/promises');
const path = require('node:path');
function rgb(hex) { return [1,3,5].map(offset=>parseInt(hex.slice(offset,offset+2),16)); }
function luminance(hex) { const c=rgb(hex).map(v=>v/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4); return c[0]*.2126+c[1]*.7152+c[2]*.0722; }
function contrast(a,b){const l=[luminance(a),luminance(b)].sort((x,y)=>y-x);return (l[0]+.05)/(l[1]+.05);}
module.exports = async function verifyArtworkFill(browser,base) {
  const maps = await Promise.all(['games','events'].map(async n=>JSON.parse(await fs.readFile(path.join(__dirname,'../public/assets',n+'.json'),'utf8'))));
  const themes=new Map();
  for(const entry of maps.flatMap(Object.values)) {
    for (const key of ['seed','background','foreground','link']) assert.match(entry.theme?.[key] || '',/^#[a-f\d]{6}$/i);
    assert.ok(contrast(entry.theme.background,entry.theme.foreground)>=4.5,'Readable text on themed artwork');
    assert.ok(contrast(entry.theme.background,entry.theme.link)>=4.5,'Readable links on themed artwork');
    themes.set(entry.src,entry.theme);themes.set(entry.small,entry.theme);
  }
  const page=await browser.newPage({reducedMotion:'reduce',deviceScaleFactor:1});
  try {
    for(const viewport of [{width:1291,height:858},{width:390,height:844}]) {
      await page.setViewportSize(viewport);await page.goto(base,{waitUntil:'domcontentloaded'});
      await page.locator('#hero-title').waitFor();const hero=page.locator('.hero').first();
      await hero.locator('img').first().evaluate(el=>el.decode());
      const data=await hero.evaluate(stage=>{
        const img=stage.querySelector('.hero-img'), area=stage.getBoundingClientRect(), box=img.getBoundingClientRect();
        const source=new URL(img.currentSrc).pathname.split('/assets/')[1];
        const points=[[5,8],[area.width-6,8]];
        const w=box.width,h=box.height,scale=Math.min(w/img.naturalWidth,h/img.naturalHeight);
        const sideGap=(w-img.naturalWidth*scale)/2,verticalGap=(h-img.naturalHeight*scale)/2;
        if(getComputedStyle(img).objectFit==='contain') {
          if(sideGap>8){ for(const y of [.15,.5,.85]) for(const x of [3,w-4]) points.push([box.x-area.x+x,box.y-area.y+h*y]); }
          if(verticalGap>8){ for(const x of [.15,.5,.85]) for(const y of [3,h-4]) points.push([box.x-area.x+w*x,box.y-area.y+y]); }
        }
        return {src:'assets/'+source,background:getComputedStyle(stage).getPropertyValue('--art-bg').trim(),points};
      });
      const expected=themes.get(data.src)?.background;
      assert.equal(data.background.toLowerCase(),expected?.toLowerCase(),`Image color source mismatch: ${data.src}`);
      const img=PNG.sync.read(await hero.screenshot({animations:'disabled'}));
      for(const [a,b] of data.points){const x=Math.floor(a),y=Math.floor(b);if(x<0||y<0||x>=img.width||y>=img.height)continue;
        const i=(y*img.width+x)*4;assert.deepEqual([...img.data.slice(i,i+3)],rgb(expected),`Fill varies at ${x},${y} in ${viewport.width}px view`);}
    }
  } finally {await page.close();}
};
