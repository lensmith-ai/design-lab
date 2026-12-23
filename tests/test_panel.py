"""The panel (panel/*.js). The first class reads the files; the second needs Node.js; the third drives the demo page in a real
Chromium against a real server and is skipped when Playwright is not installed."""
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from helpers import NODE, REPO, dls, playwright_found

PANEL = REPO / 'panel'
JS = sorted(PANEL.glob('*.js'))


class Rule7PanelWritesNoMarkup(unittest.TestCase):
    def test_rule7_the_panel_never_writes_text_as_markup(self):
        """Everything the panel shows is built with createElement and textContent. A file that reaches for any way of writing
        HTML or running a string as code fails here."""
        bad = re.compile(r'innerHTML|outerHTML|insertAdjacentHTML|document\s*\.\s*write|DOMParser|createContextualFragment|\beval\s*\('
                         r'|\bFunction\s*\(|srcdoc|setAttribute\s*\(\s*[\'"](on|href|src|style|srcset|formaction)'
                         r'|\.\s*(src|href|action|formAction|srcset)\s*=[^=]|\.on[a-z]+\s*=[^=]|setTimeout\s*\(\s*[\'"]|setInterval\s*\(\s*[\'"]'
                         r'|\[\s*[\'"][a-zA-Z]+[\'"]\s*\+|createRange|<template|javascript:|\.cssText\s*=|\.textContent\s*\+=')
        self.assertEqual(len(JS), 4)
        for f in JS:
            text = re.sub(r'/\*.*?\*/', lambda m: '\n' * m.group(0).count('\n'), f.read_text(), flags=re.S)   # comments are not code
            if f.name == 'lab-loader.js':   # its two fixed assignments: the panel's own address plus constant file names
                for allowed in ("l.href = base + 'lab.css'", 's.src = base + f'):
                    self.assertEqual(text.count(allowed), 1, allowed)
                    text = text.replace(allowed, '')
            joined = re.sub(r'\s+', ' ', text)                                    # a call split over lines is still one call
            hit = bad.search(joined)
            self.assertIsNone(hit, '%s: %s' % (f.name, joined[max(0, hit.start() - 40):hit.end() + 40] if hit else ''))

    def test_the_hold_time_in_the_code_and_in_the_words_agree(self):
        hold = int(re.search(r'var HOLD_MS = (\d+)', (PANEL / 'lab.js').read_text()).group(1))
        self.assertEqual(hold, 650, 'two-thirds of a second; the note box opens at about 0.7 s')
        readme = (REPO / 'README.md').read_text()
        self.assertIn('press and hold it for about two-thirds of a second', readme)
        self.assertNotIn('about a second', readme + (PANEL / 'lab.js').read_text())
        self.assertIn('device toolbar', readme, 'how to try press and hold without a phone')
        self.assertIn('To use a real phone you need your own https address with a login in front of the server', readme)

    def test_readme_line_102_names_the_network_controls_not_an_absolute_guarantee(self):
        readme = (REPO / 'README.md').read_text()
        self.assertNotIn('All network access is blocked', readme)
        for control in ('cancels every request that is not for a file of your site folder', 'other host names unresolvable', 'a closed port', 'blocks service workers', 'not a guarantee'):
            self.assertIn(control, readme)
        shoot = (REPO / 'server' / 'shoot.mjs').read_text()
        for real in ("route('**/*'", 'MAP * ~NOTFOUND', '--proxy-server=http://127.0.0.1:9', "serviceWorkers: 'block'"):
            self.assertIn(real, shoot, 'the README names what the picture step really does')

    def test_n1_n3_n4_n5_the_limits_are_explained_in_the_readme(self):
        readme = (REPO / 'README.md').read_text()
        limits = readme[readme.index('## Limits'):readme.index('## If the browser sandbox cannot start')]
        for words in ('without `?query` or `#fragment`', '`/#/settings` is filed and pictured as `/`', 'newest 40 notes and says how many there are in all',
                      'at most 2,000 entries', 'even when several notes arrive at once', 'kept without a picture and says so', 'refused before anything is written', '10 strokes of 120 points and 600 points in all', '20,000 pixels', 'up to 2000 x 3000 pixels',
                      'pictured at 3', 'the picture is approximate'):
            self.assertIn(words, limits)
        self.assertIn('Chromium\'s sandbox is on', limits)

    def test_the_demo_page_says_touch_screen_not_phone(self):
        demo = (REPO / 'demo' / 'index.html').read_text()
        self.assertIn('press and hold it on a touch screen', demo)
        self.assertNotIn('on a phone', demo)

    def test_the_five_panel_files_are_the_ones_the_server_serves(self):
        self.assertEqual(sorted(p.name for p in PANEL.iterdir()), sorted(dls.PANEL_FILES))

    def test_the_demo_page_carries_the_loader_tag(self):
        self.assertIn('<script src="/design-lab/panel/lab-loader.js" defer></script>', (REPO / 'demo' / 'index.html').read_text())


