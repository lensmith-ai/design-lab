// One picture of the part of a page a note points at. Usage: node server/shoot.mjs '<job json>'
// job: {origin, siteRoot, pagePath, selector, viewport:{w,h,dpr}, theme, out, rect?, marks?, scrollY?, sandbox, themeSetByPage?}
// The design_lab_server.py process builds the job; nothing in it is taken from a browser request except the checked fields.
//
// What this script loads (local mode rule 6):
//  - The page is shown at `origin` (the Design Lab server's own address) and every file is read from `siteRoot` on disk.
//  - Every request to any other address is aborted. Nothing goes over the network: other host names do not resolve, and the
//    browser's proxy is a closed port, so a request that slipped past the route would fail too.
//  - Only files are answered (status 200 or 404), so there is no redirect to follow anywhere.
//  - The job is checked before Playwright is loaded and before a browser starts.
//  - The page's own scripts run in this browser. Chromium's sandbox is on unless the job says sandbox: false (the server's
//    --picture-without-browser-sandbox, for pages you trust on a machine where the sandbox cannot start; see the README).
// selector null = a whole-page steer: one viewport picture at scrollY. marks = drawn strokes ([[[x,y],...],...], document
// pixels), painted over the page in the same place before the picture.
// A hidden part (in a tab panel that is not showing, or a closed <details>) is shown the way a person would: click the tab that
// controls the panel (outermost first) or open the disclosure. If it stays hidden for 5 s, the answer is a viewport picture with
// the pressed spot (job.rect, viewport pixels, measured at job.scrollY) outlined, and the detail "fallback: element hidden (reason)".
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { resolveFile, typeOf } from './files.mjs';

function done(ok, detail) { console.log(JSON.stringify({ ok, detail })); process.exit(ok ? 0 : 1); }
let job;
try { job = JSON.parse(process.argv[2]); } catch { done(false, 'job is not JSON'); }
if (!job || typeof job !== 'object') done(false, 'job is not an object');
const { origin, siteRoot, pagePath, selector, viewport, theme, out, marks, scrollY, rect, sandbox, themeSetByPage } = job;

