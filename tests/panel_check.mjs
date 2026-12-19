// The panel in a real Chromium against a running Design Lab server. Used by tests/test_panel.py; prints one JSON line.
// Usage: node tests/panel_check.mjs <server origin>
import { createRequire } from 'node:module';

const origin = process.argv[2];
const playwright = createRequire(import.meta.url)('playwright');
const out = {};
const browser = await playwright.chromium.launch();
try {
  // 1. a computer: Alt-click a part, pick a named move, write words with markup, send
  const page = await browser.newPage({ viewport: { width: 1200, height: 800 } });
  await page.goto(origin + '/?lab=1');
  await page.waitForSelector('.lab-root .lab-panel');
  await page.click('header h1', { modifiers: ['Alt'] });
  await page.waitForSelector('.lab-dialog textarea');
  out.selectorShown = await page.textContent('.lab-dialog code');
  await page.click('.lab-chipbtn:has-text("bolder")');
  await page.fill('.lab-dialog textarea', 'Make it <img src=x onerror="window.__pwned=1"> louder');
  await page.click('.lab-dialog .lab-go');
  await page.waitForFunction(() => /^Sent\./.test(document.querySelector('.lab-status').textContent), null, { timeout: 60000 });
  out.sentMessage = await page.textContent('.lab-status');
  // 2. the status list shows the words as text, never as markup
  await page.click('.lab-rowbtn:has-text("My notes and their status")');
  await page.waitForSelector('.lab-sheet .lab-itemtext');
  out.statusText = await page.textContent('.lab-sheet .lab-itemtext');
  out.statusChip = await page.textContent('.lab-sheet .lab-stchip');
  out.imagesInSheet = await page.locator('.lab-sheet img').count();
  out.pwned = await page.evaluate(() => window.__pwned === 1);
  await page.click('.lab-sheethead .lab-btn:has-text("Close")');
  // 3. steer the whole page with a drawn mark
  await page.click('.lab-rowbtn:has-text("Steer the whole page")');
  await page.fill('.lab-dialog textarea', 'calmer overall');
  await page.click('.lab-dialog .lab-toolbtn');
  await page.mouse.move(300, 300); await page.mouse.down(); await page.mouse.move(400, 350, { steps: 8 }); await page.mouse.up();
  await page.click('.lab-drawbar .lab-go');
  await page.click('.lab-dialog .lab-go');
  await page.waitForFunction(() => /^Sent\./.test(document.querySelector('.lab-status').textContent) && !document.querySelector('.lab-dialog'), null, { timeout: 60000 });
  out.steerMessage = await page.textContent('.lab-status');
  await page.close();

  // 4. a phone: press and hold (the panel opens the box after 650 ms)
  const phone = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
  const p2 = await phone.newPage();
  await p2.goto(origin + '/?lab=1');
  await p2.waitForSelector('.lab-root .lab-fab');
  const box = await p2.locator('.card h2').first().boundingBox();
  const cdp = await phone.newCDPSession(p2);
  const pt = { x: Math.round(box.x + 10), y: Math.round(box.y + 5) };
  await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [pt] });
  await p2.waitForTimeout(1000);
  out.dialogAfterHold = await p2.locator('.lab-dialog').count();
  await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
  out.phoneSelector = out.dialogAfterHold ? await p2.textContent('.lab-dialog code') : null;
  await phone.close();

  // 5. another website open in the same browser cannot get the secret or file a note
  const evil = await browser.newPage();
  await evil.route('http://evil.test/**', (r) => r.fulfill({ status: 200, contentType: 'text/html', body: '<h1>another site</h1>' }));
  await evil.goto('http://evil.test/');
  out.crossSite = await evil.evaluate(async (o) => {
    const res = {};
    try { const r = await fetch(o + '/design-lab/session', { headers: { 'X-Design-Lab': '1' } }); res.session = 'read ' + r.status + ' ' + (await r.text()); }
    catch (e) { res.session = 'blocked'; }
    try { const r = await fetch(o + '/design-lab/session', { mode: 'no-cors' }); res.sessionNoCors = r.type; }
    catch (e) { res.sessionNoCors = 'blocked'; }
    try {
      const r = await fetch(o + '/design-lab/note', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Design-Lab': '1', 'X-Design-Lab-Token': 'guess' }, body: '{}' });
      res.note = 'read ' + r.status;
    } catch (e) { res.note = 'blocked'; }
    try { await fetch(o + '/design-lab/note', { method: 'POST', mode: 'no-cors', headers: { 'Content-Type': 'text/plain' }, body: '{"v":1}' }); res.noteNoCors = 'sent'; }
    catch (e) { res.noteNoCors = 'blocked'; }
    return res;
  }, origin);
  await evil.close();
} catch (e) {
  out.error = String(e && e.message || e).split('\n')[0];
} finally {
  await browser.close();
}
console.log(JSON.stringify(out));
