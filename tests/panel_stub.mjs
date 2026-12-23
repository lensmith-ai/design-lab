// The panel's own scripts (panel/lab-core.js, lab-ext.js, lab.js) run in Node.js against a small stand-in for the page and the server.
// No browser is needed, so these checks also run where Chromium cannot start. Used by tests/test_panel.py; prints one JSON line.
// Usage: node tests/panel_stub.mjs <scenario>
import fs from 'node:fs';
import vm from 'node:vm';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const PANEL = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'panel');
const require = createRequire(import.meta.url);

class FakeEl {
  constructor(tag) {
    this.tagName = String(tag).toUpperCase(); this.children = []; this.style = {}; this.attrs = {}; this.listeners = {};
    this.className = ''; this._text = ''; this.value = ''; this.parentNode = null; this.nodeType = 1;
    this.classList = { add() {}, remove() {}, contains: () => false };
    this.ownerDocument = null;
  }
  get textContent() { return this._text + this.children.map((c) => c.textContent).join(''); }
  set textContent(v) { this._text = String(v); this.children = []; }
  appendChild(c) { c.parentNode = this; this.children.push(c); return c; }
  removeChild(c) { this.children = this.children.filter((x) => x !== c); c.parentNode = null; return c; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); }
  removeEventListener() {}
  focus() {}
  closest() { return null; }
  contains() { return false; }
  getBoundingClientRect() { return { left: 10, top: 20, width: 300, height: 40, right: 310, bottom: 60 }; }
  getContext() { return new Proxy({}, { get: () => () => {}, set: () => true }); }
  setPointerCapture() {}
  all() { return this.children.flatMap((c) => [c, ...c.all()]); }
  find(pred) { return this.all().find(pred); }
  byClass(cls) { return this.find((n) => n.className.split(' ').includes(cls)); }
  fire(type, ev) { for (const f of this.listeners[type] || []) f(Object.assign({ target: this, preventDefault() {}, stopPropagation() {}, pointerId: 1 }, ev || {})); }
}

export function boot({ fetchImpl, scrollY = 0, htmlTheme = null }) {
  const body = new FakeEl('body');
  const docEl = new FakeEl('html');
  if (htmlTheme) docEl.setAttribute('data-theme', htmlTheme);
  const events = {};
  const document = {
    body, documentElement: docEl, activeElement: null,
    createElement: (t) => new FakeEl(t), addEventListener() {}, removeEventListener() {},
    dispatchEvent: () => true,
  };
  const window = {
    document, innerWidth: 1200, innerHeight: 800, devicePixelRatio: 1, pageYOffset: scrollY, pageXOffset: 0,
    fetch: fetchImpl, matchMedia: () => ({ matches: false }), addEventListener() {}, removeEventListener() {},
    location: { pathname: '/index.html' }, navigator: {},
  };
  window.window = window;
  document.defaultView = window;
  const sandbox = { window, document, navigator: {}, setTimeout, clearTimeout, setInterval, clearInterval, Date, JSON, Math, Promise,
    Array, Object, String, Number, isFinite, parseInt, console, CustomEvent: class { constructor(n) { this.type = n; } }, Error };
  vm.createContext(sandbox);
  window.LabCore = require(path.join(PANEL, 'lab-core.js'));
  window.LabCore.selectorFor = () => 'main > h1';   // the real one needs a real page; it has no part in these checks
  for (const f of ['lab-ext.js', 'lab.js']) vm.runInContext(fs.readFileSync(path.join(PANEL, f), 'utf8'), sandbox, { filename: f });
  const status = body.all().find((n) => n.className === 'lab-status');
  return { window, document, body, status: () => status.textContent, ext: window.LabExt, events };
}

const json = (status, obj) => Promise.resolve({ ok: status >= 200 && status < 300, status, text: () => Promise.resolve(JSON.stringify(obj)), json: () => Promise.resolve(obj) });
const tick = (ms = 20) => new Promise((r) => setTimeout(r, ms));

