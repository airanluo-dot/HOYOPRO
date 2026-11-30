// Run against a real static server mounted below a repository-like prefix.
// Production routes use the delivered evidence. Visual baselines use isolated fixture responses.
const { chromium } = require('playwright');
const { PNG } = require('pngjs');
const assert = require('node:assert/strict');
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
async function visual(page, base, reference) {
  // Fixed registry, stable text, no schedule, and a fixed illustrated test asset keep new events out of comparisons.
  const sample = JSON.parse(await fs.readFile(path.join(root,'data/v1/overview.json'),'utf8'));
  for (const g of sample.games) Object.assign(g,{events:[],latestAnnouncement:null,currentVersion:null,currentVersionName:null,health:'ok',lastVerifiedAt:'2090-01-01T00:00:00Z'});
  Object.assign(sample,{featured:[],starting:[],ending:[],health:'ok',snapshotId:'visual-test',lastVerifiedAt:'2090-01-01T00:00:00Z'});
  await page.route('**/overview.json', r => r.fulfill({json:sample}));
  await page.route('**/data/v1/events.json', r => r.fulfill({json:{schemaVersion:1,snapshotId:'visual-test',events:[]}}));
  const fixture = await fs.readFile(path.join(__dirname,'visual','art.webp'));
  const theme={seed:'#6487af',background:'#bcdaff',foreground:'#14202f',link:'#294e72',dark:false};
  const fixedAssets=Object.fromEntries(sample.games.map(g=>[g.id,{src:'assets/visual.webp',small:'assets/visual.webp',theme,hasText:false}]));
  await page.route('**/assets/games.json',r=>r.fulfill({json:fixedAssets}));
  await page.route('**/assets/events.json',r=>r.fulfill({json:{}}));
  await page.route(/\/assets\/[^/?]+\.webp(?:\?v=[a-f0-9]+)?$/, r => r.fulfill({body:fixture, contentType:'image/webp'}));
  await page.goto(base); await page.locator('#hero-title').waitFor();
  for (const size of [viewport[0], viewport[2]]) {
    await page.setViewportSize(size); await page.locator('.hero-img').evaluate(el => el.decode());
    await layout(page);
    const bytes = await page.screenshot({animations:'disabled'});
    const png = PNG.sync.read(bytes);
    // Average each tile rather than comparing subpixel font rasterization across macOS and Linux.
    const cells=[];
    for (let j=0; j<24; j++) for (let i=0; i<16; i++) {
      const rgb=[0,0,0]; let n=0;
      for (let y=Math.floor(j*png.height/24);y<(j+1)*png.height/24;y+=3) for(let x=Math.floor(i*png.width/16);x<(i+1)*png.width/16;x+=3){
        const p=4*(y*png.width+x); for(let k=0;k<3;k++) rgb[k]+=png.data[p+k]; n++;
      }
      cells.push(...rgb.map(v=>Math.round(v/n)));
    }
    const file=path.join(__dirname,'visual',`home-${size.width}.json`);
    if(reference) await fs.writeFile(file,JSON.stringify(cells)+'\n');
    else {
      const expected=JSON.parse(await fs.readFile(file,'utf8'));
      const diffs=cells.map((v,i)=>Math.abs(v-expected[i]));
      assert.ok(diffs.reduce((a,b)=>a+b,0)/diffs.length<9 && diffs.filter(d=>d>45).length/diffs.length<0.055, `Visual baseline changed at ${size.width}px. Inspect rendered page before accepting.`);
    }
  }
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
    assert.equal(links.length,10);
    assert.equal(await page.locator('#games .game-tile').count(),10);
    assert.equal(await page.getByText('管理常驻游戏').count(),0);
    for (const size of viewport) {
      await page.setViewportSize(size); await layout(page);
      await page.locator('.hero-img').first().evaluate(img=>img.decode()).catch(()=>{});
      await page.screenshot({path:path.join(resultDir,`home-${size.width}.png`),animations:'disabled'});
    }
    await page.locator('#menu').click(); await page.locator('#global-nav a').last().click();
    await page.waitForFunction(()=>document.querySelector('#hero-title')?.textContent==='Varsapura');
    for(const [name,url] of links) {
      await page.goto(url,{waitUntil:'domcontentloaded'}); await page.locator('#hero-title').waitFor();
      assert.equal(await page.locator('#hero-title').textContent(),name); await layout(page);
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
    const before = await page.locator('#games .game-tile h3').allTextContents();
    await page.evaluate(()=>localStorage.setItem('hoyo-progress:pins:v1','["zzz"]'));
    await page.reload({waitUntil:'domcontentloaded'}); await page.locator('#hero-title').waitFor();
    assert.deepEqual(await page.locator('#games .game-tile h3').allTextContents(),before);
    assert.equal(before.length,10);
    // A failed refresh preserves the already displayed release and reports the failure.
    const hero = await page.locator('#hero-title').textContent();
    await page.route('**/overview.json', r=>r.abort('internetdisconnected'));
    await page.locator('[data-refresh]').click(); await page.locator('#notice').filter({hasText:'获取失败'}).waitFor();
    assert.equal(await page.locator('#hero-title').textContent(),hero);
    await page.unroute('**/overview.json');
    assert.deepEqual(errors,[]);
    await require('./workflow-status.cjs')(browser,base);
    await require('./motion.cjs')(browser,base);
    await require('./art-fill.cjs')(browser,base);
    const sourceDetail=JSON.parse(await fs.readFile(path.join(root,'data/v1/games/genshin/index.json'),'utf8'));
    await page.route('**/data/v1/games/genshin/index.json',r=>r.fulfill({json:{...sourceDetail,snapshotId:'old-release'}}));
    await page.route('**/data/releases/*/games/genshin/index.json',r=>r.fulfill({json:sourceDetail}));
    await page.goto(base+'?game=genshin'); await page.locator('#hero-title').waitFor();
    assert.equal(await page.locator('#hero-title').textContent(),links[0][0]);
    await visual(page,base,process.argv.includes('--update-visual'));
    console.log('Passed 10 direct game routes, 4 screen sizes, reload, common editorial homepage, navigation, calendar, source dialog, refresh, and desktop/mobile visual baselines.');
  } finally { await browser.close(); }
}
main().catch(e=>{console.error(e);process.exitCode=1;}).finally(()=>server.close());
