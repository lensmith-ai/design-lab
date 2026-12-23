/* Design Lab panel and part picker. Loaded by lab-loader.js when the page address has ?lab=1.
 * Everything the panel draws is built with createElement and textContent. Nothing from a note, a selector or the server is
 * ever written into the page as markup. */
(function () {
  'use strict';
  var Core = window.LabCore, cfg = window.DesignLabConfig || { api: '/design-lab/' };
  if (!Core || window.__designLab) return;
  var doc = document;

  function el(tag, cls, text) {
    var e = doc.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }

  var root = el('div', 'lab-root');
  root.setAttribute('data-lab-ui', '1');
  var status = el('div', 'lab-status');
  status.setAttribute('role', 'status');
  status.setAttribute('aria-live', 'polite');
  var fab = el('button', 'lab-fab', 'Lab');
  fab.type = 'button';
  fab.setAttribute('aria-expanded', 'true');
  var host = el('div');
  root.appendChild(status);
  root.appendChild(host);
  root.appendChild(fab);
  doc.body.appendChild(root);

  function say(msg) { status.textContent = msg || ''; }

  /* ---- the panel: a short list of rows, each a button. It has a Close button, Escape closes it, and the Lab button opens it again. */
  var touch = window.matchMedia && window.matchMedia('(pointer: coarse)').matches;
  function MiniPanel(title) {
    var box = el('div', 'lab-panel');
    box.setAttribute('role', 'region'); box.setAttribute('aria-label', title);
    var head = el('div', 'lab-panel-head');
    head.appendChild(el('h2', '', title));
    var close = el('button', 'lab-btn lab-x', 'Close'); close.type = 'button'; close.setAttribute('aria-label', 'Close the Design Lab panel');
    head.appendChild(close);
    var list = el('div', 'lab-panel-list');
    box.appendChild(head); box.appendChild(list);
    return {
      el: box, closeBtn: close,
      add: function (label, onClick) {
        var b = el('button', 'lab-btn lab-rowbtn', label); b.type = 'button';
        b.addEventListener('click', onClick);
        list.appendChild(b);
        return b;
      }
    };
  }
  var gui = MiniPanel('Design Lab');
  host.appendChild(gui.el);

  function payloadBase() {
    var vp = { w: window.innerWidth, h: window.innerHeight, dpr: Math.round((window.devicePixelRatio || 1) * 100) / 100 };
    var base = { v: 1, url: window.location.pathname, viewport: vp, theme: Core.effectiveTheme(doc) };
    if (Core.themeSetByPage(doc)) base.theme_set_by_page = true;   // the picture then sets data-theme too
    return base;
  }

  /* ---- talking to the server: the secret for this run comes from /design-lab/session, which answers only this server's own pages */
  var tokenP = null;
  function token() {
    if (!tokenP) {
      tokenP = window.fetch(cfg.api + 'session', { method: 'GET', credentials: 'same-origin', cache: 'no-store', headers: { 'X-Design-Lab': '1' } })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (j) {
          if (!j || typeof j.token !== 'string') throw new Error('no session');
          return j.token;
        });
      tokenP.catch(function () { tokenP = null; });   // ask again next time
    }
    return tokenP;
  }
  /* A 403 can mean the server was restarted: its secret is new and the cached one is stale. Ask again and try once more. */
  function request(method, path, body, again) {
    return requestOnce(method, path, body).then(function (res) {
      if (res.status === 403 && !again) { tokenP = null; return request(method, path, body, true); }
      return res;
    });
  }
  function requestOnce(method, path, body) {
    return token().then(function (t) {
      var h = { 'X-Design-Lab': '1', 'X-Design-Lab-Token': t };
      var init = { method: method, credentials: 'same-origin', cache: 'no-store', headers: h };
      if (body !== undefined) { h['Content-Type'] = 'application/json'; init.body = JSON.stringify(body); }
      return window.fetch(cfg.api + path, init);
    }).then(function (r) {
      return r.text().then(function (t) {
        var j = null; try { j = JSON.parse(t); } catch (e) { j = null; }
        return { ok: r.ok, status: r.status, json: j };
      });
    });
  }
  function api(path, body) { return request('POST', path, body); }
  function getJson(path) { return request('GET', path); }
  function why(r) { return r.json && typeof r.json.error === 'string' ? ' (' + r.json.error.slice(0, 80) + ')' : ''; }
  function copyText(text) {
    try { if (navigator.clipboard && navigator.clipboard.writeText) { return navigator.clipboard.writeText(text).then(function () { return true; }, function () { return false; }); } } catch (e) { /* fall through */ }
    return Promise.resolve(false);
  }

  /* The note box with named moves and marks, the steer box and the status list are in lab-ext.js. */
  var ext = window.LabExt;
  var extCtx = {
    doc: doc, el: el, say: say, api: api, getJson: getJson, why: why, copyText: copyText, gui: gui, touch: touch,
    payloadBase: payloadBase, selectorFor: Core.selectorFor,
    closeDialog: function () { closeDialog(); },
    isOpen: function (node) { return dialog === node; },
    mountDialog: function (node) { closeDialog(); dialog = node; doc.body.appendChild(node); }
  };

  var open = true;
  function setOpen(on, focusFab) {
    open = on;
    host.style.display = open ? '' : 'none';
    fab.setAttribute('aria-expanded', open ? 'true' : 'false');
    if (!open && focusFab) fab.focus();
  }
  fab.addEventListener('click', function () { setOpen(!open, false); });
  gui.closeBtn.addEventListener('click', function () { setOpen(false, true); });
  doc.addEventListener('keydown', function (e) { if (e.key === 'Escape' && open && !dialog && (gui.el.contains(doc.activeElement) || doc.activeElement === doc.body)) { setOpen(false, true); } });
  if (touch) { setOpen(false, false); }
  if (ext && ext.init) ext.init(extCtx);
  gui.add('How to leave a note', function () { say(touch ? 'Press and hold any part of the page for about two-thirds of a second to leave a note on it.' : 'Hold Alt and click any part of the page, or press "Pick a part", then click it.'); });
  /* Alt-click is taken by the window manager on some desktops (it moves the window): this row arms one plain click instead */
  var pickArmed = false;
  gui.add('Pick a part, then click it', function () { pickArmed = true; doc.documentElement.classList.add('lab-picking'); say('Click the part of the page you want to leave a note on. Escape cancels.'); });

  /* ---- press and hold (touch) or Alt-click (mouse) to leave a note on one part */
  function inLab(node) { return node && node.closest && (node.closest('[data-lab-ui]') || node.closest('.lab-dialog')); }
  var hit = null, dialog = null;
  function drawHit(target) {
    if (!hit) { hit = el('div', 'lab-hit'); hit.setAttribute('data-lab-ui', '1'); doc.body.appendChild(hit); }
    var r = target.getBoundingClientRect();
    hit.style.left = r.left + 'px'; hit.style.top = r.top + 'px'; hit.style.width = r.width + 'px'; hit.style.height = r.height + 'px';
  }
  function clearHit() { if (hit && hit.parentNode) hit.parentNode.removeChild(hit); hit = null; }
  function closeDialog() { if (dialog && dialog.__labCleanup) { try { dialog.__labCleanup(); } catch (e) { /* the box is going away anyway */ } } if (dialog && dialog.parentNode) dialog.parentNode.removeChild(dialog); dialog = null; clearHit(); }

  function openDialog(target, byTouch) {
    if (!ext || !ext.openDialog) { say('The panel did not load completely. Reload the page.'); return; }
    closeDialog();
    drawHit(target);
    dialog = ext.openDialog(target, byTouch);
  }

  /* the hold that opens the note box: 650 ms, opening at about 0.7 s; the README says two-thirds of a second */
  var HOLD_MS = 650, MOVE_PX = 10, timer = null, startX = 0, startY = 0, startTarget = null, suppressClick = false;
  function cancelHold() { if (timer) { clearTimeout(timer); timer = null; } doc.documentElement.classList.remove('lab-pick-on'); }
  doc.addEventListener('pointerdown', function (e) {
    if (e.button > 0 || inLab(e.target)) return;
    if (e.altKey || e.pointerType === 'mouse') { return; }   // a computer uses Alt-click; a held mouse button is not a note
    startX = e.clientX; startY = e.clientY; startTarget = e.target;
    cancelHold();
    timer = setTimeout(function () {
      timer = null; suppressClick = true;
      if (startTarget && startTarget.nodeType === 1) { openDialog(startTarget, true); }
    }, HOLD_MS);
    doc.documentElement.classList.add('lab-pick-on');
  }, true);
  doc.addEventListener('pointermove', function (e) {
    if (timer && (Math.abs(e.clientX - startX) > MOVE_PX || Math.abs(e.clientY - startY) > MOVE_PX)) cancelHold();
  }, true);
  ['pointerup', 'pointercancel', 'scroll'].forEach(function (t) {
    doc.addEventListener(t, function () {
      if (timer) cancelHold(); else doc.documentElement.classList.remove('lab-pick-on');
      /* the click that follows a long press is swallowed; if none follows, stop swallowing */
      if (suppressClick && t !== 'scroll') setTimeout(function () { suppressClick = false; }, 500);
    }, true);
  });
  /* a long press must not also follow the link it started on, or open the phone's own menu */
  doc.addEventListener('contextmenu', function (e) { if (suppressClick && !inLab(e.target)) { e.preventDefault(); } }, true);
  doc.addEventListener('click', function (e) {
    if (inLab(e.target)) return;
    if (e.altKey || pickArmed) {
      pickArmed = false; doc.documentElement.classList.remove('lab-picking');
      e.preventDefault(); e.stopPropagation(); if (e.target && e.target.nodeType === 1) openDialog(e.target); return;
    }
    if (suppressClick) { suppressClick = false; e.preventDefault(); e.stopPropagation(); }
  }, true);
  doc.addEventListener('keydown', function (e) { if (e.key === 'Escape' && pickArmed) { pickArmed = false; doc.documentElement.classList.remove('lab-picking'); say(''); } if (e.key === 'Escape' && dialog) { closeDialog(); } });

  window.__designLab = { selectorFor: Core.selectorFor, openDialog: openDialog };
  doc.dispatchEvent(new CustomEvent('design-lab-ready'));
})();
