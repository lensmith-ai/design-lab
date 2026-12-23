/* Design Lab core: the pure parts the panel uses. No network, no storage, no markup.
 * The named moves and the limits of a drawn mark here are the same as in server/design_lab_server.py. */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.LabCore = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  var MOVES = ['bolder', 'quieter', 'more space', 'simpler', 'bigger on phone'];
  var MARK_LIMITS = { strokes: 10, points: 120, total: 600, coordMax: 20000 };

  /* The theme the page shows: its data-theme attribute when that says light or dark, else the system setting. */
  function effectiveTheme(doc) {
    var t = doc.documentElement.getAttribute('data-theme');
    if (t === 'light' || t === 'dark') return t;
    var w = doc.defaultView;
    return w.matchMedia && w.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark';
  }

  /* True when the page itself says which theme it shows (data-theme on <html>): the picture must then say so too, since a picture
   * that only sets the browser's colour preference shows the other theme on a page with its own switch. */
  function themeSetByPage(doc) {
    var t = doc.documentElement.getAttribute('data-theme');
    return t === 'light' || t === 'dark';
  }

  /* A short unique CSS selector for an element (the shortest unique end of its ancestor path). */
  function selectorFor(el) {
    var doc = el.ownerDocument, html = doc.documentElement;
    function esc(s) { return (doc.defaultView.CSS && doc.defaultView.CSS.escape) ? doc.defaultView.CSS.escape(s) : String(s).replace(/[^\w-]/g, '\\$&'); }
    if (el === html) return 'html';
    var parts = [], n = el;
    while (n && n.nodeType === 1 && n !== html) {
      var p = n.tagName.toLowerCase();
      if (n.id && doc.querySelectorAll('#' + esc(n.id)).length === 1) { parts.unshift('#' + esc(n.id)); break; }
      var cls = Array.prototype.filter.call(n.classList || [], function (c) { return /^[A-Za-z][\w-]*$/.test(c) && !/^lab-/.test(c); }).slice(0, 2);
      if (cls.length) p += '.' + cls.map(esc).join('.');
      if (n.parentElement) {
        var same = Array.prototype.filter.call(n.parentElement.children, function (c) { return c.tagName === n.tagName; });
        if (same.length > 1) p += ':nth-of-type(' + (same.indexOf(n) + 1) + ')';
      }
      parts.unshift(p);
      n = n.parentElement;
    }
    for (var i = parts.length - 1; i >= 0; i--) {
      var sel = parts.slice(i).join(' > ');
      if (sel.length > 300) break;
      try {
        var hit = doc.querySelectorAll(sel);
        if (hit.length === 1 && hit[0] === el) return sel;
      } catch (e) { /* try a longer one */ }
    }
    /* too long or not unique: structure only (tag and position) */
    var plain = [], m = el;
    while (m && m.nodeType === 1 && m !== html && plain.length < 40) {
      var t = m.tagName.toLowerCase();
      if (m.parentElement) {
        var sib = Array.prototype.filter.call(m.parentElement.children, function (c) { return c.tagName === m.tagName; });
        if (sib.length > 1) t += ':nth-of-type(' + (sib.indexOf(m) + 1) + ')';
      }
      plain.unshift(t); m = m.parentElement;
    }
    var path = 'html > ' + plain.join(' > ');
    return path.length <= 300 ? path : path.slice(path.length - 300).replace(/^[^>]*>\s*/, '');
  }

  /* [[x,y],...] -> whole-number points; a point closer than minDist to the last kept one is dropped; at most maxPts (the last point is kept) */
  function simplifyStroke(pts, minDist, maxPts) {
    var out = [], i, p, q, dx, dy, lim = MARK_LIMITS.coordMax;
    for (i = 0; i < (pts || []).length; i++) {
      p = pts[i];
      if (!p || !isFinite(p[0]) || !isFinite(p[1])) continue;
      p = [Math.max(0, Math.min(lim, Math.round(p[0]))), Math.max(0, Math.min(lim, Math.round(p[1])))];
      q = out[out.length - 1];
      if (q) { dx = p[0] - q[0]; dy = p[1] - q[1]; if (dx * dx + dy * dy < minDist * minDist) continue; }
      out.push(p);
    }
    var last = pts && pts.length ? pts[pts.length - 1] : null;
    if (last && isFinite(last[0]) && isFinite(last[1]) && out.length) {
      var l = [Math.max(0, Math.min(lim, Math.round(last[0]))), Math.max(0, Math.min(lim, Math.round(last[1])))], e = out[out.length - 1];
      if (e[0] !== l[0] || e[1] !== l[1]) out.push(l);
    }
    if (out.length > maxPts) {
      var thin = [], step = (out.length - 1) / (maxPts - 1);
      for (i = 0; i < maxPts; i++) thin.push(out[Math.round(i * step)]);
      out = thin;
    }
    return out;
  }

  /* True when a drawn point lies outside what a note can record (0 to coordMax document pixels). The panel says so instead of
   * moving the point to the edge, which would put the mark on the wrong place. */
  function marksOutOfRange(strokes) {
    var lim = MARK_LIMITS.coordMax;
    return (strokes || []).some(function (s) {
      return (s || []).some(function (p) { return p && isFinite(p[0]) && isFinite(p[1]) && (p[0] < 0 || p[1] < 0 || p[0] > lim || p[1] > lim); });
    });
  }

  /* Strokes drawn by a person (document pixels) -> the shape the server accepts: at most 10 strokes, 120 points each, 600 in all.
   * A single tap becomes a dot (two equal points). */
  function normalizeMarks(strokes) {
    var out = [], total = 0;
    (strokes || []).slice(0, MARK_LIMITS.strokes).forEach(function (s) {
      var pts = simplifyStroke(s, 4, MARK_LIMITS.points);
      if (pts.length === 1) pts.push([pts[0][0], pts[0][1]]);
      if (pts.length < 2 || total + pts.length > MARK_LIMITS.total) return;
      total += pts.length; out.push(pts);
    });
    return out;
  }

  return {
    MOVES: MOVES, MARK_LIMITS: MARK_LIMITS, effectiveTheme: effectiveTheme, themeSetByPage: themeSetByPage, selectorFor: selectorFor,
    simplifyStroke: simplifyStroke, normalizeMarks: normalizeMarks, marksOutOfRange: marksOutOfRange
  };
});
