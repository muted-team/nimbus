// Exercise the built logs page. CDP observes the real EventSource; nothing intercepts HTTP.
import assert from 'node:assert/strict';
import { on } from 'node:events';
import { createRequire } from 'node:module';

const { chromium } = createRequire(import.meta.url)('/deps/playwright-core');
const [, , origin, event, detail] = process.argv;
assert.match(origin, /^http:\/\/127\.0\.0\.1:\d+$/);
const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_BIN });
try {
  const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
  page.setDefaultTimeout(8000);
  const issues = [], bundles = new Set();
  page.on('pageerror', error => issues.push(error.message));
  page.on('request', request => {
    if (new URL(request.url()).origin !== origin || request.method() !== 'GET') {
      issues.push(`Unexpected ${request.method()} ${request.url()}`);
    }
  });
  page.on('response', response => {
    const path = new URL(response.url()).pathname;
    if (!response.ok() && response.status() !== 304) issues.push(`${response.status()} ${path}`);
    if (response.ok() && path.startsWith('/assets/') && response.request().resourceType() === 'script') bundles.add(path);
  });

  const cdp = await page.context().newCDPSession(page);
  const streams = new Map();
  cdp.on('Network.responseReceived', ({ requestId, response }) => {
    const url = new URL(response.url);
    if (url.origin === origin && url.pathname === '/api/stream') {
      streams.set(requestId, { debug: url.searchParams.get('debug'), status: response.status, mime: response.mimeType });
    }
  });
  await cdp.send('Network.enable');
  // Base UI assigns the visible switch a generated id; the logs page has exactly one.
  const toggle = page.locator('main').getByRole('switch');
  async function check(label, verbose, act) {
    const previous = new Set(streams.keys());
    const frames = on(cdp, 'Network.eventSourceMessageReceived', { signal: AbortSignal.timeout(8000) });
    try {
      await act();
      // Register before the action; match this new connection, never a late frame from the old one.
      for await (const [{ requestId, eventName, data }] of frames) {
        if (previous.has(requestId) || !streams.has(requestId) || eventName !== 'message') continue;
        assert.deepEqual(streams.get(requestId), {
          debug: verbose ? '1' : '0', status: 200, mime: 'text/event-stream',
        }, `${label}: unexpected stream response`);
        const records = JSON.parse(data).filter(row => row.source === 'fixture');
        assert.deepEqual(records.map(row => [row.text, row.debug]),
          verbose ? [[event, false], [detail, true]] : [[event, false]], `${label}: wrong records on the wire`);
        break;
      }
    } finally {
      await frames.return();
    }
    await page.waitForFunction(({ event, detail, verbose }) => {
      const lines = document.querySelector('main')?.innerText.split('\n') ?? [];
      const occurrences = text => lines.filter(line => line === text).length;
      return occurrences(event) === 1 && occurrences(detail) === (verbose ? 1 : 0);
    }, { event, detail, verbose });
    assert.equal(await toggle.count(), 1);
    assert.ok(await toggle.isVisible() && await toggle.isEnabled());
    assert.equal(await toggle.getAttribute('aria-checked'), String(verbose), label);
    console.log(`PASS ${label}: debug=${Number(verbose)}; SSE and rendered fixture rows match.`);
  }

  const reload = () => page.reload({ waitUntil: 'domcontentloaded' });
  console.log(`Headless Chromium ${browser.version()}; ${origin}/#/logs`);
  await check('default off', false, () => page.goto(`${origin}/#/logs`, { waitUntil: 'domcontentloaded' }));
  await check('click on', true, () => toggle.click());
  await check('on survives reload', true, reload);
  await check('Space turns off', false, () => toggle.press('Space'));
  await check('off survives reload', false, reload);
  assert.deepEqual(issues, [], 'Page errors, unsuccessful responses or non-local/non-GET requests');
  assert.ok(bundles.size > 0, 'No production JavaScript bundle was loaded');
} finally {
  await browser.close();
}
