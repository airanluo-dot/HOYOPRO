const assert = require('node:assert/strict');

module.exports = async function checkMobileNavigation(browser, base) {
  const viewport = {width:545, height:374};
  const page = await browser.newPage({viewport, isMobile:true, hasTouch:true, reducedMotion:'reduce'});
  try {
    await page.goto(base);
    const toggle = page.locator('html.nav-ready #menu');
    await toggle.waitFor();

    for (const depth of [0, 24, 480, 1440]) {
      await page.evaluate(y => window.scrollTo(0, y), depth);
      await page.waitForFunction(y => Math.abs(scrollY - y) <= 1, depth);
      const start = await page.evaluate(() => scrollY);
      // Tap at screen coordinates so Playwright cannot scroll the page before opening.
      const opener = await toggle.boundingBox();
      await page.touchscreen.tap(opener.x + opener.width / 2, opener.y + opener.height / 2);
      assert.equal(await toggle.getAttribute('aria-expanded'), 'true');
      assert.equal(await page.locator('main').evaluate(el => el.inert), true);

      const box = await toggle.boundingBox();
      assert.ok(box && box.width > 0 && box.height > 0 && box.x >= 0 && box.y >= 0 &&
        box.x + box.width <= viewport.width && box.y + box.height <= viewport.height,
        `Close button outside viewport after opening at ${start}px: ${JSON.stringify(box)}`);
      const offset = await page.locator('#global-nav').evaluate(nav => {
        nav.scrollTop = nav.scrollHeight;
        return nav.scrollTop;
      });
      assert.ok(offset > 0, 'The long game list should scroll within the open menu');
      assert.ok(Math.abs(await page.evaluate(() => scrollY) - start) <= 2,
        `Background moved while the menu was open at ${start}px`);

      // A raw tap cannot auto-scroll an offscreen close button back into view.
      await page.touchscreen.tap(box.x + box.width / 2, box.y + box.height / 2);
      assert.equal(await toggle.getAttribute('aria-expanded'), 'false');
      assert.equal(await page.locator('main').evaluate(el => el.inert), false);
      assert.ok(Math.abs(await page.evaluate(() => scrollY) - start) <= 2,
        `Page did not return to its opening position of ${start}px`);
    }
  } finally {
    await page.close();
  }
};
