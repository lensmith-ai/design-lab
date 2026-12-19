/* Design Lab loader. Put this one tag on a page that the Design Lab server serves:
 *
 *   <script src="/design-lab/panel/lab-loader.js" defer></script>
 *
 * It does nothing unless the page address has ?lab=1 (remembered for this tab only; ?lab=0 turns it off). Then it loads the
 * panel's other four files from the same folder, and only from this page's own origin. */
(function () {
  'use strict';
  if (window.top !== window.self) return;
  var me = document.currentScript, on = false, q = null;
  try { q = new URLSearchParams(window.location.search).get('lab'); } catch (e) { q = null; }
  try {
    if (q === '1') { window.sessionStorage.setItem('design-lab', '1'); on = true; }
    else if (q === '0') { window.sessionStorage.removeItem('design-lab'); }
    else on = window.sessionStorage.getItem('design-lab') === '1';
  } catch (e) { on = q === '1'; }
  if (!on || !me || !me.src) return;
  var base = me.src.replace(/[^\/]*$/, '');
  try { if (new URL(base).origin !== window.location.origin) return; } catch (e) { return; }
  window.DesignLabConfig = { api: '/design-lab/', base: base };
  var l = document.createElement('link');
  l.rel = 'stylesheet'; l.href = base + 'lab.css'; l.setAttribute('data-lab', 'lab.css');
  document.head.appendChild(l);
  ['lab-core.js', 'lab-ext.js', 'lab.js'].forEach(function (f) {
    var s = document.createElement('script');
    s.src = base + f; s.async = false;
    document.head.appendChild(s);
  });
})();
