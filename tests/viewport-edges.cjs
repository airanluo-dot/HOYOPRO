const assert = require('node:assert/strict');
const {PNG} = require('pngjs');
const {installHomeFixture} = require('./home-fixture.cjs');

// Playwright has no Safari toolbar. Check the page-side inputs to WebKit's
// LocalFrameView::fixedContainerEdges, including hits on a native ::backdrop.
async function checkEdges(page, state) {
  const candidates = await page.evaluate(() => {
    const w = innerWidth, h = innerHeight;
    const points = [[w/2,4],[w/2,h-4],[4,h/2],[w-4,h/2]];
    const found = [];
    const override = document.createElement('style');
    override.textContent = '*, *::before, *::after, *::backdrop {pointer-events:auto!important}';
    document.head.append(override);
    try {
      for (const [x,y] of points) {
        for (let el = document.elementFromPoint(x,y); el; el = el.parentElement) {
          const position = getComputedStyle(el).position;
          const {width,height} = el.getBoundingClientRect();
          if (el.matches('dialog:modal') || (['fixed','sticky'].includes(position) &&
              (width >= .9*(w-8) || height >= .9*(h-8)))) {
            found.push({x,y,position,element:el.id || el.className,width,height});
          }
        }
      }
    } finally { override.remove(); }
    return found;
  });
  assert.deepEqual(candidates,[],state + ' exposed an edge-sized fixed element');
}

async function checkShade(page, dark) {
  await page.waitForFunction(() => getComputedStyle(document.body,'::after').opacity === '1' &&
    document.documentElement.getAnimations().every(a => a.playState !== 'running'));
  const shade = await page.evaluate(() => {
    const root = getComputedStyle(document.documentElement);
    const layer = getComputedStyle(document.body,'::after');
    const ctx = document.createElement('canvas').getContext('2d');
    ctx.fillStyle = root.backgroundColor;
    ctx.fillRect(0,0,1,1);
    return {rgb:[...ctx.getImageData(0,0,1,1).data].slice(0,3), image:root.backgroundImage,
      position:layer.position, height:parseFloat(layer.height), doc:document.documentElement.scrollHeight};
  });
  assert.equal(shade.position,'absolute');
  assert.ok(Math.abs(shade.height-shade.doc) <= 1,'Shade covers the complete document after reflow');
  assert.match(shade.image,/linear-gradient/);
  const expected = dark ? [7,7,8] : [139,141,144];
  assert.ok(shade.rgb.every((v,i) => Math.abs(v-expected[i]) <= 1),'Root color matches the shaded paper');
  const png = PNG.sync.read(await page.screenshot());
  const offset = 4*(4*png.width+4);
  const corner = png.data.subarray(offset,offset+3);
  assert.ok(corner.every((v,i) => Math.abs(v-expected[i]) <= 4),'No unshaded border or double tint');
  await checkEdges(page,'Open dialog');
}

module.exports = async function checkViewportEdges(browser, base) {
  const phone = {width:390,height:844};
  const page = await browser.newPage({viewport:phone,isMobile:true,hasTouch:true,reducedMotion:'reduce'});
  try {
    await page.route('https://api.github.com/**',r => r.fulfill({json:{state:'active'}}));
    await page.goto(base);
    await page.locator('html.nav-ready #menu').waitFor();
    await checkEdges(page,'Sticky navigation');
    await page.locator('#menu').tap();
    await checkEdges(page,'Mobile menu');
    await page.locator('.nav-drill').first().tap();
    await checkEdges(page,'Game submenu');
    await page.keyboard.press('Escape');

    const status = page.locator('[data-status]');
    await status.scrollIntoViewIfNeeded();
    const y = await page.evaluate(() => scrollY);
    await status.click();
    await page.locator('#panel:modal .source-list').waitFor();
    await checkShade(page,false);
    // A mouse click, unlike a touch tap, won't snap to the nearby backdrop.
    await page.mouse.click(4,phone.height/2);
    await page.locator('#panel').waitFor({state:'hidden'});
    assert.ok(Math.abs(await page.evaluate(() => scrollY)-y) <= 1);

    await page.setViewportSize({width:1024,height:768});
    // WebKit can resize before the media-query listener enables desktop links.
    await page.locator('#global-nav:not([inert]) a').first().press('ArrowDown');
    await page.locator('#nav-curtain.active').waitFor();
    await checkEdges(page,'Wide navigation');
    await page.keyboard.press('Escape');
    await page.locator('#nav-curtain').waitFor({state:'hidden'});

    await page.setViewportSize(phone);
    await page.emulateMedia({colorScheme:'dark',reducedMotion:'no-preference'});
    const fixture = await installHomeFixture(page);
    await page.reload();
    await page.locator('main > .hero [data-event="'+fixture.a.eventId+'"]').first().click();
    await checkShade(page,true);
    await page.setViewportSize({width:545,height:374});
    await checkShade(page,true);
    await page.keyboard.press('Escape');
    await page.waitForFunction(() => getComputedStyle(document.body,'::after').visibility === 'hidden' &&
      document.documentElement.getAnimations().every(a => a.playState !== 'running'));
    const canvas = await page.evaluate(() => {
      const root = getComputedStyle(document.documentElement);
      return [root.backgroundColor,root.backgroundImage];
    });
    assert.deepEqual(canvas,['rgb(20, 20, 22)','none'],'Closing restores the original dark canvas');
    await checkEdges(page,'Dismissed dialog');
  } finally { await page.close(); }
};
