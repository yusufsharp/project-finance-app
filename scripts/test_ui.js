// Offline UI regression test. Requires Playwright for Node and Chromium.
// CHROMIUM_PATH=/usr/bin/chromium node scripts/test_ui.js
'use strict';
const assert = require('node:assert/strict');
const path = require('node:path');
const {chromium} = require('playwright');

const admin = {id: 'a', username: 'testadmin', role: 'admin', permissions: ['read', 'write', 'delete', 'users']};
const viewer = {id: 'b', username: 'reader', role: 'viewer', permissions: ['read']};
const created = {id: 'd', created_at: '2026-12-01T10:20:00+00:00'};

async function test(browser, width) {
  const page = await browser.newPage({locale: 'ru-RU', viewport: {width, height: 820}});
  page.setDefaultTimeout(8000);
  const logs = [], errors = [];
  let rateLimit = false, expired = false;
  const operations = [];
  page.on('pageerror', err => errors.push(err));
  page.on('dialog', dialog => dialog.accept());
  await page.route('**/*', route => {
    const req = route.request();
    const url = new URL(req.url());
    if (url.origin !== 'https://local.test') return route.abort();
    const key = req.method() + ' ' + url.pathname;
    logs.push(key);
    const json = (data, status = 200, headers = {}) => route.fulfill({json: data, status, headers});
    if (expired) return json({error: 'Войдите в Копилку.'}, 401);
    if (rateLimit) return json({}, 429, {'Retry-After': '17'});
    const files = ['/', '/styles.css', '/app.js'];
    if (files.includes(url.pathname)) {
      const file = url.pathname === '/' ? 'index.html' : url.pathname.slice(1);
      return route.fulfill({path: path.resolve(__dirname, '..', 'frontend', file)});
    }
    switch (key) {
      case 'GET /auth/me': return json({error: 'Войдите в Копилку.'}, 401);
      case 'POST /auth/login': return json(req.postDataJSON().username === 'reader' ? viewer : admin);
      case 'GET /operations': return json({operations});
      case 'POST /operations': return json({...created, ...req.postDataJSON()}, 201);
      case 'PUT /operations/d': return json({...created, ...req.postDataJSON()});
      case 'DELETE /operations/d': return json({deleted: 'd'});
      case 'POST /auth/logout': return json({ok: true});
      case 'GET /users': return json({users: [admin]});
      case 'POST /users': return json(viewer, 201);
      case 'PUT /users/b': return json({...viewer, role: req.postDataJSON().role});
      case 'DELETE /users/b': return json({deleted: 'b'});
      default: errors.push(key); return json({}, 404);
    }
  });
  const click = id => page.locator('#' + id).click();
  const fill = (selector, value) => page.locator(selector).fill(value);
  async function login(username) {
    await fill('#login-form [name=username]', username);
    await fill('#login-form [name=password]', 'abcdefghijkl');
    await page.locator('#login-form button').click();
    await page.locator('#empty-state').waitFor();
  }

  await page.goto('https://local.test/');
  await login(admin.username);
  await click('add-operation');
  const input = page.locator('#amount-input');
  await fill('#category-input', 'В обед');
  for (const amount of ['0', '5.555', '1e3', '1,,25', '1000000000000']) {
    await input.fill(amount);
    await click('save-operation');
    assert.equal(await input.evaluate(el => el.checkValidity()), false);
  }
  await input.fill('');
  await input.pressSequentially('123,45');
  await click('save-operation');
  await page.locator('#operation-rows tr').waitFor();
  assert.match(await page.locator('#balance').innerText(), /123,45/);
  await page.locator('[aria-label="Редактировать: В обед"]').click();
  await input.fill('17.05');
  await page.locator('.kind-picker label').last().click();
  await click('save-operation');
  await page.locator('#operation-dialog').waitFor({state: 'hidden'});
  assert.match(await page.locator('#income').innerText(), /17,05/);
  await page.locator('[aria-label="Удалить: В обед"]').click();
  await click('confirm-delete');
  await page.locator('#empty-state').waitFor();
  assert.match(await page.locator('#balance').innerText(), /0,00/);
  await click('logout');
  await page.locator('#signin').waitFor();
  assert.ok(logs.length <= 10, JSON.stringify(logs));
  const requests = logs.length;

  logs.length = 0;
  await login(admin.username);
  await click('manage-users');
  await page.locator('#users-list .access-row').waitFor();
  await fill('#create-user [name=username]', viewer.username);
  await fill('#create-user [name=password]', 'abcdefghijkl');
  await page.locator('#create-user button').click();
  await page.locator('#users-list select').selectOption('editor');
  await page.locator('text=Роль изменена').waitFor();
  assert.equal(await page.locator('#users-list select').inputValue(), 'editor');
  await page.locator('#users-list button.remove').click();
  await page.locator('text=Пользователь удалён').waitFor();
  assert.equal(await page.locator('#users-list .access-row').count(), 1);
  assert.equal(logs.filter(x => x === 'GET /users').length, 1);
  await click('close-users');

  rateLimit = true;
  await click('refresh');
  await page.locator('#load-error').waitFor();
  assert.match(await page.locator('#load-error').innerText(), /17 с/);
  rateLimit = false;
  // The sum of 71 maximum amounts rounds up by a kopeck with binary floats.
  for (let i = 0; i < 71; i++) {
    operations.push({...created, id: String(i), amount: '999999999999.99',
      category: 'Покупка аппаратуры для работы со звуком', kind: 'expense'});
  }
  await click('retry');
  await page.locator('#load-error').waitFor({state: 'hidden'});
  const total = await page.locator('#expense').innerText();
  assert.equal(total.replace(/\s/g, ''), '70999999999999,29₽');
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width);
  assert.ok(await page.locator('.stat').evaluateAll(cards => cards.every(card => card.scrollWidth <= card.clientWidth)));

  operations.length = 0;
  await click('add-operation');
  await input.fill('500.00');
  await fill('#category-input', 'Кино');
  expired = true;
  await click('save-operation');
  await page.locator('#signin').waitFor();
  assert.match(await page.locator('#login-error').innerText(), /завершён/);
  assert.equal(await page.locator('dialog[open]').count(), 0);
  expired = false;
  await login(viewer.username);
  assert.equal(await page.locator('#add-operation').isVisible(), false);
  assert.equal(await page.locator('#manage-users').isVisible(), false);
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width);
  assert.deepEqual(errors, []);
  console.log(`PASS ${width}px, login + CRUD + logout in ${requests} requests, roles, 429, 401, large amounts`);
  await page.close();
}

(async () => {
  const browser = await chromium.launch({executablePath: process.env.CHROMIUM_PATH});
  try {
    for (const width of [1440, 390, 320]) await test(browser, width);
  } finally {
    await browser.close();
  }
})().catch(err => {
  console.error(err);
  process.exitCode = 1;
});