@unittest.skipUnless(NODE, 'Node.js is not installed')
class CoreAgreesWithTheServer(unittest.TestCase):
    def core(self, expr):
        code = "const C=require(%s); console.log(JSON.stringify(%s))" % (json.dumps(str(PANEL / 'lab-core.js')), expr)
        r = subprocess.run([NODE, '-e', code], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_moves_and_mark_limits_are_the_same(self):
        self.assertEqual(tuple(self.core('C.MOVES')), dls.MOVES)
        self.assertEqual(self.core('C.MARK_LIMITS'), {'strokes': dls.MARK_STROKES, 'points': dls.MARK_POINTS, 'total': dls.MARK_TOTAL, 'coordMax': dls.MARK_COORD})

    def test_n5_marksOutOfRange(self):
        self.assertEqual(self.core('[C.marksOutOfRange([[[1,2],[20000,20000]]]), C.marksOutOfRange([[[1,2],[20001,5]]]), C.marksOutOfRange([[[1,2],[5,-1]]]), C.marksOutOfRange([]), C.marksOutOfRange(null)]'),
                         [False, True, True, False, False])

    def test_s5_themeSetByPage_reads_the_attribute(self):
        doc = lambda v: '{documentElement:{getAttribute:()=>%s}}' % json.dumps(v)
        self.assertEqual([self.core('C.themeSetByPage(%s)' % doc(v)) for v in ('dark', 'light', 'sepia', None, '')], [True, True, False, False, False])

    def test_any_drawing_the_panel_sends_is_one_the_server_accepts(self):
        strokes = self.core('C.normalizeMarks([[[1.4,2.6]], [[-5,-5],[30000,30000]]].concat(Array.from({length:12},(_, s)=>Array.from({length:400},(_, i)=>[i*3+s, i*2.5]))))')
        self.assertEqual(dls.check_marks({'space': 'document', 'strokes': strokes})['strokes'], strokes)
        self.assertEqual(strokes[0], [[1, 3], [1, 3]], 'a tap becomes a dot')


@unittest.skipUnless(NODE, 'Node.js is not installed')
class PanelRunInNode(unittest.TestCase):
    """The panel's scripts run against a stand-in page and server (tests/panel_stub.mjs): no browser is needed."""
    def scenario(self, name):
        r = subprocess.run([NODE, str(REPO / 'tests' / 'panel_stub.mjs'), name], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_s5_a_theme_the_page_sets_itself_is_sent_as_such(self):
        got = self.scenario('theme_payload')
        self.assertEqual(got['dark'], {'theme': 'dark', 'set': True})
        self.assertEqual(got['light'], {'theme': 'light', 'set': True})
        self.assertEqual(got['null'].get('set'), None, 'no data-theme on the page: the system setting decides, nothing to set')
        self.assertEqual(got['sepia'].get('set'), None, 'a data-theme the panel does not know is not a theme')

    def test_n5_a_mark_past_the_limit_is_not_moved_to_the_edge_without_a_word(self):
        got = self.scenario('mark_position')
        self.assertEqual(got['ok']['sent'], 1, got)
        self.assertEqual(got['ok']['strokes'][0][0], [100, 200])
        self.assertEqual(got['low']['sent'], 0, 'nothing is sent with a mark on the wrong place')
        self.assertIn('A mark goes below 20000 px', got['low']['message'])
        self.assertIn('redraw the mark higher up', got['low']['message'])

    def test_s2_a_restarted_server_does_not_break_an_open_page(self):
        got = self.scenario('session_after_restart')
        self.assertTrue(got['first'].startswith('Sent.'), got)
        self.assertTrue(got['second'].startswith('Sent. Status: queued.'), 'asked for a new secret and sent again: %s' % got['second'])
        self.assertEqual((got['sessions'], got['stored']), (2, 2))

    def test_m2_a_comment_sends_its_scroll_position_and_says_when_the_picture_is_approximate(self):
        got = self.scenario('comment_body_and_message')
        self.assertEqual(got['body']['scroll_y'], 1234)
        self.assertEqual(got['body']['kind'], 'comment')
        self.assertIn('Picture taken.', got['message'])
        self.assertIn('approximate, not the part itself (element hidden (display none on div#x))', got['message'])


def free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
    s.close()
    return port


@unittest.skipUnless(NODE and playwright_found(), 'Playwright is not installed')
class PanelInABrowser(unittest.TestCase):
    def test_alt_click_press_and_hold_steer_status_and_another_site(self):
        with tempfile.TemporaryDirectory() as t:
            data = Path(os.path.realpath(t)) / 'data'
            port = free_port()
            log = open(Path(t) / 'server.log', 'w')
            srv = subprocess.Popen([sys.executable, str(REPO / 'server' / 'design_lab_server.py'), '--site', str(REPO / 'demo'), '--data', str(data), '--port', str(port)],
                                   stdout=log, stderr=subprocess.STDOUT)
            try:
                origin = 'http://127.0.0.1:%d' % port
                for _ in range(50):
                    try:
                        socket.create_connection(('127.0.0.1', port), timeout=1).close()
                        break
                    except OSError:
                        time.sleep(0.1)
                r = subprocess.run([NODE, str(REPO / 'tests' / 'panel_check.mjs'), origin], capture_output=True, text=True, timeout=240, cwd=str(REPO))
                self.assertEqual(r.returncode, 0, r.stderr)
                got = json.loads(r.stdout.strip().splitlines()[-1])
            finally:
                srv.terminate()
                srv.wait(timeout=20)
                log.close()
            self.assertNotIn('error', got, got)
            self.assertEqual(got['selectorShown'], 'h1')
            self.assertTrue(got['sentMessage'].startswith('Sent. Status: queued.'), got)
            self.assertEqual(got['statusText'], 'Make it <img src=x onerror="window.__pwned=1"> louder')
            self.assertEqual((got['statusChip'], got['imagesInSheet'], got['pwned']), ('Queued', 0, False))
            self.assertTrue(got['steerMessage'].startswith('Sent.'), got)
            self.assertEqual(got['dialogAfterHold'], 1, 'press and hold opened the note box')
            self.assertTrue(got['phoneSelector'].endswith('h2'), got)
            self.assertEqual(got['crossSite']['session'], 'blocked')
            self.assertEqual(got['crossSite']['note'], 'blocked')
            self.assertIn(got['crossSite']['sessionNoCors'], ('opaque', 'blocked'), 'readable by nobody')   # the browser may also block a public page reaching 127.0.0.1
            q = [json.loads(x) for x in (data / 'queue.jsonl').read_text().splitlines()]
            self.assertEqual([(x['kind'], x.get('moves')) for x in q], [('comment', ['bolder']), ('steer', None)], 'the other site filed nothing')
            self.assertEqual(q[1]['marks']['space'], 'document')
            self.assertEqual(len(q[1]['marks']['strokes']), 1)


if __name__ == '__main__':
    unittest.main()
