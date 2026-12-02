const assert=require('node:assert/strict');
const {PNG}=require('pngjs');
const fs=require('node:fs/promises');
const path=require('node:path');
const {installHomeFixture}=require('./home-fixture.cjs');

function rgb(hex) { return [1,3,5].map(index=>parseInt(hex.slice(index,index+2),16)); }
function luminance(hex) {
  const [r,g,b]=rgb(hex).map(v=>v/255).map(v=> v<=.04045 ? v/12.92 : ((v+.055)/1.055)**2.4);
  return .2126*r+.7152*g+.0722*b;
}
function contrast(a,b) {const [l,d]=[luminance(a),luminance(b)].sort((x,y)=>y-x);return (l+.05)/(d+.05);}
function validateManifests(maps) {
  const themes=new Map();
  for(const entry of maps.flatMap(Object.values)){
    if(!entry.src) {
      assert.ok(!entry.gallerySrc && !entry.theme,'Unavailable artwork cannot provide a gallery image or palette.');
      continue;
    }
    for(const field of ['seed','background','foreground','link']) assert.match(entry.theme?.[field] || '',/^#[a-f0-9]{6}$/i);
    assert.ok(contrast(entry.theme.background,entry.theme.foreground)>=4.5,'Readable text on artwork');
    assert.ok(contrast(entry.theme.background,entry.theme.link)>=4.5,'Readable links on artwork');
    for(const src of [entry.src,entry.small,entry.gallerySrc,entry.gallerySmall].filter(Boolean)) themes.set(src,entry.theme);
  }
  return themes;
}
async function samplePoster(stage,themes,width) {
  await stage.scrollIntoViewIfNeeded();
  await stage.locator('img').evaluate(img=>img.decode());
  const sample=await stage.evaluate(async el=>{
    const image=el.querySelector('img'),panel=el.getBoundingClientRect(),box=image.getBoundingClientRect();
    // srcset density correction rounds naturalWidth and naturalHeight to whole CSS pixels.
    const bitmap=await createImageBitmap(image);
    const ratio=bitmap.height/bitmap.width;
    bitmap.close();
    const radius=parseFloat(getComputedStyle(el).borderTopLeftRadius);
    const points=[[radius+2,8],[panel.width-radius-2,8]];
    const scale=Math.min(box.width/image.naturalWidth,box.height/image.naturalHeight);
    if(box.width-image.naturalWidth*scale>16) for(const y of [.15,.5,.85]) for(const x of [3,box.width-4]) points.push([box.x-panel.x+x,box.y-panel.y+box.height*y]);
    if(box.height-image.naturalHeight*scale>16) for(const x of [.15,.5,.85]) for(const y of [3,box.height-4]) points.push([box.x-panel.x+box.width*x,box.y-panel.y+y]);
    return {
      src:'assets/'+new URL(image.currentSrc).pathname.split('/assets/').at(-1),
      fill:getComputedStyle(el).getPropertyValue('--art-bg').trim(),points,
      fit:getComputedStyle(image).objectFit, width:box.width, height:box.height,
      cardWidth:panel.width, bottomGap:panel.bottom-box.bottom,
      expectedHeight:el.matches('.poster-hero') && ratio<1 ? panel.width*ratio : Math.min(panel.width*ratio,innerWidth*.6,650)
    };
  });
  assert.equal(sample.fit,'contain');
  assert.ok(Math.abs(sample.width-sample.cardWidth)<=1,'Artwork spans the card width.');
  assert.ok(Math.abs(sample.height-sample.expectedHeight)<=1,'Only landscape hero artwork can exceed the height limit.');
  assert.ok(Math.abs(sample.bottomGap)<=1,'The card ends at the artwork.');
  const expected=themes.get(sample.src)?.background;
  assert.equal(sample.fill.toLowerCase(),expected?.toLowerCase(),'Image and palette must belong to the same asset: '+sample.src);
  const image=PNG.sync.read(await stage.screenshot({animations:'disabled',style:'.global {visibility:hidden}'}));
  for(const [a,b] of sample.points){
    const x=Math.floor(a),y=Math.floor(b);
    if(x<0 || x>=image.width || y<0 || y>=image.height) continue;
    const i=4*(y*image.width+x);
    assert.deepEqual([...image.data.slice(i,i+3)],rgb(expected),'Fill differs at '+x+','+y+' in '+width+'px view');
  }
}
module.exports=async function verifyArtworkFill(browser,base) {
  const maps=await Promise.all(['games','events'].map(async name=>JSON.parse(await fs.readFile(path.join(__dirname,'../public/assets',name+'.json'),'utf8'))));
  const live=validateManifests(maps);
  // Published HTML can legitimately contain no eligible image. Every exposed image is still checked.
  const published=await browser.newPage({javaScriptEnabled:false,reducedMotion:'reduce',deviceScaleFactor:1,viewport:{width:1920,height:1440}});
  try {
    await published.goto(base);
    for (const h of await published.locator('main > .hero:has(.hero-img)').all()) await samplePoster(h,live,1920);
  } finally {await published.close();}
  // Keep a positive pixel regression at both screen sizes regardless of this hour's upstream data.
  const page=await browser.newPage({reducedMotion:'reduce',deviceScaleFactor:1});
  try {
    const fixture=await installHomeFixture(page);
    const themes=validateManifests([fixture.maps,fixture.editorial]);
    await page.goto(base);await page.locator('.hero[data-event-id="'+fixture.a.eventId+'"]').waitFor();
    for(const viewport of [{width:1920,height:1440},{width:1291,height:858},{width:390,height:844}]){
      await page.setViewportSize(viewport);
      for(const card of await page.locator('main > .hero, #highlights .highlight-card:has(img)').all()) await samplePoster(card,themes,viewport.width);
    }
    for(const panel of await page.locator('#games .gallery-item:not([data-gallery-clone]):has(.gallery-img)').all()){
      const src=await panel.locator('.gallery-img').getAttribute('data-art-key');
      assert.equal(await panel.getAttribute('data-art-theme'),themes.get(src)?.background);
    }
    await page.setViewportSize({width:1920,height:1440});
    await page.route('**/assets/test-preferred.webp',route=>route.abort());
    await page.route('**/assets/test-narrow.webp',route=>route.fulfill({contentType:'image/webp',path:path.join(__dirname,'fixtures/editorial-portrait.webp')}));
    await page.reload();
    const primary=page.locator('main > .hero').first();
    await primary.locator('.hero-img[data-art-key="'+fixture.address('narrow')+'"]').waitFor();
    await samplePoster(primary,themes,1920);
  } finally {await page.close();}
};
