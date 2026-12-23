"""server/shoot.mjs, the picture step. The first class needs only Node.js. The second runs a real Chromium through Playwright
(npm install in the repository folder, or NODE_PATH). It is skipped when Playwright is not installed, and also when one real
launch shows that Chromium's sandbox cannot start here (see helpers.chromium_problem)."""
import json
import os
import socket
import struct
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path

from helpers import NODE, REPO, chromium_problem, playwright_found

SHOOT = REPO / 'server' / 'shoot.mjs'
FILES = REPO / 'server' / 'files.mjs'


def run_shoot(job, timeout=90):
    t = time.time()
    r = subprocess.run([NODE, str(SHOOT), json.dumps(job)], capture_output=True, text=True, timeout=timeout)
    res = json.loads(r.stdout.strip().splitlines()[-1])
    return r.returncode, res, time.time() - t


def png_size(path):
    b = Path(path).read_bytes()
    assert b[:8] == b'\x89PNG\r\n\x1a\n', 'not a png'
    return struct.unpack('>II', b[16:24])


@unittest.skipUnless(NODE, 'Node.js is not installed')
class JobChecks(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.site = Path(os.path.realpath(self.tmp.name)) / 'site'
        self.site.mkdir()
        (self.site / 'index.html').write_text('<h1>x</h1>')
        (self.site / 'a.css').write_text('h1{}')

    def job(self, **over):
        j = {'origin': 'http://127.0.0.1:8765', 'siteRoot': str(self.site), 'pagePath': '/', 'selector': 'h1', 'viewport': {'w': 390, 'h': 844, 'dpr': 1},
             'theme': 'dark', 'out': str(Path(self.tmp.name) / 'x.png'), 'sandbox': True}
        j.update(over)
        return j

    def test_rule6_a_job_for_any_other_address_is_refused_before_playwright_loads(self):
        bad = ({'origin': 'http://evil.example'}, {'origin': 'https://127.0.0.1:8765'}, {'origin': 'http://127.0.0.1:8765/path'},
               {'origin': 'http://evil.example:8765'}, {'origin': 'http://localhost:8765'}, {'origin': 'http://127.0.0.1:99999'},
               {'origin': 'http://127.0.0.1:0'}, {'sandbox': 'yes'}, {'sandbox': None}, {'sandbox': 0},
               {'origin': 'file://'}, {'origin': 'http://user@127.0.0.1:8765'}, {'pagePath': 'http://evil.example/'}, {'pagePath': '//evil.example/x'},
               {'pagePath': '/../x'}, {'pagePath': '/%2e%2e/x'}, {'pagePath': '/a.css'}, {'pagePath': '/missing.html'}, {'siteRoot': 'relative'},
               {'out': 'rel.png'}, {'out': '/tmp/x.txt'}, {'selector': 'a >> b'}, {'theme': 'sepia'}, {'viewport': {'w': 5000, 'h': 800, 'dpr': 1}},
               {'marks': [[[1, 2]]]}, {'scrollY': -1}, {'themeSetByPage': 'yes'})
        env = {k: v for k, v in os.environ.items() if k != 'NODE_PATH'}
        for over in bad:
            r = subprocess.run([NODE, str(SHOOT), json.dumps(self.job(**over))], capture_output=True, text=True, timeout=60, env=env)
            res = json.loads(r.stdout.strip().splitlines()[-1])
            self.assertEqual((r.returncode, res['ok']), (1, False), over)
            self.assertNotIn('Playwright', res['detail'], 'the job is refused before Playwright is even looked for: %s' % over)

    def test_s4_the_job_check_takes_the_same_ordinary_characters_in_a_page_address(self):
        for name in ('plan(1).html', "it's.html", 'a+b.html', 'q&a=1;x.html', 'me@home,1.html', 'what!.html', 'a$b*c.html', 'a:b.html'):
            (self.site / name).write_text('<h1>x</h1>')
            r = subprocess.run([NODE, str(SHOOT), json.dumps(self.job(pagePath='/' + name))], capture_output=True, text=True, timeout=60)
            res = json.loads(r.stdout.strip().splitlines()[-1])
            self.assertNotIn(res['detail'], ('page path refused', 'the page is not an HTML file in the site folder'), name)

    def test_resolve_file_stays_inside_the_folder(self):
        root = self.site
        (root / 'a').mkdir()
        (root / 'a' / 'index.html').write_text('x')
        (root / 'ab').mkdir()
        (Path(self.tmp.name) / 'secret.txt').write_text('s')
        (root / 'ab' / 'link').symlink_to(Path(self.tmp.name) / 'secret.txt')
        (root / '.env').write_text('hidden')
        (Path(self.tmp.name) / 'site-evil').mkdir()
        (Path(self.tmp.name) / 'site-evil' / 'f.txt').write_text('e')
        code = ("import {resolveFile} from %s; const r=(u)=>resolveFile(%s,u); console.log(JSON.stringify(["
                "r('/a/'),r('/a/index.html'),r('/../secret.txt'),r('/%%2e%%2e/secret.txt'),r('/ab/link'),r('/..%%2fsite-evil/f.txt'),r('//etc/hostname'),"
                "r('/a/%%00'),r('/nope'),r('/.env'),r('relative'),r('/a%%5c..%%5csecret.txt')]))"
                % (json.dumps('file://' + str(FILES)), json.dumps(str(root))))
        r = subprocess.run([NODE, '--input-type=module', '-e', code], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads(r.stdout)
        self.assertEqual(got[:2], [str(root / 'a' / 'index.html')] * 2)
        self.assertEqual(got[2:], [None] * 10)


FIXTURE_PAGE = """<!doctype html><meta charset=utf-8><title>reveal fixture</title>
<style>body{font:16px sans-serif;margin:0;padding:12px} [hidden]{display:none!important} button{font:inherit;padding:8px}</style>
<div role=tablist id=outer>
  <button role=tab id=tab-a aria-controls=pa aria-selected=true>A</button>
  <button role=tab id=tab-b aria-controls=pb aria-selected=false>B</button>
  <button role=tab id=tab-dead aria-controls=pdead aria-selected=false>Dead</button>
</div>
<section role=tabpanel id=pa><p id=visible-p>Visible on load</p></section>
<section role=tabpanel id=pb hidden>
  <div role=tablist id=inner><button role=tab id=tab-b1 aria-controls=pb1 aria-selected=true>B1</button><button role=tab id=tab-b2 aria-controls=pb2 aria-selected=false>B2</button></div>
  <div role=tabpanel id=pb1>b1</div>
  <div role=tabpanel id=pb2 hidden><button id=deep>Deep button</button></div>
</section>
<section role=tabpanel id=pdead hidden><p id=in-dead>Never shown: its tab does nothing</p></section>
<details id=d><summary>More</summary><p id=in-details>Inside a closed details</p></details>
<div style="display:none"><p id=never>No tab, no disclosure shows this</p></div>
<script>
function pick(tablist, id){ tablist.querySelectorAll('[role=tab]').forEach(function(t){ var on=t.id===id; t.setAttribute('aria-selected',on);
  var p=document.getElementById(t.getAttribute('aria-controls')); if(t.id!=='tab-dead') p.hidden=!on; }); }
document.querySelectorAll('[role=tablist]').forEach(function(l){ l.addEventListener('click',function(e){ var t=e.target.closest('[role=tab]'); if(t) pick(l,t.id); }); });
</script>"""

OFF_ORIGIN_PAGE = """<!doctype html><meta charset=utf-8><title>off origin</title>
<link rel=stylesheet href="http://evil.example/x.css">
<style>@import url("http://127.0.0.1:CANARY/imported.css");</style>
<img src="http://203.0.113.9/x.png" alt=""><img src="http://127.0.0.1:CANARY/y.png" alt=""><img src="/local.svg" alt="local">
<img src="file:///etc/hostname" alt=""><img src="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg'/%3E" alt="">
<script>try { new WebSocket('ws://127.0.0.1:CANARY/'); } catch (e) {} fetch('http://127.0.0.1:CANARY/fetch').catch(() => {});</script>
<h1 id=t>Only this page's own files load</h1>"""

TALL_PAGE = """<!doctype html><meta charset=utf-8><title>tall</title><body style="margin:0">
<div style="display:none"><p id=never>hidden for good</p></div><div style="height:4000px;background:linear-gradient(#f00,#00f)"></div>"""

THEME_PAGE = """<!doctype html><meta charset=utf-8><title>own theme switch</title>
<style>body{margin:0;font:16px sans-serif} html[data-theme=dark] body{background:#000;color:#fff} html[data-theme=light] body{background:#fff;color:#000}</style>
<script>document.documentElement.setAttribute('data-theme', 'light')</script><h1 id=t>A page with a saved theme switch</h1>"""

REDIRECT_PAGE = """<!doctype html><meta charset=utf-8><script>location.replace('http://evil.example/');</script><h1>stay</h1>"""


@unittest.skipUnless(NODE and playwright_found(), 'Playwright is not installed')
class RealBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        why = chromium_problem()   # one real launch, as these tests make it
        if why:
            raise unittest.SkipTest(why)
        cls.tmp = tempfile.TemporaryDirectory()
        cls.site = Path(os.path.realpath(cls.tmp.name)) / 'site'
        cls.site.mkdir()
        # a canary listener: any connection that reaches it is a request that left the picture step
        cls.canary = socket.socket()
        cls.canary.bind(('127.0.0.1', 0))
        cls.canary.listen(16)
        cls.canary.settimeout(0.2)
        cls.canary_hits = []
        cls.canary_stop = False

        def watch():
            while not cls.canary_stop:
                try:
                    c, _a = cls.canary.accept()
                    cls.canary_hits.append(1)
                    c.close()
                except OSError:
                    pass
        cls.canary_thread = threading.Thread(target=watch, daemon=True)
        cls.canary_thread.start()
        (cls.site / 'index.html').write_text(FIXTURE_PAGE)
        (cls.site / 'off.html').write_text(OFF_ORIGIN_PAGE.replace('CANARY', str(cls.canary.getsockname()[1])))
        (cls.site / 'local.svg').write_text('<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><rect width="10" height="10"/></svg>')
        (cls.site / 'redirect.html').write_text(REDIRECT_PAGE)
        (cls.site / 'tall.html').write_text(TALL_PAGE)
        (cls.site / 'theme.html').write_text(THEME_PAGE)

    @classmethod
    def tearDownClass(cls):
        cls.canary_stop = True
        cls.canary_thread.join(2)
        cls.canary.close()
        cls.tmp.cleanup()

    def shoot(self, selector, rect=None, name='out', page='/', marks=None, scroll_y=None, theme='dark', theme_set_by_page=None):
        out = Path(self.tmp.name) / (name + '.png')
        out.unlink(missing_ok=True)
        job = {'origin': 'http://127.0.0.1:8765', 'siteRoot': str(self.site), 'pagePath': page, 'selector': selector,
               'viewport': {'w': 390, 'h': 700, 'dpr': 2}, 'theme': theme, 'out': str(out), 'rect': rect, 'marks': marks, 'scrollY': scroll_y, 'themeSetByPage': theme_set_by_page,
               'sandbox': os.geteuid() != 0}   # Chromium cannot start its sandbox as root
        rc, res, took = run_shoot(job)
        return rc, res, out, took

    def test_a_visible_part_is_pictured_alone(self):
        rc, res, out, _t = self.shoot('#visible-p')
        self.assertEqual((rc, res['ok']), (0, True), res)
        self.assertLess(png_size(out)[1], 700 * 2)

    def test_a_part_in_a_nested_hidden_tab_is_shown_by_clicking_outermost_first(self):
        rc, res, out, _t = self.shoot('#deep')
        self.assertEqual((rc, res['ok']), (0, True), res)
        self.assertIn('shown via tab#tab-b for pb > tab#tab-b2 for pb2', res['detail'])

    def test_a_part_in_a_closed_details_is_shown_by_opening_it(self):
        rc, res, _o, _t = self.shoot('#in-details')
        self.assertIn('shown via summary of d', res['detail'])

    def test_what_nothing_can_show_falls_back_to_a_viewport_picture_in_seconds(self):
        rc, res, out, took = self.shoot('#never', rect={'x': 20, 'y': 100, 'w': 200, 'h': 40})
        self.assertEqual((rc, res['ok']), (0, True), res)
        self.assertTrue(res['detail'].startswith('fallback: element hidden (display none on div'), res)
        w, h = png_size(out)
        self.assertEqual(w, 390 * 2)
        self.assertLess(took, 30)

    def test_m2_the_fallback_picture_is_taken_where_the_page_was_scrolled_to(self):
        box = {'x': 20, 'y': 100, 'w': 200, 'h': 40}
        top = self.shoot('#never', rect=box, name='top', page='/tall.html')
        down = self.shoot('#never', rect=box, name='down', page='/tall.html', scroll_y=1500)
        self.assertTrue(top[1]['detail'].startswith('fallback: element hidden'), top[1])
        self.assertTrue(down[1]['detail'].startswith('fallback: element hidden'), down[1])
        self.assertNotEqual(top[2].read_bytes(), down[2].read_bytes(), 'scrolled to 1500, not back to the top')

    def test_s5_a_page_with_its_own_theme_switch_is_pictured_in_the_theme_the_note_names(self):
        plain = self.shoot('#t', page='/theme.html', name='theme-plain', theme='dark')
        said = self.shoot('#t', page='/theme.html', name='theme-said', theme='dark', theme_set_by_page=True)
        for rc, res, _o, _t in (plain, said):
            self.assertEqual((rc, res['ok']), (0, True), res)
        self.assertNotEqual(plain[2].read_bytes(), said[2].read_bytes(), 'the page says light by itself; the note says dark')

    def test_marks_are_painted_into_the_picture(self):
        a = self.shoot('#visible-p', name='plain')[2].read_bytes()
        rc, res, out, _t = self.shoot('#visible-p', name='marked', marks=[[[10, 10], [200, 60]]])
        self.assertEqual((rc, res['ok']), (0, True), res)
        self.assertNotEqual(a, out.read_bytes())

    def test_rule6_requests_to_any_other_address_are_aborted(self):
        rc, res, out, _t = self.shoot('#t', page='/off.html', name='off')
        self.assertEqual((rc, res['ok']), (0, True), res)
        self.assertRegex(res['detail'], r'blocked \d+ request\(s\) to other addresses')
        time.sleep(0.5)
        self.assertEqual(self.canary_hits, [], 'no request, WebSocket or import reached the canary listener')

    def test_rule6_a_page_that_sends_the_browser_elsewhere_is_not_followed(self):
        rc, res, out, _t = self.shoot('h1', page='/redirect.html', name='redirect')
        self.assertEqual((rc, res), (1, {'ok': False, 'detail': 'the page left its own address'}))
        self.assertFalse(out.exists(), 'no picture of anything else')


if __name__ == '__main__':
    unittest.main()
