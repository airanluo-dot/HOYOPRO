// Run with the same local Pages server and Playwright browser used by browser.cjs.
const assert = require('node:assert/strict');

module.exports = async function verifyWorkflowStatus(browser, base) {
  const valid = 'https://github.com/site-fixture/test-project/actions/workflows/collect.yml';
  const api = 'https://api.github.com/repos/site-fixture/test-project/actions/workflows/collect.yml';
  for (const [link, code, state, expected, requests] of [
    [valid, 200, 'active', '已启用', 1],
    [valid, 200, 'disabled_inactivity', '已停用', 1],
    [valid, 200, 'deleted', '未能核实调度状态', 1],
    [valid, 403, null, '未能核实调度状态', 1],
    [valid, 429, null, '未能核实调度状态', 1],
    [valid.replace('github.com/', 'github.com.example/'), 200, 'active', '未能核实调度状态', 0]
  ]) {
    const page = await browser.newPage();
    try {
      let count = 0;
      let release;
      const gate = new Promise(done => { release = done; });
      await page.route('**/deployment.json', route => route.fulfill({ json:{workflowUrl:link} }));
      await page.route('**/data/v1/status.json', async route => {
        const actual = await (await route.fetch()).json();
        await route.fulfill({ json:{...actual, lastVerifiedAt:'2000-01-01T00:00:00Z', staleAfterHours:3} });
      });
      await page.route('https://api.github.com/**', async route => {
        assert.equal(route.request().url(), api);
        assert.equal(route.request().method(), 'GET');
        assert.equal(route.request().headers().authorization, undefined);
        count++;
        await gate;
        await route.fulfill({ status:code, json:{state} });
      });
      await page.goto(base);
      await page.locator('#hero-title').waitFor();
      assert.equal(count, 0);
      await page.locator('[data-status]').click();
      await page.locator('#panel .source-list').waitFor();
      await page.locator('#panel .facts').getByText('数据可能过期', {exact:true}).waitFor();
      release();
      await page.locator('#workflow-state').getByText(expected, {exact:true}).waitFor();
      await page.keyboard.press('Escape');
      await page.locator('[data-status]').click();
      await page.locator('#workflow-state').getByText(expected, {exact:true}).waitFor();
      assert.equal(count, requests);
    } finally {
      await page.close();
    }
  }
};