/** A server stand-in: GET session gives the current secret, POST note needs that secret. `restart()` changes the secret. */
function fakeServer(reply) {
  const s = { secret: 'secret-1', sessions: 0, notes: [], bodies: [] };
  s.restart = () => { s.secret = 'secret-2'; };
  s.fetch = (url, init) => {
    if (/session$/.test(url)) { s.sessions++; return json(200, { ok: true, token: s.secret }); }
    if (/note$/.test(url)) {
      const t = init.headers['X-Design-Lab-Token'];
      s.notes.push(t);
      if (t !== s.secret) return json(403, { ok: false, error: 'missing or wrong secret' });
      s.bodies.push(JSON.parse(init.body));
      return json(200, Object.assign({ ok: true, id: '20261223T000000Z-aaaaaa', picture: 'ok' }, reply || {}));
    }
    return json(404, { ok: false });
  };
  return s;
}

function openNote(app, text) {
  app.ext.openDialog(new FakeEl("h1"), false);
  const box = app.body.all().find((n) => n.className === 'lab-dialog');
  box.find((n) => n.tagName === 'TEXTAREA').value = text;
  return box;
}
const click = (box, cls) => box.byClass(cls).fire('click');

const scenarios = {
  async session_after_restart() {
    const srv = fakeServer();
    const app = boot({ fetchImpl: srv.fetch });
    const out = {};
    let box = openNote(app, 'first');
    click(box, 'lab-go'); await tick();
    out.first = app.status();
    srv.restart();   // the server was stopped and started again: its secret is new, the open page still holds the old one
    box = openNote(app, 'second');
    click(box, 'lab-go'); await tick();
    out.second = app.status();
    out.sessions = srv.sessions; out.noteTries = srv.notes.length; out.stored = srv.bodies.length;
    return out;
  },
  async comment_body_and_message() {
    const srv = fakeServer({ picture_note: 'fallback: element hidden (display none on div#x)' });
    const app = boot({ fetchImpl: srv.fetch, scrollY: 1234.4 });
    const box = openNote(app, 'move this');
    click(box, 'lab-go'); await tick();
    return { body: srv.bodies[0], message: app.status() };
  },
  async theme_payload() {
    const out = {};
    for (const t of [null, 'dark', 'light', 'sepia']) {
      const srv = fakeServer();
      const app = boot({ fetchImpl: srv.fetch, htmlTheme: t });
      const box = openNote(app, 'x');
      click(box, 'lab-go'); await tick();
      out[String(t)] = { theme: srv.bodies[0].theme, set: srv.bodies[0].theme_set_by_page };
    }
    return out;
  },
  async mark_position() {
    const out = {};
    for (const [name, scrollY] of [['low', 24990], ['ok', 100]]) {
      const srv = fakeServer();
      const app = boot({ fetchImpl: srv.fetch, scrollY });
      app.ext.openSteer();
      const box = app.body.all().find((n) => n.className === 'lab-dialog');
      box.find((n) => n.tagName === 'TEXTAREA').value = 'calmer';
      click(box, 'lab-toolbtn');
      const canvas = app.body.all().find((n) => n.tagName === 'CANVAS');
      canvas.fire('pointerdown', { clientX: 100, clientY: 100 });   // document y = scrollY + 100
      canvas.fire('pointermove', { clientX: 200, clientY: 150, getCoalescedEvents: () => [] });
      canvas.fire('pointerup', {});
      app.body.byClass('lab-drawbar').find((n) => n.textContent === 'Done').fire('click');
      click(box, 'lab-go'); await tick();
      out[name] = { sent: srv.bodies.length, strokes: srv.bodies[0] ? srv.bodies[0].marks.strokes : null, message: app.status() };
    }
    return out;
  },
};

const name = process.argv[2];
if (!scenarios[name]) { console.log(JSON.stringify({ error: 'no scenario ' + name })); process.exit(2); }
console.log(JSON.stringify(await scenarios[name]()));
process.exit(0);