// ---- the job is checked before anything else
if (typeof origin !== 'string' || !/^http:\/\/127\.0\.0\.1:\d{1,5}$/.test(origin) || !(+origin.split(':')[2] >= 1 && +origin.split(':')[2] <= 65535)) done(false, 'origin refused');
if (sandbox !== true && sandbox !== false) done(false, 'sandbox must be true or false');
if (typeof siteRoot !== 'string' || !path.isAbsolute(siteRoot)) done(false, 'siteRoot must be absolute');
if (typeof out !== 'string' || !path.isAbsolute(out) || !out.endsWith('.png')) done(false, 'out must be an absolute .png path');
if (typeof pagePath !== 'string' || !/^\/[A-Za-z0-9._~\/%+()@,!'&=:;$*-]{0,300}$/.test(pagePath)) done(false, 'page path refused');
const pageFile = resolveFile(siteRoot, pagePath);
if (!pageFile || !/\.html?$/i.test(pageFile)) done(false, 'the page is not an HTML file in the site folder');
if (selector !== null && selector !== undefined && (typeof selector !== 'string' || selector.includes('>>') || selector.length > 300)) done(false, 'selector refused');
const STEER = selector === null || selector === undefined;
if (marks !== undefined && marks !== null && (!Array.isArray(marks) || marks.length > 10 || marks.some((m) => !Array.isArray(m) || m.length < 2 || m.length > 120 || m.some((p) => !Array.isArray(p) || p.length !== 2 || !p.every((c) => Number.isInteger(c) && c >= 0 && c <= 20000))))) done(false, 'marks refused');
if (scrollY !== undefined && scrollY !== null && !(Number.isInteger(scrollY) && scrollY >= 0 && scrollY <= 100000)) done(false, 'scrollY refused');
if (!['dark', 'light'].includes(theme)) done(false, 'theme refused');
if (themeSetByPage !== undefined && themeSetByPage !== null && typeof themeSetByPage !== 'boolean') done(false, 'themeSetByPage refused');
if (!viewport || !Number.isInteger(viewport.w) || !Number.isInteger(viewport.h) || viewport.w < 200 || viewport.w > 2000 || viewport.h < 120 || viewport.h > 3000
    || !(typeof viewport.dpr === 'number' && viewport.dpr >= 0.25 && viewport.dpr <= 3)) done(false, 'viewport refused');
if (fs.existsSync(out)) done(false, 'out already exists');

// ---- Playwright is optional: without it the note is kept and has no picture
let playwright;
try { playwright = createRequire(import.meta.url)('playwright'); } catch { done(false, 'Playwright is not installed (run npm install in the repository folder), so there is no picture'); }

const REVEAL_MS = 5000;            // total budget for showing a hidden part
const SHOT_MS = 8000;              // one screenshot call

/** In the page: why is el not visible (null when it is)? Names the first ancestor that hides it. */
function whyHidden(el) {
  const name = (n) => n.tagName.toLowerCase() + (n.id ? '#' + n.id : '') + (n.classList.length ? '.' + n.classList[0] : '');
  const visible = el.checkVisibility ? el.checkVisibility({ checkVisibilityCSS: true }) : el.getClientRects().length > 0;
  if (visible && el.getBoundingClientRect().width + el.getBoundingClientRect().height > 0) return null;
  for (let n = el; n && n.nodeType === 1; n = n.parentElement) {
    const cs = getComputedStyle(n);
    if (cs.display === 'none') return 'display none on ' + name(n);
    if (n.hasAttribute('hidden')) return 'hidden attribute on ' + name(n);
    if (n.tagName === 'DETAILS' && !n.open) return 'closed details ' + name(n);
    if (cs.contentVisibility === 'hidden') return 'content-visibility hidden on ' + name(n);
    if (n === el && cs.visibility !== 'visible') return 'visibility ' + cs.visibility + ' on ' + name(n);
  }
  return 'zero size ' + name(el);
}

/** In the page: the next thing a person would click to show el, outermost first (a tab, a disclosure button or a summary). */
function nextControl([el, tried]) {
  const pick = (o) => { tried.add(o.el); return o; };
  const chain = [];
  for (let n = el; n && n.nodeType === 1; n = n.parentElement) chain.unshift(n);
  const shows = (n) => (n.checkVisibility ? n.checkVisibility({ checkVisibilityCSS: true }) : n.getClientRects().length > 0);
  for (const n of chain) {
    if (n.tagName === 'DETAILS' && !n.open) {
      const inSummary = el.closest('summary') && el.closest('summary').parentElement === n;
      if (!inSummary) { const s = n.querySelector(':scope > summary'); if (s && !tried.has(s)) return pick({ el: s, label: 'summary of ' + (n.id || 'details') }); }
    }
    if (!n.id || shows(n)) continue;
    const ctl = document.querySelector('[role="tab"][aria-controls="' + CSS.escape(n.id) + '"]')
      || document.querySelector('[aria-expanded="false"][aria-controls="' + CSS.escape(n.id) + '"]')
      || (n.getAttribute('aria-labelledby') ? document.getElementById(n.getAttribute('aria-labelledby').split(/\s+/)[0]) : null);
    if (ctl && !tried.has(ctl)) return pick({ el: ctl, label: (ctl.getAttribute('role') || 'control') + '#' + (ctl.id || '?') + ' for ' + n.id });
  }
  return null;
}

/** Show the part like a person would: click controls outermost first. -> {visible, steps, reason}. Never longer than REVEAL_MS. */
async function reveal(page, handle) {
  const steps = [];
  const deadline = Date.now() + REVEAL_MS;
  const tried = await page.evaluateHandle(() => new Set());
  for (let i = 0; i < 8 && Date.now() < deadline; i++) {
    const reason = await handle.evaluate(whyHidden);
    if (!reason) return { visible: true, steps, reason: null };
    const next = await page.evaluateHandle(nextControl, [handle, tried]);
    if (await next.evaluate((r) => r === null)) return { visible: false, steps, reason: reason + '; no tab or disclosure shows it' };
    const target = (await next.getProperty('el')).asElement();
    const label = await (await next.getProperty('label')).jsonValue();
    try { await target.click({ timeout: Math.max(300, Math.min(1500, deadline - Date.now())) }); }
    catch { await target.evaluate((e) => e.click()).catch(() => {}); }
    steps.push(label);
    await page.waitForTimeout(150);
  }
  return { visible: !(await handle.evaluate(whyHidden)), steps, reason: (await handle.evaluate(whyHidden)) || 'budget used' };
}

/** Viewport picture with the last pressed spot outlined (when the job carries one). */
async function fallbackShot(page, r, file) {
  if (r && ['x', 'y', 'w', 'h'].every((k) => Number.isFinite(r[k]))) {
    await page.evaluate((q) => {
      const d = document.createElement('div');
      d.setAttribute('data-lab', 'fallback-outline');
      d.style.cssText = 'position:fixed;pointer-events:none;z-index:2147483647;box-sizing:border-box;border:3px solid #ff2d95;'
        + 'box-shadow:0 0 0 2px #fff;left:' + q.x + 'px;top:' + q.y + 'px;width:' + q.w + 'px;height:' + q.h + 'px';
      document.body.appendChild(d);
    }, r);
  }
  // the pressed spot was measured at the scroll position the person had: show the page there, not at the top
  await page.evaluate((y) => window.scrollTo(0, y || 0), scrollY || 0);
  await page.screenshot({ path: file, timeout: SHOT_MS, animations: 'disabled' });
}

let browser;
try {
  browser = await playwright.chromium.launch({ chromiumSandbox: sandbox,
  args: ['--host-resolver-rules=MAP * ~NOTFOUND', '--proxy-server=http://127.0.0.1:9', '--proxy-bypass-list=<-loopback>',
    '--webrtc-ip-handling-policy=disable_non_proxied_udp', '--force-webrtc-ip-handling-policy'],
  });
} catch (e) {
  const m = String(e && e.message || e).split('\n')[0].slice(0, 120);
  done(false, (sandbox && /sandbox/i.test(String(e && e.message || e)) ? 'the browser sandbox could not start, see README "If the browser sandbox cannot start": ' : 'the browser did not start: ') + m);
}
class Fail extends Error {}
const fail = (m) => { throw new Fail(m); };
let result = [false, 'unknown'];
let blocked = 0;
try {
  const ctx = await browser.newContext({ viewport: { width: viewport.w, height: viewport.h }, deviceScaleFactor: viewport.dpr || 1,
    colorScheme: theme, reducedMotion: 'reduce', isMobile: viewport.w < 600, hasTouch: viewport.w < 600, serviceWorkers: 'block',
    acceptDownloads: false });
  await ctx.route('**/*', (route) => {
    const req = route.request();
    let u;
    try { u = new URL(req.url()); } catch { blocked++; return route.abort(); }
    if (u.origin !== origin || !['GET', 'HEAD'].includes(req.method())) { blocked++; return route.abort(); }
    if (u.pathname.startsWith('/design-lab/')) return route.fulfill({ status: 404, body: 'not part of the picture' });
    const f = resolveFile(siteRoot, u.pathname);
    if (!f) return route.fulfill({ status: 404, body: 'not found' });
    return route.fulfill({ status: 200, contentType: typeOf(f), body: fs.readFileSync(f) });
  });
  const page = await ctx.newPage();
  let target = pagePath;
  if (!pagePath.endsWith('/') && path.basename(pageFile) === 'index.html' && !/\.html?$/i.test(pagePath)) target = pagePath + '/';
  const resp = await page.goto(origin + target, { waitUntil: 'load', timeout: 30000 });
  if (!resp || resp.status() !== 200) fail('page answered ' + (resp ? resp.status() : 'nothing'));
  if (new URL(page.url()).origin !== origin) fail('the page left its own address');
  await page.evaluate(() => (document.fonts && document.fonts.ready) || null);
  // a page with its own theme switch (data-theme on <html>) shows what that says, not the browser's colour preference: say the same theme
  if (themeSetByPage) await page.evaluate((t) => document.documentElement.setAttribute('data-theme', t), theme);
  await page.waitForTimeout(300);
  const paintMarks = () => page.evaluate((strokes) => {
    const NS = 'http://www.w3.org/2000/svg', d = document.documentElement;
    const svg = document.createElementNS(NS, 'svg');
    svg.setAttribute('data-lab', 'marks');
    svg.setAttribute('width', Math.max(d.scrollWidth, innerWidth)); svg.setAttribute('height', Math.max(d.scrollHeight, innerHeight));
    svg.style.cssText = 'position:absolute;left:0;top:0;pointer-events:none;z-index:2147483647;overflow:visible';
    for (const [colour, width] of [['#ffffff', 9], ['#ff2d95', 5]]) {
      for (const s of strokes) {
        const pl = document.createElementNS(NS, 'polyline');
        pl.setAttribute('points', s.map((p) => p[0] + ',' + p[1]).join(' '));
        pl.setAttribute('fill', 'none'); pl.setAttribute('stroke', colour); pl.setAttribute('stroke-width', width);
        pl.setAttribute('stroke-linecap', 'round'); pl.setAttribute('stroke-linejoin', 'round');
        svg.appendChild(pl);
      }
    }
    d.appendChild(svg);
  }, marks);
  const hasMarks = Array.isArray(marks) && marks.length > 0;
  let fell = null, shown = { visible: true, steps: [], reason: null };
  if (STEER) {
    if (hasMarks) await paintMarks();
    await page.evaluate((y) => window.scrollTo(0, y || 0), scrollY || 0);
    await page.waitForTimeout(150);
    await page.screenshot({ path: out, timeout: SHOT_MS, animations: 'disabled' });
  } else {
    const handle = (await page.evaluateHandle((sel) => { try { return document.querySelector(sel); } catch (e) { return null; } }, selector)).asElement();
    if (!handle) fail('the selector matched nothing on the page');
    try { shown = await reveal(page, handle); }
    catch (e) { shown = { visible: false, steps: [], reason: 'reveal failed: ' + String(e && e.message || e).split('\n')[0].slice(0, 80) }; }
    fell = shown.visible ? null : shown.reason;
    if (hasMarks) await paintMarks();
    if (shown.visible) {
      try {
        if (hasMarks) {
          const clip = await handle.evaluate((el, strokes) => {
            const b = el.getBoundingClientRect(), sx = scrollX, sy = scrollY, pad = 24;
            let x0 = b.left + sx, y0 = b.top + sy, x1 = b.right + sx, y1 = b.bottom + sy;
            for (const s of strokes) for (const [x, y] of s) { x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y); }
            const dw = Math.max(document.documentElement.scrollWidth, innerWidth), dh = Math.max(document.documentElement.scrollHeight, innerHeight);
            x0 = Math.max(0, x0 - pad); y0 = Math.max(0, y0 - pad); x1 = Math.min(dw, x1 + pad); y1 = Math.min(dh, y1 + pad, y0 + 3000);
            return { x: x0, y: y0, width: Math.max(1, x1 - x0), height: Math.max(1, y1 - y0) };
          }, marks);
          await page.screenshot({ path: out, timeout: SHOT_MS, animations: 'disabled', fullPage: true, clip });
        } else {
          await handle.scrollIntoViewIfNeeded({ timeout: 3000 });
          await handle.screenshot({ path: out, timeout: SHOT_MS, animations: 'disabled' });
        }
      } catch (e) { fell = String(e && e.message || e).split('\n')[0].slice(0, 70); }
    }
    if (fell) await fallbackShot(page, rect, out);
  }
  const size = fs.statSync(out).size;
  if (size > 6 * 1024 * 1024) { fs.unlinkSync(out); fail('picture over 6 MB removed'); }
  const off = blocked ? ', blocked ' + blocked + ' request(s) to other addresses' : '';
  result = fell ? [true, ('fallback: ' + (shown.visible ? 'picture did not settle' : 'element hidden') + ' (' + fell + ')' + off).slice(0, 190)]
    : [true, 'wrote ' + size + ' bytes' + (shown.steps.length ? ', shown via ' + shown.steps.join(' > ') : '') + off];
} catch (e) {
  result = [false, String(e && e.message || e).split('\n')[0].slice(0, 180)];
} finally {
  await browser.close();
}
done(result[0], result[1]);
