// Run with Playwright and Chromium. The default opens the standalone HTML offline.
// Use --https to check the served copy and its real CSP on the kind gateway.
'use strict';
const assert = require('node:assert/strict');
const {createHash, X509Certificate} = require('node:crypto');
const {readFileSync, existsSync} = require('node:fs');
const {resolve} = require('node:path');
const {pathToFileURL} = require('node:url');
const {chromium} = require('playwright');

const root = resolve(__dirname, '..');
const online = process.argv.includes('--https');
const url = online ? 'https://127.0.0.1:8086/architecture.html' :
  pathToFileURL(resolve(root, 'frontend/architecture.html')).href;
const args = [];
if (online) {
  const cert = new X509Certificate(readFileSync(resolve(root, 'output/hw7/tls/tls.crt')));
  const spki = cert.publicKey.export({format: 'der', type: 'spki'});
  args.push('--ignore-certificate-errors-spki-list=' + createHash('sha256').update(spki).digest('base64'));
}

(async () => {
  const browser = await chromium.launch({executablePath: process.env.CHROMIUM_PATH, args});
  try {
    const page = await browser.newPage({viewport: {width: 1440, height: 850}, locale: 'ru', hasTouch:true});
    page.setDefaultTimeout(5000);
    const errors = [], requests = [];
    page.on('pageerror', e => errors.push(e.message));
    page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
    page.on('request', r => requests.push(r.url()));
    const response = await page.goto(url);
    if (online) {
      assert.equal(response.status(), 200);
      assert.match(response.headers()['content-security-policy'], /sha256-/);
    }
    const stats = await page.evaluate(() => {
      const covered = new Set(), problems = [];
      for (const [layer, spec] of Object.entries(views)) {
        openLayer(layer);
        const boxes = Object.entries(cards);
        for (const [id, el] of boxes) {
          const [x,y] = spec.at[id];
          const zones = spec.zones.filter(({rect:[a,b,c,d]}) => x>=a && x<=c && y>=b && y<=d);
          if (zones.length !== 1 || !near(spec.links,id).length || el.scrollWidth > el.clientWidth + 1)
            problems.push(layer + '/' + id);
          covered.add(id);
        }
        if (document.querySelectorAll('.cable path').length !== spec.links.length) problems.push(layer);
      }
      for (const id of covered) {
        neighborhood(id);
        inspect(id);
        const peers = new Set(near(allLinks, id).map(l => other(l,id)));
        const slots = new Set(Object.values(graph.at).map(pos => pos.join(',')));
        if (slots.size !== peers.size + 1 || [...peers].some(key => !cards[key]) ||
            panel.querySelectorAll('[data-peer]').length !== near(allLinks,id).length ||
            panel.querySelector('p').textContent !== nodes[id].info || !nodes[id].info)
          problems.push('neighbors/' + id);
      }
      for (const [key, s] of Object.entries(stories)) {
        startStory(key);
        if (Object.keys(cards).length !== s.steps.length) problems.push(key);
        step = s.steps.length-1;
        renderStep();
        if (playing || document.querySelector('#progress').style.width !== '100%') problems.push(key);
      }
      openLayer('system');
      return {problems, files: [...new Set(Object.values(nodes).map(n=>n.file))], covered: covered.size,
        total: Object.keys(nodes).length, links: allLinks.length, layers: allViews.length,
        stories: Object.keys(stories).length};
    });
    assert.deepEqual(stats.problems, []);
    assert.equal(stats.covered, stats.total);
    for (const file of stats.files) assert.ok(existsSync(resolve(root,file)), file);
    const node = id => page.locator('[data-node="' + id + '"]');
    await node('api').hover();
    assert.ok(await page.locator('#inspector').isVisible());
    assert.ok(await page.locator('.cable.hot').count() >= 3);
    await node('api').click();
    await node('rbac').hover();
    assert.equal(await page.locator('#inspector h2').textContent(), 'Логика API');
    await page.click('#focus');
    assert.ok(await page.locator('#scene').isVisible());
    await page.click('#back');
    await page.keyboard.press('/');
    await page.fill('#search', 'pending_cache_deletes');
    await page.keyboard.press('Enter');
    assert.equal(await page.locator('#inspector h2').textContent(), 'Маркер DEL');
    await page.keyboard.press('Escape');
    await page.click('#theme');
    await page.click('#more');
    await page.click('#fit');
    await page.click('#routes');
    await page.click('[data-story="rate"]');
    await page.click('#next');
    assert.match(await page.locator('#stepCount').textContent(), /^2 /);
    await page.click('#end');
    await page.click('#home');
    await page.click('#motion');
    const startZoom = await page.locator('#zoom').innerText();
    await page.mouse.move(600, 400);
    await page.mouse.wheel(0, -120);
    await page.waitForFunction(value => document.querySelector('#zoom').textContent !== value, startZoom);
    const beforeDrag = await node('api').boundingBox();
    await page.mouse.down();
    await page.mouse.move(550, 390, {steps: 5});
    await page.mouse.up();
    const afterDrag = await node('api').boundingBox();
    assert.ok(Math.abs(beforeDrag.x - afterDrag.x - 50) < 1);
    await page.click('#fit');
    for (const width of [1280, 768, 390, 320]) {
      await page.setViewportSize({width,height:800});
      await page.waitForTimeout(100);
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width);
      if (width <= 390) await node('browser').tap();
      else await node('browser').click();
      assert.equal(await page.locator('#inspector h2').textContent(), 'Браузер');
      await page.keyboard.press('Escape');
    }
    assert.deepEqual(requests, [url]);
    assert.deepEqual(errors, []);
    console.log('PASS', {nodes:stats.covered, links:stats.links, layers:stats.layers, scenarios:stats.stories,
      source:online?'HTTPS':'file', widths:[1440,1280,768,390,320]});
  } finally { await browser.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });
