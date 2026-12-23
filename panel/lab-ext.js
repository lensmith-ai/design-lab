/* Design Lab: the note box with named moves and a drawn mark, the whole-page steer box and the status list.
 * Loaded by lab-loader.js after lab-core.js and before lab.js, which calls LabExt.init(ctx).
 * Everything is built with createElement and textContent. Nothing a person types, or the server returns, is written as markup. */
(function () {
  'use strict';
  var Core = window.LabCore;
  if (!Core) return;
  var doc = document;
  var ext = window.LabExt = {};
  var ctx = null;
  var DRAW_COLOUR = '#ff2d95', HALO = '#ffffff';
  var STATUS_LABEL = { queued: 'Queued', 'in-round': 'In a round', staged: 'Staged', applied: 'Applied', declined: 'Declined', 'left-out': 'Left out' };

  function el(tag, cls, text) { return ctx.el(tag, cls, text); }
  function button(label, cls, onClick) {
    var b = el('button', 'lab-btn' + (cls ? ' ' + cls : ''), label);
    b.type = 'button';
    if (onClick) b.addEventListener('click', onClick);
    return b;
  }

  /* ---------------------------------------------------------------- drawing a mark on the page */
  /* A full-screen canvas above the page (below the panel's own bars). Strokes are kept in DOCUMENT pixels, so the server's picture
   * (taken at the same width) draws them in the same place. The page cannot scroll while drawing: touch-action none, wheel blocked. */
  function Marker() {
    var strokes = [], cur = null, canvas = null, g = null, bar = null, onDone = null, count = null;
    function sx() { return window.pageXOffset || 0; }
    function sy() { return window.pageYOffset || 0; }
    function sizeCanvas() {
      var dpr = Math.min(2, window.devicePixelRatio || 1);
      canvas.style.width = window.innerWidth + 'px'; canvas.style.height = window.innerHeight + 'px';
      canvas.width = Math.round(window.innerWidth * dpr); canvas.height = Math.round(window.innerHeight * dpr);
    }
    function onResize() { if (canvas) { var w = window.innerWidth + 'px', h = window.innerHeight + 'px'; if (canvas.style.width !== w || canvas.style.height !== h) sizeCanvas(); paint(); } }
    function paint() {
      if (!canvas) return;
      var w = canvas.width, h = canvas.height, k = canvas.width / Math.max(1, window.innerWidth);
      g.clearRect(0, 0, w, h);
      g.lineCap = 'round'; g.lineJoin = 'round';
      strokes.concat(cur ? [cur] : []).forEach(function (s) {
        [[HALO, 9], [DRAW_COLOUR, 5]].forEach(function (pair) {
          g.strokeStyle = pair[0]; g.lineWidth = pair[1] * k; g.beginPath();
          s.forEach(function (p, i) { var x = (p[0] - sx()) * k, y = (p[1] - sy()) * k; if (i) g.lineTo(x, y); else g.moveTo(x, y); });
          if (s.length === 1) g.lineTo((s[0][0] - sx()) * k + 0.01, (s[0][1] - sy()) * k);
          g.stroke();
        });
      });
    }
    function updateBar() { if (count) count.textContent = strokes.length + ' of ' + Core.MARK_LIMITS.strokes + ' strokes' + (strokes.length >= Core.MARK_LIMITS.strokes ? ' (full)' : ''); }
    function ensureCanvas() {
      if (canvas) return;
      canvas = el('canvas', 'lab-draw');
      canvas.setAttribute('data-lab-ui', '1');
      canvas.setAttribute('aria-hidden', 'true');
      g = canvas.getContext('2d');
      sizeCanvas();   // innerWidth/innerHeight, not 100vw/100vh: on a phone with its toolbar showing, 100vh is taller than the visible window
      doc.body.appendChild(canvas);
      window.addEventListener('resize', onResize); window.addEventListener('orientationchange', onResize); window.addEventListener('scroll', onResize, { passive: true });
      canvas.addEventListener('pointerdown', function (e) {
        e.preventDefault(); e.stopPropagation();
        if (strokes.length >= Core.MARK_LIMITS.strokes) { if (count) count.textContent = 'Full: ' + Core.MARK_LIMITS.strokes + ' strokes. Undo or Clear to draw more.'; return; }
        try { canvas.setPointerCapture(e.pointerId); } catch (x) { /* older engines */ }
        cur = [[e.clientX + sx(), e.clientY + sy()]]; paint();
      });
      canvas.addEventListener('pointermove', function (e) {
        if (!cur) return;
        e.preventDefault();
        var evs = e.getCoalescedEvents ? e.getCoalescedEvents() : [e];
        (evs.length ? evs : [e]).forEach(function (c) {
          var x = c.clientX + sx(), y = c.clientY + sy(), l = cur[cur.length - 1];
          if (Math.abs(x - l[0]) + Math.abs(y - l[1]) >= 3) cur.push([x, y]);
        });
        paint();
      });
      function end(e) { if (!cur) return; e.preventDefault(); if (strokes.length < Core.MARK_LIMITS.strokes) strokes.push(cur); cur = null; paint(); updateBar(); }
      canvas.addEventListener('pointerup', end); canvas.addEventListener('pointercancel', end);
      canvas.addEventListener('wheel', function (e) { e.preventDefault(); }, { passive: false });
      canvas.addEventListener('touchmove', function (e) { e.preventDefault(); }, { passive: false });
    }
    return {
      start: function (done) {
        ensureCanvas(); onDone = done;
        canvas.style.pointerEvents = 'auto';
        bar = el('div', 'lab-drawbar'); bar.setAttribute('data-lab-ui', '1'); bar.setAttribute('role', 'group'); bar.setAttribute('aria-label', 'Drawing tools');
        bar.appendChild(el('span', 'lab-drawhint', 'Draw on the page'));
        count = el('span', 'lab-drawcount', ''); bar.appendChild(count);
        bar.appendChild(button('Undo', '', function () { strokes.pop(); paint(); updateBar(); }));
        bar.appendChild(button('Clear', '', function () { strokes = []; paint(); updateBar(); }));
        bar.appendChild(button('Done', 'lab-go', function () { ext._stopDraw(); }));
        doc.body.appendChild(bar); updateBar(); paint();
      },
      stop: function () {
        if (bar && bar.parentNode) bar.parentNode.removeChild(bar);
        bar = null; count = null;
        if (canvas) canvas.style.pointerEvents = 'none';
        var d = onDone; onDone = null; if (d) d(Core.normalizeMarks(strokes).length, strokes.length);
      },
      marks: function () { return Core.normalizeMarks(strokes); },
      outOfRange: function () { return Core.marksOutOfRange(strokes); },
      destroy: function () {
        if (bar && bar.parentNode) bar.parentNode.removeChild(bar);
        if (canvas && canvas.parentNode) canvas.parentNode.removeChild(canvas);
        window.removeEventListener('resize', onResize); window.removeEventListener('orientationchange', onResize); window.removeEventListener('scroll', onResize);
        bar = canvas = g = cur = null; strokes = [];
      }
    };
  }

  /* keep a box inside what is visible: on a phone the on-screen keyboard shrinks the visual viewport but not the layout one */
  function fitBox(box) {
    var vv = window.visualViewport;
    if (!vv) return;
    function fit() { box.style.maxHeight = Math.max(160, vv.height - 24) + 'px'; box.style.top = Math.max(12, vv.offsetTop + 12) + 'px'; }
    fit();
    vv.addEventListener('resize', fit); vv.addEventListener('scroll', fit);
    var prev = box.__labCleanup;
    box.__labCleanup = function () { vv.removeEventListener('resize', fit); vv.removeEventListener('scroll', fit); if (prev) prev(); };
  }

  /* ---------------------------------------------------------------- the note box and the steer box */
  function buildBox(opts) {
    var marker = Marker();
    var chosen = [];
    var box = el('div', 'lab-dialog');
    box.setAttribute('role', 'dialog');
    box.setAttribute('aria-label', opts.aria);
    box.appendChild(el('h2', '', opts.title));
    if (opts.selector) box.appendChild(el('code', '', opts.selector));
    if (opts.sub) box.appendChild(el('p', 'lab-sub', opts.sub));

    var moves = el('div', 'lab-chips'); moves.setAttribute('role', 'group'); moves.setAttribute('aria-label', 'Named moves');
    Core.MOVES.forEach(function (m) {
      var c = el('button', 'lab-chipbtn', m); c.type = 'button'; c.setAttribute('aria-pressed', 'false');
      c.addEventListener('click', function () {
        var i = chosen.indexOf(m);
        if (i >= 0) chosen.splice(i, 1); else chosen.push(m);
        c.setAttribute('aria-pressed', i >= 0 ? 'false' : 'true');
      });
      moves.appendChild(c);
    });
    box.appendChild(moves);

    var ta = el('textarea');
    ta.setAttribute('maxlength', '2000');
    ta.setAttribute('aria-label', opts.kind === 'steer' ? 'Your direction for the whole page' : 'Your note');
    ta.setAttribute('placeholder', opts.placeholder);
    box.appendChild(ta);

    var tools = el('div', 'lab-row lab-tools');
    var drawBtn = button('Draw a mark', 'lab-toolbtn', function () {
      box.style.display = 'none';
      marker.start(function (kept, drawn) { box.style.display = ''; drawBtn.textContent = kept ? 'Marks: ' + kept + (kept < drawn ? ' of ' + drawn + ' drawn (the rest do not fit)' : '') + ' (redraw)' : 'Draw a mark'; ta.focus(); });
    });
    tools.appendChild(drawBtn);
    box.appendChild(tools);

    var row = el('div', 'lab-row');
    var cancel = button('Cancel', '', function () { ctx.closeDialog(); });
    var send = button('Send', 'lab-go');
    row.appendChild(cancel); row.appendChild(send);
    box.appendChild(row);

    box.__labCleanup = function () { marker.destroy(); };
    fitBox(box);
    ext._stopDraw = function () { marker.stop(); };

    send.addEventListener('click', function () {
      var text = ta.value.replace(/^\s+|\s+$/g, '');
      var marks = marker.marks();
      if (marker.outOfRange()) { ctx.say('A mark goes below ' + Core.MARK_LIMITS.coordMax + ' px on the page, further than a note can record. Nothing was sent: redraw the mark higher up.'); return; }
      if (!text && !chosen.length && !marks.length) { ctx.say('Write a few words, pick a named move or draw a mark first.'); ta.focus(); return; }
      var body = JSON.parse(JSON.stringify(opts.base));
      body.kind = opts.kind; body.text = text;
      if (chosen.length) body.moves = chosen.slice();
      if (marks.length) body.marks = { space: 'document', strokes: marks };
      if (opts.fill) opts.fill(body);
      send.disabled = true;
      ctx.say('Sending...');
      ctx.api('note', body).then(function (res) {
        send.disabled = false;
        if (res.ok) {
          var j = res.json || {};
          if (ctx.isOpen(box)) ctx.closeDialog();   // a slow answer must not close a newer box
          var p = String(j.picture || '');
          var approx = j.picture_note ? ' It is approximate, not the part itself (' + String(j.picture_note).replace(/^fallback: /, '').slice(0, 90) + ').' : '';
          var pic = p === 'ok' ? ' Picture taken.' + approx : /^skipped: /.test(p) ? ' No picture (' + p.slice(9) + ').' : p ? ' The picture did not come out (' + p.replace(/^failed: /, '') + '); your words are saved.' : '';
          ctx.say('Sent. Status: queued. Id ' + (j.id || '?') + '.' + pic);
          ext.refreshStatus();
          return;
        }
        ctx.copyText(JSON.stringify(body, null, 2)).then(function (copied) {
          ctx.say('Not sent: HTTP ' + res.status + ctx.why(res) + '.' + (copied ? ' Your note was copied instead.' : ' Your words are still in the box.'));
        });
      }, function () { send.disabled = false; ctx.say('Not sent: no answer from the Design Lab server. Your words are still in the box.'); });
    });
    return { box: box, ta: ta };
  }

  /* The click that follows a long press lands where the finger is lifted, which can be one of the box's own buttons (the box opens
   * under the finger): a press on a button of the box within 150 ms after that lift is not a press. */
  function guardLongPressLift(box) {
    var guardUntil = 0, down = true;
    var off = function () { doc.removeEventListener('pointerup', onUp, true); doc.removeEventListener('touchend', onUp, true); doc.removeEventListener('touchcancel', onCancel, true); doc.removeEventListener('pointercancel', onCancel, true); };
    var onUp = function () { if (down) guardUntil = Date.now() + 150; off(); };
    var onCancel = function () { down = false; };
    doc.addEventListener('pointerup', onUp, true); doc.addEventListener('touchend', onUp, true); doc.addEventListener('touchcancel', onCancel, true); doc.addEventListener('pointercancel', onCancel, true);
    box.addEventListener('click', function (ev) {
      if (Date.now() < guardUntil && ev.target && ev.target.closest && ev.target.closest('button')) { ev.stopPropagation(); ev.preventDefault(); }
    }, true);
    var prev = box.__labCleanup;
    box.__labCleanup = function () { off(); if (prev) prev(); };
  }

  ext.openDialog = function (target, byTouch) {
    var r = target.getBoundingClientRect();
    var built = buildBox({
      kind: 'comment', aria: 'A note on this part of the page', title: 'A note on this part', selector: ctx.selectorFor(target),
      placeholder: 'What should change here?', base: ctx.payloadBase(),
      fill: function (body) {
        body.selector = ctx.selectorFor(target);
        body.tag = target.tagName.toLowerCase();
        body.snippet = (target.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 120);
        body.rect = { x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height) };
        body.scroll_y = Math.max(0, Math.round(window.pageYOffset || 0));   // the box above was measured here; the picture step scrolls back to it
      }
    });
    doc.body.appendChild(built.box);
    if (byTouch) guardLongPressLift(built.box);
    built.ta.focus();
    return built.box;
  };

  ext.openSteer = function () {
    var built = buildBox({
      kind: 'steer', aria: 'Steer the whole page', title: 'Steer the whole page', base: ctx.payloadBase(),
      sub: 'Direction for the page as a whole, not one part: the mood, the density, what to do less of.',
      placeholder: 'Where should this page go?',
      fill: function (body) { body.scroll_y = Math.max(0, Math.round(window.pageYOffset || 0)); }
    });
    ctx.mountDialog(built.box);
    built.ta.focus();
  };

  /* ---------------------------------------------------------------- the status list */
  var sheet = null, sheetTimer = null;
  function ago(iso) {
    var t = Date.parse(iso); if (!isFinite(t)) return '';
    var s = Math.max(0, Math.round((Date.now() - t) / 1000));
    if (s < 90) return 'just now'; if (s < 5400) return Math.round(s / 60) + ' min ago'; if (s < 129600) return Math.round(s / 3600) + ' h ago';
    return Math.round(s / 86400) + ' d ago';
  }
  function statusWords(it) {
    var w = STATUS_LABEL[it.status] || String(it.status || '');
    if (it.status === 'in-round' && it.round) w = 'In round ' + it.round;
    return w;
  }
  function renderSheet(list, items, note) {
    while (list.firstChild) list.removeChild(list.firstChild);
    if (note) list.appendChild(el('p', 'lab-sub', note));
    if (!items.length) { list.appendChild(el('p', 'lab-sub', 'No notes yet.')); return; }
    items.forEach(function (it) {
      var card = el('div', 'lab-item');
      var top = el('div', 'lab-itemtop');
      top.appendChild(el('span', 'lab-stchip lab-st-' + String(it.status || 'queued').replace(/[^a-z-]/g, ''), statusWords(it)));
      top.appendChild(el('span', 'lab-itemkind', it.kind === 'steer' ? 'Steer' : 'Note'));
      top.appendChild(el('span', 'lab-itemwhen', ago(it.at)));
      card.appendChild(top);
      if (it.text) card.appendChild(el('div', 'lab-itemtext', String(it.text)));
      if (it.moves && it.moves.length) card.appendChild(el('div', 'lab-itemmeta', 'Moves: ' + it.moves.join(', ')));
      if (it.note) card.appendChild(el('div', 'lab-itemmeta', String(it.note)));
      if (it.problem) { var p = el('div', 'lab-itemproblem', 'Problem: ' + it.problem); p.setAttribute('role', 'alert'); card.appendChild(p); }
      list.appendChild(card);
    });
  }
  ext.refreshStatus = function () {
    if (!sheet) return Promise.resolve();
    var list = sheet.querySelector('.lab-list');
    return ctx.getJson('status?limit=40').then(function (r) {
      if (!sheet) return;
      if (r.ok && r.json && Array.isArray(r.json.items)) renderSheet(list, r.json.items, r.json.note || '');
      else renderSheet(list, [], 'Could not read the status: HTTP ' + r.status + ctx.why(r) + '.');
    }, function () { if (sheet) renderSheet(list, [], 'Could not read the status: no answer from the Design Lab server.'); });
  };
  ext.closeStatus = function () {
    if (sheetTimer) { clearInterval(sheetTimer); sheetTimer = null; }
    if (sheet && sheet.parentNode) sheet.parentNode.removeChild(sheet);
    sheet = null;
  };
  ext.openStatus = function () {
    ext.closeStatus();
    sheet = el('div', 'lab-sheet');
    sheet.setAttribute('data-lab-ui', '1'); sheet.setAttribute('role', 'dialog'); sheet.setAttribute('aria-label', 'Your notes and their status');
    var head = el('div', 'lab-sheethead');
    head.appendChild(el('h2', '', 'Your notes and what became of them'));
    head.appendChild(button('Refresh', '', function () { ext.refreshStatus(); }));
    head.appendChild(button('Close', '', function () { ext.closeStatus(); }));
    sheet.appendChild(head);
    var list = el('div', 'lab-list'); list.appendChild(el('p', 'lab-sub', 'Loading...')); sheet.appendChild(list);
    doc.body.appendChild(sheet);
    ext.refreshStatus();
    sheetTimer = setInterval(ext.refreshStatus, 15000);
  };

  ext.init = function (c) {
    ctx = c;
    ctx.gui.add('Steer the whole page', function () { ext.openSteer(); });
    ctx.gui.add('My notes and their status', function () { ext.openStatus(); });
  };
})();
