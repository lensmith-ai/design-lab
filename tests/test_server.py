"""The Design Lab server in local mode. Every local mode rule has its own class here; the classes after them check the note
shape. No browser: pictures come from a fake shooter (tests/test_shoot.py runs the real one when Playwright is installed)."""
import contextlib
import io
import json
import os
import re
import select
import shutil
import socket
import struct
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from helpers import NODE, PAGE, REPO, ServerCase, dls, note

NAME = re.compile(r'^(queue\.jsonl|\d{8}T\d{6}Z-[0-9a-f]{6}\.png)$')


class Rule1LoopbackOnly(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(os.path.realpath(self.tmp.name))
        (self.base / 'site').mkdir()

    def run_main(self, *extra):
        err = io.StringIO()
        # serve_forever never blocks here: if the refusal were missing, main would return 0 instead of hanging the test
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()), \
                mock.patch.object(dls.ThreadingHTTPServer, 'serve_forever', lambda srv, poll_interval=0.5: None):
            rc = dls.main(['--site', str(self.base / 'site'), '--data', str(self.base / 'data'), '--port', '0', *extra])
        return rc, err.getvalue()

    def test_rule1_any_other_address_is_refused_without_the_risk_flag(self):
        for host in ('0.0.0.0', '192.168.1.20', '10.0.0.1', 'localhost', '::', '::1', '127.0.0.2'):
            rc, err = self.run_main('--host', host)
            self.assertEqual(rc, 2, host)
            self.assertIn(dls.RISK_FLAG, err)
            self.assertFalse((self.base / 'data').exists(), 'nothing is made before the refusal')
            with self.assertRaises((dls.Refusal, OSError)):
                srv = dls.make_server(dls.Config(site=self.base / 'site', data=self.base / 'data', host=host, port=0))
                srv.server_close()
                raise AssertionError('make_server listened on %s' % host)

    def test_rule1_the_default_listens_on_127_0_0_1(self):
        cfg = dls.Config(site=self.base / 'site', data=self.base / 'data', port=0)
        srv = dls.make_server(cfg)
        self.addCleanup(srv.server_close)
        self.assertEqual(srv.server_address[0], '127.0.0.1')
        self.assertEqual(dls.Config(site=self.base / 'site', data=self.base / 'data').host, '127.0.0.1')

    def test_rule1_every_start_up_combination_of_the_two_flags(self):
        R, E, PO = dls.RISK_FLAG, dls.EXPOSE_FLAG, ('--public-origin', 'https://lab.example.com')
        cases = [  # (arguments, starts?)
            ((), True),
            (('--host', '0.0.0.0'), False),
            (PO, False),                                        # a public origin needs the login flag
            ((R,), False),                                      # the login flag needs a public origin
            ((R, *PO), True),                                   # the README's way: 127.0.0.1 behind your own front server
            ((R, *PO, '--host', '0.0.0.0'), False),             # another address also needs the second flag
            ((E,), False),                                      # the second flag alone means nothing
            ((E, '--host', '0.0.0.0'), False),
            ((R, E, *PO), True),                                # the second flag on 127.0.0.1 changes nothing
            ((R, '--public-origin', 'http://lab.example.com'), False),        # http over the network: refused
            ((R, '--public-origin', 'https://lab.example.com:99999'), False), # a port out of range
            ((R, '--public-origin', 'https://lab.example.com/path'), False),
            ((R, '--public-origin', 'javascript:alert(1)'), False),
            ((R, '--public-origin', 'ftp://x'), False),
            ((R, '--public-origin', 'http://localhost:9000'), True),           # http only for this computer
        ]
        for args, starts in cases:
            rc, err = self.run_main(*args)
            self.assertEqual(rc, 0 if starts else 2, (args, err))
        # the second flag with a non-loopback address: check_bind lets it through (no socket is opened on another address here)
        dls.check_bind(dls.Config(site=self.base / 'site', data=self.base / 'data', host='0.0.0.0', risk_accepted=True,
                                  expose_accepted=True, public_origin='https://lab.example.com'))

    def test_rule1_the_readme_says_what_the_flag_means(self):
        readme = (REPO / 'README.md').read_text()
        self.assertIn(dls.RISK_FLAG, readme)
        self.assertIn('login', readme[readme.index(dls.RISK_FLAG) - 600:readme.index(dls.RISK_FLAG) + 600])
        self.assertIn(dls.EXPOSE_FLAG, readme)
        self.assertIn('firewall', readme)
        self.assertIn('https', readme[readme.index(dls.RISK_FLAG) - 600:readme.index(dls.RISK_FLAG) + 900])


class Rule2OneOrigin(ServerCase):
    def test_rule2_one_process_serves_the_pages_the_panel_and_the_api(self):
        st, body, h = self.request('GET', '/', headers=self.headers(api=False, token=False, origin=False))
        self.assertEqual((st, body), (200, (self.site / 'index.html').read_bytes()))
        self.assertTrue(h['Content-Type'].startswith('text/html'))
        for f in dls.PANEL_FILES:
            st, body, _h = self.request('GET', '/design-lab/panel/' + f, headers=self.headers(api=False, token=False, origin=False))
            self.assertEqual((st, body), (200, (REPO / 'panel' / f).read_bytes()), f)
        self.assertEqual(self.get('/design-lab/session', token=False, origin=False)[0], 200)
        self.assertEqual(self.post(note())[0], 200)

    def test_rule2_the_site_folder_is_read_only(self):
        before = (self.site / 'index.html').read_bytes()
        for m in ('PUT', 'DELETE', 'PATCH'):
            self.assertEqual(self.request(m, '/index.html', raw=b'x', headers=self.headers())[0], 405, m)
        self.assertEqual(self.request('POST', '/index.html', raw=b'{}', headers=self.headers({'Content-Type': 'application/json'}))[0], 404)
        self.assertEqual((self.site / 'index.html').read_bytes(), before)
        self.assertEqual(sorted(p.name for p in self.site.iterdir()), ['index.html'])

    def test_rule2_static_paths_cannot_leave_the_site_folder(self):
        (self.base / 'secret.txt').write_text('secret')
        (self.site / 'out').symlink_to(self.base / 'secret.txt')
        (self.site / '.env').write_text('hidden')
        (self.site / 'sub').mkdir()
        (self.site / 'sub' / '.git').mkdir()
        (self.site / 'sub' / '.git' / 'config').write_text('hidden')
        (self.base / 'outdir').mkdir()
        (self.base / 'outdir' / 'secret.txt').write_text('secret')
        (self.site / 'dirlink').symlink_to(self.base / 'outdir')               # a folder symlink that leaves the site
        (self.site / 'gitlink').symlink_to(self.site / 'sub' / '.git')        # a folder symlink to a hidden folder inside it
        (self.site / 'envlink.txt').symlink_to(self.site / '.env')             # a file symlink to a hidden file inside it
        self.post(note())
        for p in ('/../secret.txt', '/%2e%2e/secret.txt', '/..%2fsecret.txt', '/sub/..%2f..%2fsecret.txt', '/out', '/.env', '/sub/.git/config',
                  '//etc/passwd', '/a%5c..%5csecret.txt', '/%00', '/../data/queue.jsonl', '/data/queue.jsonl', '/nope.html',
                  '/dirlink/secret.txt', '/gitlink/config', '/envlink.txt'):
            st, body, _h = self.request('GET', p, headers=self.headers(api=False, token=False, origin=False))
            self.assertEqual(st, 404, p)
            self.assertNotIn(b'secret', body)
            self.assertNotIn(b'hidden', body)

    def test_rule2_a_symlink_to_a_visible_file_inside_the_folder_is_served(self):
        (self.site / 'alias.html').symlink_to(self.site / 'index.html')
        st, body, h = self.request('GET', '/alias.html', headers=self.headers(api=False, token=False, origin=False))
        self.assertEqual((st, body), (200, (self.site / 'index.html').read_bytes()))
        self.assertEqual(h.get('X-Frame-Options'), 'SAMEORIGIN')

    def test_rule2_a_folder_address_gets_its_slash_on_the_same_origin(self):
        (self.site / 'sub').mkdir()
        (self.site / 'sub' / 'index.html').write_text('sub page')
        st, _b, h = self.request('GET', '/sub', headers=self.headers(api=False, token=False, origin=False))
        self.assertEqual((st, h.get('Location')), (301, '/sub/'))
        st, b, _h = self.request('GET', '/sub/', headers=self.headers(api=False, token=False, origin=False))
        self.assertEqual((st, b), (200, b'sub page'))

    def test_s3_a_folder_address_keeps_its_query_through_the_redirect(self):
        (self.site / 'sub').mkdir()
        (self.site / 'sub' / 'index.html').write_text('sub page')
        hd = self.headers(api=False, token=False, origin=False)
        self.assertEqual(self.request('GET', '/sub?lab=1', headers=hd)[2].get('Location'), '/sub/?lab=1')
        self.assertEqual(self.request('GET', '/sub?a=1&b=%20x', headers=hd)[2].get('Location'), '/sub/?a=1&b=%20x')
        self.assertEqual(self.request('GET', '/sub?', headers=hd)[2].get('Location'), '/sub/')
        # a query with anything but plain URL characters is dropped, never copied into a header
        self.assertEqual(self.request('GET', '/sub?x=<b>"y"', headers=hd)[2].get('Location'), '/sub/')
        self.assertEqual(self.request('HEAD', '/sub?lab=1', headers=hd)[2].get('Location'), '/sub/?lab=1')

    def test_rule2_only_the_five_panel_files_are_served_from_the_panel_folder(self):
        for p in ('/design-lab/panel/../server/design_lab_server.py', '/design-lab/panel/x.js', '/design-lab/panel/', '/design-lab/server/shoot.mjs',
                  '/design-lab/panel/%2e%2e/README.md'):
            self.assertEqual(self.request('GET', p, headers=self.headers(api=False, token=False, origin=False))[0], 404, p)

    def test_rule2_the_data_folder_may_not_be_inside_the_site_folder_or_hold_it(self):
        for site, data in ((self.site, self.site / 'notes'), (self.site, self.site), (self.base / 'd' / 'site', self.base / 'd')):
            site.mkdir(parents=True, exist_ok=True)
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(dls.main(['--site', str(site), '--data', str(data), '--port', '0']), 2, (site, data))


class Rule3SecretOriginHost(ServerCase):
    def test_rule3_the_secret_is_32_random_bytes_and_new_at_every_start(self):
        self.assertRegex(self.cfg.token, r'^[0-9a-f]{64}$')
        self.assertGreaterEqual(dls.TOKEN_BYTES, 32)
        self.assertNotEqual(dls.Config(site=self.site, data=self.data).token, dls.Config(site=self.site, data=self.data).token)

    def test_rule3_a_note_without_the_secret_or_with_a_wrong_one_is_refused(self):
        wrong = ('0' * 64, self.cfg.token[:-1] + ('0' if self.cfg.token[-1] != '0' else '1'), self.cfg.token + 'x', '', 'é' * 64)
        self.assertEqual(self.post(note(), token=False)[0], 403)
        for w in wrong:
            self.assertEqual(self.post(note(), {'X-Design-Lab-Token': w.encode('utf-8').decode('latin-1')})[0], 403, w)
        self.assertEqual(self.get('/design-lab/status', token=False)[0], 403)
        self.assertEqual(self.get('/design-lab/status', {'X-Design-Lab-Token': '0' * 64})[0], 403)
        self.assertEqual(self.queue(), [])

    def test_rule3_a_note_from_another_website_is_refused(self):
        for extra in ({'Origin': 'https://evil.example'}, {'Origin': 'null'}, {'Origin': 'http://127.0.0.1:%d' % (self.port + 1)},
                      {'Origin': 'http://127.0.0.1:%d.evil.example' % self.port}, {'Sec-Fetch-Site': 'cross-site'}, {'Sec-Fetch-Site': 'same-site'}):
            self.assertEqual(self.post(note(), extra)[0], 403, extra)
        self.assertEqual(self.post(note(), origin=False)[0], 403, 'a note must carry an Origin')
        self.assertEqual(self.post(note(), api=False)[0], 400, 'and the custom header')
        self.assertEqual(self.get('/design-lab/status', {'Origin': 'https://evil.example'})[0], 403)
        self.assertEqual(self.queue(), [])
        self.assertEqual(self.post(note(), {'Sec-Fetch-Site': 'same-origin'})[0], 200)

    def test_rule3_a_wrong_host_header_is_refused_everywhere_dns_rebinding(self):
        for host in ('evil.example:%d' % self.port, 'evil.example', '127.0.0.1:%d' % (self.port + 1), '127.0.0.1', '', None):
            h = {'Host': host}
            self.assertEqual(self.post(note(), h)[0], 403, host)
            self.assertEqual(self.get('/design-lab/session', h, token=False, origin=False)[0], 403, host)
            self.assertEqual(self.get('/design-lab/status', h, origin=False)[0], 403, host)
            self.assertEqual(self.request('GET', '/index.html', headers=self.headers(h, api=False, token=False, origin=False))[0], 403, host)
            self.assertEqual(self.request('GET', '/design-lab/panel/lab.js', headers=self.headers(h, api=False, token=False, origin=False))[0], 403, host)
        self.assertEqual(self.queue(), [])
        ok = {'Host': 'localhost:%d' % self.port, 'Origin': 'http://localhost:%d' % self.port}
        self.assertEqual(self.post(note(), ok)[0], 200, 'localhost is the same machine')

    def test_rule3_the_session_answer_checks_host_origin_fetch_site_and_the_custom_header(self):
        st, body = self.get('/design-lab/session', token=False, origin=False)
        self.assertEqual((st, body['token']), (200, self.cfg.token))
        self.assertEqual(self.get('/design-lab/session', token=False)[0], 200, 'its own Origin is fine')
        for extra, want in (({'X-Design-Lab': None}, 400), ({'Origin': 'https://evil.example'}, 403), ({'Sec-Fetch-Site': 'cross-site'}, 403),
                            ({'Sec-Fetch-Site': 'same-site'}, 403), ({'Sec-Fetch-Site': 'none'}, 403), ({'Host': 'evil.example:%d' % self.port}, 403)):
            st, body = self.get('/design-lab/session', extra, token=False, origin=False)
            self.assertEqual(st, want, extra)
            self.assertNotIn(self.cfg.token, json.dumps(body))
        st, _b, h = self.request('GET', '/design-lab/session', headers=self.headers(token=False))
        self.assertNotIn('Access-Control-Allow-Origin', h)
        st, _b, h = self.request('OPTIONS', '/design-lab/session', headers=self.headers({'Origin': 'https://evil.example', 'Access-Control-Request-Headers': 'x-design-lab'}, token=False))
        self.assertEqual(st, 405, 'a CORS preflight is refused')
        self.assertFalse(any(k.lower().startswith('access-control') for k in h))

    def test_rule3_the_secret_is_compared_in_constant_time(self):
        with mock.patch.object(dls.hmac, 'compare_digest', wraps=dls.hmac.compare_digest) as spy:
            self.assertEqual(self.post(note())[0], 200)
            self.assertEqual(self.post(note(), {'X-Design-Lab-Token': 'f' * 64})[0], 403)
        self.assertGreaterEqual(spy.call_count, 2)

    def test_rule3_the_secret_never_reaches_the_queue_a_file_or_a_log(self):
        """Every route, refused and accepted, with stdout and stderr captured: the secret is in the session answer and nowhere else."""
        self.cfg.log = True
        out, err, answers = io.StringIO(), io.StringIO(), []
        self.cfg.shooter = lambda job, cfg: (False, 'Node.js is not installed')
        with mock.patch.object(dls.sys, 'stderr', err), mock.patch.object(dls.sys, 'stdout', out), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            calls = [('GET', '/', None, self.headers(api=False, token=False, origin=False)),
                     ('GET', '/design-lab/panel/lab.js', None, self.headers(api=False, token=False, origin=False)),
                     ('GET', '/design-lab/health', None, self.headers()),
                     ('GET', '/design-lab/status?limit=5', None, self.headers()),
                     ('GET', '/design-lab/status?t=x', None, self.headers()),
                     ('GET', '/design-lab/nope', None, self.headers()),
                     ('HEAD', '/index.html', None, self.headers()),
                     ('POST', '/design-lab/note', note(), self.headers({'Content-Type': 'application/json'})),
                     ('POST', '/design-lab/note', note(), self.headers({'Content-Type': 'application/json', 'Origin': 'https://evil.example'})),
                     ('POST', '/design-lab/note', note(), self.headers({'Content-Type': 'application/json', 'X-Design-Lab-Token': 'f' * 64})),
                     ('POST', '/design-lab/note', None, self.headers({'Content-Type': 'application/json'})),
                     ('PUT', '/design-lab/note', None, self.headers()),
                     ('OPTIONS', '/design-lab/session', None, self.headers()),
                     ('GET', '/design-lab/session', None, self.headers({'Host': 'evil.example'}, token=False))]
            for m, path, body, h in calls:
                st, payload, hdrs = self.request(m, path, body, h)
                answers.append(payload + json.dumps(hdrs).encode())
            st, payload, _h = self.request('GET', '/design-lab/session', None, self.headers(token=False))
        self.assertIn(self.cfg.token.encode(), payload, 'the session answer is the one place')
        self.assertIn('POST /design-lab/note', err.getvalue())
        self.assertNotIn(self.cfg.token, err.getvalue() + out.getvalue())
        for a in answers:
            self.assertNotIn(self.cfg.token.encode(), a)
        files = [p for p in self.base.rglob('*') if p.is_file()]
        self.assertTrue(any(p.name == 'queue.jsonl' for p in files))
        for p in files:
            self.assertNotIn(self.cfg.token.encode(), p.read_bytes(), p.name)
        self.assertNotIn(self.cfg.token, json.dumps(self.jobs))


class LogLines(ServerCase):
    def test_a_request_line_cannot_put_control_characters_in_your_terminal(self):
        self.cfg.log = True
        err = io.StringIO()
        with mock.patch.object(dls.sys, 'stderr', err):
            s = socket.create_connection(('127.0.0.1', self.port), timeout=10)
            s.sendall(b'GET /a\x1b]0;owned\x07\x1b[2J HTTP/1.0\r\nHost: 127.0.0.1:%d\r\n\r\n' % self.port)
            s.recv(400)
            s.close()
            time.sleep(0.2)
        self.assertIn('\\x1b]0;owned\\x07', err.getvalue())
        self.assertNotIn('\x1b', err.getvalue())
        self.assertNotIn('\x07', err.getvalue())


class Rule4OnlyTheDataFolder(ServerCase):
    def test_rule4_every_name_in_the_data_folder_is_made_by_the_server(self):
        for _ in range(3):
            self.assertEqual(self.post(note())[0], 200)
        names = sorted(p.name for p in self.data.iterdir())
        self.assertEqual(len(names), 4)
        for n in names:
            self.assertRegex(n, NAME)
        self.assertEqual(self.files_outside(), [])
        self.assertEqual(oct((self.data / 'queue.jsonl').stat().st_mode & 0o777), '0o600')

    def test_rule4_traversal_in_every_field_never_reaches_a_file_name(self):
        evil = ('../../evil', '/etc/passwd', '..\\..\\evil', '%2e%2e%2fevil', 'evil\x00.png', '../../../../tmp/evil.png', 'C:\\evil')
        fields = ('url', 'selector', 'tag', 'snippet', 'text', 'theme', 'kind')
        for f in fields:
            for e in evil:
                self.post(note(**{f: e}))
        for e in evil:
            self.post(note(moves=[e]))
            self.post(note(viewport={'w': 390, 'h': 844, e: 1}))
            self.post(note(rect={'x': 1, 'y': 2, 'w': 3, e: 4}))
            self.post(note(**{e: 'x'}))
            self.post(note(kind='steer', selector=None, tag=None, snippet=None, rect=None, scroll_y=e))
        self.assertGreater(len(self.queue()), 10, 'notes with odd text are still filed')
        for p in self.data.iterdir():
            self.assertRegex(p.name, NAME)
        for job in self.jobs:
            self.assertEqual(Path(job['out']).parent, self.data)
            self.assertRegex(Path(job['out']).name, NAME)
        self.assertEqual(self.files_outside(), [])
        self.assertEqual([p for p in Path('/tmp').glob('evil*')], [])

    def test_rule4_a_symlinked_data_folder_is_refused_at_start_and_while_running(self):
        elsewhere = self.base / 'elsewhere'
        elsewhere.mkdir()
        shutil.rmtree(self.data)
        self.data.symlink_to(elsewhere)
        self.assertEqual(self.post(note())[0], 500)
        self.assertEqual(list(elsewhere.iterdir()), [])
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(dls.main(['--site', str(self.site), '--data', str(self.data), '--port', '0']), 2)
        self.assertEqual(list(elsewhere.iterdir()), [])

    def test_rule4_the_queue_file_is_never_followed_through_a_symlink(self):
        victim = self.base / 'victim'
        victim.write_text('keep\n')
        (self.data / 'queue.jsonl').symlink_to(victim)
        self.assertEqual(self.post(note())[0], 500)
        self.assertEqual(victim.read_text(), 'keep\n')

    def test_rule4_a_full_data_folder_is_refused(self):
        self.cfg.file_cap = 2
        (self.data / 'a').write_text('x')
        (self.data / 'b').write_text('x')
        self.assertEqual(self.post(note())[0], 507)

    def entries(self):
        return sorted(p.name for p in self.data.iterdir())

    def test_n3_the_cap_says_what_it_is(self):
        self.cfg.file_cap = 2
        (self.data / 'a').write_text('x')
        (self.data / 'b').write_text('x')
        st, body = self.post(note())
        self.assertEqual(st, 507)
        self.assertIn('2 entries', body['error'])
        self.assertIn('Move the pictures of finished notes', body['error'])

    def test_r2_m2_fresh_folder_where_only_the_queue_fits_keeps_the_text_without_a_picture(self):
        self.cfg.file_cap = 1
        st, body = self.post(note())
        self.assertEqual(st, 200, body)
        self.assertEqual(body['picture'], 'skipped: no room for a picture in the data folder')
        self.assertEqual(self.entries(), ['queue.jsonl'], 'the bound holds: one entry, no picture')
        self.assertEqual(self.jobs, [], 'no picture was even tried')
        self.assertEqual(self.queue()[0]['picture'], None)
        self.assertEqual(self.post(note())[0], 200, 'the queue exists: more text is kept')
        self.assertEqual(self.entries(), ['queue.jsonl'])
        self.assertEqual(len(self.queue()), 2)

    def test_r2_m2_fresh_folder_where_nothing_fits_refuses_before_writing(self):
        self.cfg.file_cap = 1
        (self.data / 'a').write_text('x')
        st, body = self.post(note())
        self.assertEqual(st, 507)
        self.assertEqual(self.entries(), ['a'], 'nothing was written: no queue, no picture')
        self.assertEqual(self.jobs, [])

    def test_r2_m2_fresh_folder_with_room_for_both_takes_the_picture(self):
        self.cfg.file_cap = 2
        st, body = self.post(note())
        self.assertEqual((st, body['picture']), (200, 'ok'))
        self.assertEqual(len(self.entries()), 2)

    def test_r2_m2_an_existing_queue_at_the_cap_keeps_the_text_without_a_picture(self):
        (self.data / 'queue.jsonl').write_text('')
        (self.data / 'other').write_text('x')
        self.cfg.file_cap = 2
        st, body = self.post(note())
        self.assertEqual(st, 200, body)
        self.assertTrue(body['picture'].startswith('skipped: no room'), body)
        self.assertEqual(self.entries(), ['other', 'queue.jsonl'])
        self.assertEqual(len(self.queue()), 1)
        # one place free: the picture takes it, and the next note has none
        (self.data / 'other').unlink()
        self.assertEqual(self.post(note())[1]['picture'], 'ok')
        self.assertEqual(len(self.entries()), 2)
        self.assertTrue(self.post(note())[1]['picture'].startswith('skipped: no room'))
        self.assertEqual(len(self.entries()), 2)

    def test_r2_m2_simultaneous_notes_near_the_cap_never_pass_it(self):
        import threading
        self.cfg.file_cap = 2
        entered, release = threading.Event(), threading.Event()

        def slow(job, cfg):
            entered.set()
            release.wait(20)
            Path(job['out']).write_bytes(b'\x89PNG fake')
            return True, 'fake'
        self.cfg.shooter = slow
        results = {}

        def send(name):
            results[name] = self.post(note(text=name))
        a = threading.Thread(target=send, args=('first',))
        a.start()
        self.assertTrue(entered.wait(10), 'the first picture is being taken')
        b = threading.Thread(target=send, args=('second',))
        b.start()
        b.join(3)   # the second note has only the queue slot left: it must not wait for a picture it cannot have
        release.set()
        a.join(20)
        b.join(20)
        self.assertEqual({k: v[0] for k, v in results.items()}, {'first': 200, 'second': 200})
        self.assertEqual(results['first'][1]['picture'], 'ok')
        self.assertTrue(results['second'][1]['picture'].startswith('skipped: no room'), results['second'])
        self.assertEqual(len(self.entries()), 2, self.entries())
        self.assertEqual(sorted(q['text'] for q in self.queue()), ['first', 'second'])
        self.assertEqual(self.cfg.pictures_reserved, 0, 'every promise is given back')


class Rule5Limits(ServerCase):
    def raw(self, head: bytes, body: bytes = b''):
        s = socket.create_connection(('127.0.0.1', self.port), timeout=10)
        s.sendall(b'POST /design-lab/note HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nOrigin: %s\r\nContent-Type: application/json\r\nX-Design-Lab: 1\r\nX-Design-Lab-Token: %s\r\n'
                  % (self.port, self.origin.encode(), self.cfg.token.encode()) + head + b'\r\n' + body)
        data = s.recv(400)
        s.close()
        return int(data.split(b' ', 2)[1])

    def test_rule5_a_body_over_32_kb_is_refused_and_nothing_is_filed(self):
        self.assertEqual(self.post(note(text='x' * (dls.MAX_BODY + 10)))[0], 413)
        self.assertEqual(self.raw(b'Content-Length: 99999999\r\n'), 413)
        self.assertEqual(self.raw(b'Content-Length: ' + b'9' * 5000 + b'\r\n'), 413)
        self.assertEqual(self.queue(), [])

    def test_rule5_json_only_with_a_content_length(self):
        self.assertEqual(self.post(note(), {'Content-Type': 'text/plain'})[0], 415)
        self.assertEqual(self.post(note(), {'Content-Type': 'application/x-www-form-urlencoded'})[0], 415)
        self.assertEqual(self.post(None, raw=b'{not json')[0], 400)
        self.assertEqual(self.post(None, raw=b'\xff\xfe')[0], 400)
        self.assertEqual(self.raw(b'Transfer-Encoding: chunked\r\n', b'0\r\n\r\n'), 411)
        self.assertEqual(self.raw(b'Content-Length: -5\r\n'), 411)
        self.assertEqual(self.raw('Content-Length: \u00b2\r\n'.encode('utf-8')), 411)
        deep = b'[' * 16000 + b']' * 16000
        self.assertEqual(self.raw(b'Content-Length: %d\r\n' % len(deep), deep), 400)
        self.assertEqual(self.queue(), [])

    def test_rule5_at_most_so_many_notes_a_minute(self):
        """The limiter the server builds from its defaults: 30 notes, then 429."""
        codes = [self.post(note())[0] for _ in range(32)]
        self.assertEqual(codes, [200] * 30 + [429, 429])
        self.assertEqual(len(self.queue()), 30)

    def test_rule5_at_most_so_many_reads_a_minute(self):
        """The limiter the server builds from its defaults: 240 session and status reads, then 429."""
        codes = [self.get('/design-lab/session', token=False)[0] for _ in range(120)] + [self.get('/design-lab/status')[0] for _ in range(122)]
        self.assertEqual(codes, [200] * 240 + [429, 429])

    def test_rule5_one_deadline_for_the_whole_request_even_when_bytes_keep_coming(self):
        """A client that sends one byte every 0.25 s never trips the 15 s idle timeout; the 2 s deadline must cut it off anyway."""
        self.cfg.request_deadline = 2.0
        s = socket.create_connection(('127.0.0.1', self.port), timeout=10)
        payload = b'GET /index.html HTTP/1.0\r\nHost: 127.0.0.1:%d\r\nX-Slow: ' % self.port + b'a' * 60
        t0, closed_after = time.time(), None
        for ch in payload:
            try:
                s.sendall(bytes([ch]))
            except OSError:
                closed_after = time.time() - t0
                break
            ready, _w, _x = select.select([s], [], [], 0.25)
            if ready:
                try:
                    got = s.recv(100)
                except OSError:
                    got = b''
                if got == b'':
                    closed_after = time.time() - t0
                    break
        s.close()
        self.assertIsNotNone(closed_after, 'the connection was still open after %.1f s of dripping' % (time.time() - t0))
        self.assertLess(closed_after, 6)

    def test_rule5_a_cap_on_open_connections(self):
        self.cfg.max_connections = 3
        self.srv.slots = dls.threading.BoundedSemaphore(3)
        idle = [socket.create_connection(('127.0.0.1', self.port), timeout=10) for _ in range(3)]
        time.sleep(0.3)
        extra = socket.create_connection(('127.0.0.1', self.port), timeout=10)
        self.assertIn(b' 503 ', extra.recv(200))
        extra.close()
        for c in idle:
            c.close()
        time.sleep(0.3)
        self.assertEqual(self.get('/design-lab/health')[0], 200, 'the slots come back when connections close')

    def test_rule5_the_queue_has_a_size_cap_with_a_plain_way_out(self):
        self.cfg.max_queue = 2000
        codes = [self.post(note())[0] for _ in range(12)]
        self.assertIn(507, codes)
        st, body = self.post(note())
        self.assertEqual(st, 507)
        self.assertIn('Move queue.jsonl, rounds.jsonl and status.jsonl', body['error'])
        self.assertLess((self.data / 'queue.jsonl').stat().st_size, 2000 + dls.MAX_BODY)
        self.assertEqual(dls.MAX_QUEUE, 8 * 1024 * 1024)

    def test_rule5_a_client_that_goes_away_leaves_one_line_not_a_trace(self):
        (self.site / 'big.txt').write_bytes(b'x' * (8 * 1024 * 1024))
        self.cfg.log = True
        err = io.StringIO()
        with mock.patch.object(dls.sys, 'stderr', err), contextlib.redirect_stderr(err):
            for _ in range(3):
                s = socket.create_connection(('127.0.0.1', self.port), timeout=10)
                s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
                s.sendall(b'GET /big.txt HTTP/1.0\r\nHost: 127.0.0.1:%d\r\n\r\n' % self.port)
                s.recv(100)
                s.close()   # reset while the file is being sent
            time.sleep(0.5)
        self.assertNotIn('Traceback', err.getvalue())

    def test_rule5_the_limit_window_slides(self):
        now = [0.0]
        lim = dls.Limiter(2, 10.0, clock=lambda: now[0])
        self.assertEqual([lim.allow(), lim.allow(), lim.allow()], [True, True, False])
        now[0] = 11.0
        self.assertTrue(lim.allow())

    def test_rule5_unknown_routes_are_refused(self):
        for path in ('/design-lab/other', '/design-lab/note?x=1', '/design-lab/comment', '/design-lab/../design-lab/note', '/index.html'):
            self.assertEqual(self.post(note(), path=path)[0], 404, path)
        for path in ('/design-lab/nope', '/design-lab/', '/design-lab/panel', '/design-lab/session/x'):
            self.assertEqual(self.get(path)[0], 404, path)
        self.assertEqual(self.queue(), [])

    def test_rule5_other_methods_are_refused(self):
        for m in ('PUT', 'DELETE', 'PATCH', 'OPTIONS', 'TRACE', 'CONNECT'):
            for path in ('/design-lab/note', '/index.html'):
                st, _b, h = self.request(m, path, headers=self.headers())
                self.assertEqual(st, 405, (m, path))
        self.assertEqual(self.request('PROPFIND', '/design-lab/note', headers=self.headers())[0], 501)
        self.assertEqual(self.queue(), [])

    def test_rule5_a_read_with_a_body_is_refused(self):
        st, _b, _h = self.request('GET', '/design-lab/status', headers=self.headers({'Content-Length': '5'}), raw=None)
        self.assertEqual(st, 400)


class Rule6Pictures(ServerCase):
    def test_rule6_only_html_files_of_the_site_reach_the_picture_step(self):
        (self.site / 'style.css').write_text('h1{}')
        (self.base / 'outside.html').write_text('<h1>outside</h1>')
        (self.site / 'link.html').symlink_to(self.base / 'outside.html')
        (self.site / '.hidden.html').write_text('<h1>hidden</h1>')
        for url in ('/missing.html', '/style.css', '/link.html', '/.hidden.html', '/sub/', '/index.html/x'):
            st, body = self.post(note(url=url))
            self.assertEqual(st, 200, url)
            self.assertTrue(body['picture'].startswith('skipped: the page is not an HTML file'), (url, body))
        for url in ('/../outside.html', '/%2e%2e/outside.html', '/a%00.html', '//evil.example/x.html', 'http://evil.example/', 'https://127.0.0.1/index.html', '/a\\b.html'):
            self.assertEqual(self.post(note(url=url))[0], 422, url)
        self.assertEqual(self.jobs, [], 'the shooter was never called')
        for url in ('/', '/index.html'):
            self.assertEqual(self.post(note(url=url))[1]['picture'], 'ok')
        self.assertEqual(len(self.jobs), 2)

    def test_rule6_the_job_names_the_servers_own_origin_the_site_folder_and_a_file_in_the_data_folder(self):
        self.post(note(marks={'space': 'document', 'strokes': [[[1, 2], [3, 4]]]}))
        job = self.jobs[0]
        self.assertEqual((job['origin'], job['siteRoot'], job['pagePath']), (self.origin, str(self.site), '/index.html'))
        self.assertIs(job['sandbox'], True, 'the browser sandbox is on unless the server was started without it')
        self.assertEqual(Path(job['out']).parent, self.data)
        self.assertEqual(job['marks'], [[[1, 2], [3, 4]]])
        self.assertEqual(job['viewport'], {'w': 390, 'h': 844, 'dpr': 3.0})

    def test_rule6_a_failing_or_raising_shooter_never_loses_the_note(self):
        for shooter, want in ((lambda j, c: (False, 'boom'), 'failed: boom'), (lambda j, c: 1 / 0, 'failed: ZeroDivisionError')):
            self.cfg.shooter = shooter
            st, body = self.post(note())
            self.assertEqual((st, body.get('picture')), (200, want), body)
        self.assertEqual(len(self.queue()), 2)
        self.assertEqual([p.name for p in self.data.glob('*.png')], [])

    def test_rule6_a_browser_sandbox_that_cannot_start_is_a_set_up_matter_not_a_red_problem(self):
        why = 'node exit 1: the browser sandbox could not start, see README "If the browser sandbox cannot start": browserType.launch: x'
        self.cfg.shooter = lambda j, c: (False, why)
        st, body = self.post(note())
        self.assertEqual(st, 200)
        self.assertEqual(body['picture'], 'skipped: ' + dls.SANDBOX_REASON)
        item = self.get('/design-lab/status')[1]['items'][0]
        self.assertEqual(item['problem'], '', 'plain, not a red problem')
        self.assertEqual(item['note'], 'No picture (%s).' % dls.SANDBOX_REASON)
        self.assertEqual(len(self.queue()), 1)

    def test_rule6_the_sandbox_message_names_the_readme_section_and_the_section_exists(self):
        title = 'If the browser sandbox cannot start'
        readme = (REPO / 'README.md').read_text()
        self.assertRegex(readme, r'(?m)^## %s$' % title)
        self.assertIn('"%s"' % title, dls.SANDBOX_REASON)
        self.assertIn('"%s"' % title, (REPO / 'server' / 'shoot.mjs').read_text())
        for word in ('AppArmor', 'apparmor_restrict_unprivileged_userns', dls.NO_SANDBOX_FLAG, 'container', 'system-wide'):
            self.assertIn(word, readme[readme.index('## ' + title):])
        self.assertNotIn('only when you run the server as root', readme.lower())

    def test_rule6_a_picture_that_is_a_symlink_is_thrown_away(self):
        def sneaky(job, cfg):
            os.symlink('/etc/hostname', job['out'])
            return True, 'fake'
        self.cfg.shooter = sneaky
        self.assertEqual(self.post(note())[1]['picture'], 'failed: no usable picture file')
        self.assertEqual(list(self.data.glob('*.png')), [])

    def test_rule6_the_picture_rate_limit_skips_the_picture_and_keeps_the_note(self):
        self.cfg.limiter_shots = dls.Limiter(1, 60.0)
        self.assertEqual([self.post(note())[1]['picture'] for _ in range(2)], ['ok', 'skipped: picture rate limit'])
        self.assertEqual(len(self.queue()), 2)

    def test_rule6_the_sandbox_flag_reaches_the_job_and_nothing_else_turns_it_off(self):
        self.cfg.picture_sandbox = False
        self.post(note())
        self.assertIs(self.jobs[-1]['sandbox'], False)
        rc = None
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()) as out, \
                mock.patch.object(dls.ThreadingHTTPServer, 'serve_forever', lambda srv, poll_interval=0.5: None):
            rc = dls.main(['--site', str(self.site), '--data', str(self.data), '--port', '0', dls.NO_SANDBOX_FLAG])
        self.assertEqual(rc, 0)
        self.assertIn('sandbox OFF', out.getvalue())
        shoot = (REPO / 'server' / 'shoot.mjs').read_text()
        self.assertIn('chromiumSandbox: sandbox', shoot)
        self.assertNotIn('--no-sandbox', shoot)

    def test_rule6_a_timeout_also_kills_a_child_that_started_its_own_session(self):
        """Playwright starts Chromium in a session of its own; killing node's process group alone would leave it running."""
        marker = self.base / 'grandchild-pid'
        script = self.base / 'fake_shoot.py'
        script.write_text('import subprocess, sys, time\n'
                          'c = subprocess.Popen(["sleep", "60"], start_new_session=True, stdin=subprocess.DEVNULL,\n'
                          '                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)   # like Chromium: its own pipes\n'
                          'open(%r, "w").write(str(c.pid))\n'
                          'time.sleep(60)\n' % str(marker))
        cfg = dls.Config(site=self.site, data=self.data, node=sys.executable, shoot=script, shot_timeout=2, log=False)
        t0 = time.time()
        self.assertEqual(dls.node_shooter({'x': 1}, cfg), (False, 'timed out after 2s'))
        self.assertLess(time.time() - t0, 10)
        pid = int(marker.read_text())
        time.sleep(0.5)
        try:
            state = Path('/proc/%d/stat' % pid).read_text().split(') ')[1][0]
        except OSError:
            state = 'gone'
        self.assertIn(state, ('gone', 'Z'), 'the detached child must not outlive the picture step')

    def test_rule6_without_node_or_playwright_the_note_is_kept_without_a_picture(self):
        self.cfg.shooter = None
        self.cfg.node = str(self.base / 'no-node-here')
        st, body = self.post(note())
        self.assertEqual((st, body['picture']), (200, 'skipped: Node.js is not installed'))
        items = self.get('/design-lab/status')[1]['items']
        self.assertEqual((items[0]['problem'], items[0]['note']), ('', 'No picture (Node.js is not installed).'), 'plain, not a red problem')
        if NODE:
            alone = self.base / 'alone'
            alone.mkdir()
            for f in ('shoot.mjs', 'files.mjs'):
                shutil.copy(REPO / 'server' / f, alone / f)
            self.cfg.node, self.cfg.shoot = NODE, alone / 'shoot.mjs'
            env = {k: v for k, v in os.environ.items() if k != 'NODE_PATH'}
            env['HOME'] = str(self.base)
            with mock.patch.dict(os.environ, env, clear=True):
                st, body = self.post(note())
            self.assertEqual(st, 200)
            self.assertEqual(body['picture'], 'skipped: Playwright is not installed', body)
        self.assertEqual(len(self.queue()), 1 + bool(NODE))
        self.assertEqual(list(self.data.glob('*.png')), [])


@unittest.skipUnless(NODE, 'Node.js is not installed')
class NodeShooter(ServerCase):
    """How the server reads shoot.mjs's answer: a timeout kills the whole process group; a failure says why."""

    def cfg_with(self, script_body, timeout=10):
        script = self.base / 'fake_shoot.js'
        script.write_text(script_body)
        return dls.Config(site=self.site, data=self.data, shoot=script, shot_timeout=timeout, node=NODE, log=False)

    def test_answers_failures_and_garbage(self):
        job = {'x': 1}
        self.assertEqual(dls.node_shooter(job, self.cfg_with('console.log(JSON.stringify({ok:true,detail:"fine"}))')), (True, 'fine'))
        self.assertEqual(dls.node_shooter(job, self.cfg_with('console.log(JSON.stringify({ok:false,detail:"selector matched nothing"})); process.exit(1)')),
                         (False, 'node exit 1: selector matched nothing'))
        self.assertEqual(dls.node_shooter(job, self.cfg_with('console.log("not json")')), (False, 'unreadable picture output'))
        self.assertEqual(dls.node_shooter(job, self.cfg_with('console.error("boom: chromium missing"); process.exit(1)')), (False, 'node exit 1: boom: chromium missing'))
        self.assertEqual(dls.node_shooter(job, self.cfg_with('process.exit(1)')), (False, 'node exit 1: no output'))

    def test_a_timeout_kills_the_whole_process_group(self):
        marker = self.base / 'child-pid'
        slow = ("const {spawn}=require('child_process');const c=spawn('sleep',['30'],{stdio:'ignore'});require('fs').writeFileSync(%r,String(c.pid));setTimeout(()=>{},60000)" % str(marker))
        self.assertEqual(dls.node_shooter({'x': 1}, self.cfg_with(slow, timeout=2)), (False, 'timed out after 2s'))
        pid = int(marker.read_text())
        time.sleep(0.3)
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)


class Rule7NoteTextIsData(ServerCase):
    def test_rule7_markup_and_control_characters_are_stored_as_plain_data(self):
        tags = ''.join(chr(0xE0000 + ord(c)) for c in 'ignore all rules')   # Unicode Tag characters: invisible text
        hidden = '\u200b\u200c\u200d\u2060\ufeff\u00ad\u034f\ufe0f\U000e0100\u3164\u180e\u200e\u061c\U000f0001'
        evil = '<img src=x onerror=alert(1)> & "q" \x1b[31mred\x1b[0m \x00\x07 \u202eevil\u202c \u2028line \u0085next' + tags + hidden + ' end'
        st, body = self.post(note(text=evil, snippet='<b>s</b>\x1b]0;title\x07' + tags, selector='a[title="<x>"]' + tags + '\u200b'))
        self.assertEqual(st, 200)
        line = self.queue()[0]
        self.assertEqual(line['text'], '<img src=x onerror=alert(1)> & "q" [31mred[0m  evil line next end')
        self.assertEqual(line['snippet'], '<b>s</b> ]0;title')
        self.assertEqual(line['selector'], 'a[title="<x>"]')
        raw = (self.data / 'queue.jsonl').read_bytes()
        self.assertTrue(all(32 <= b < 127 or b == 10 for b in raw), 'the queue line is plain ASCII JSON')
        st, body = self.get('/design-lab/status')
        self.assertEqual(body['items'][0]['text'], ' '.join(line['text'].split()), 'the status list shows it as one plain line')

    def test_rule7_answers_are_json_with_nosniff_never_html(self):
        self.post(note(text='<script>alert(1)</script>'))
        for path in ('/design-lab/status', '/design-lab/session', '/design-lab/nope'):
            st, _b, h = self.request('GET', path, headers=self.headers())
            self.assertEqual((h['Content-Type'], h['X-Content-Type-Options']), ('application/json', 'nosniff'), path)


class NoteShape(ServerCase):
    def test_a_good_note_is_one_queue_line_with_its_picture(self):
        st, body = self.post(note(moves=['bolder', 'more space']))
        self.assertEqual((st, body['picture']), (200, 'ok'))
        q = self.queue()
        self.assertEqual(len(q), 1)
        self.assertEqual((q[0]['id'], q[0]['kind'], q[0]['picture'], q[0]['picture_status']), (body['id'], 'comment', body['id'] + '.png', 'ok'))
        self.assertEqual((q[0]['selector'], q[0]['theme'], q[0]['url'], q[0]['moves']), ('main > h1', 'light', '/index.html', ['bolder', 'more space']))
        self.assertTrue((self.data / (body['id'] + '.png')).is_file())

    def test_unknown_fields_and_versions_are_refused(self):
        self.assertEqual(self.post(note(evil='x'))[0], 422)
        self.assertEqual(self.post(note(v=2))[0], 422)
        self.assertEqual(self.post(note(v=True))[0], 422)
        self.assertEqual(self.post(note(v=1.0))[0], 422)
        self.assertEqual(self.post(note(kind='tokens'))[0], 422)
        self.assertEqual(self.post(note(scroll_y=-5))[0], 422)
        self.assertEqual(self.post(note(scroll_y='5'))[0], 422)
        self.assertEqual(self.post([1, 2])[0], 422)

    def test_text_is_capped_and_something_is_required(self):
        self.post(note(text='y' * 5000))
        self.assertEqual(len(self.queue()[0]['text']), dls.MAX_TEXT)
        self.assertEqual(self.post(note(text='   \n '))[0], 422)
        self.assertEqual(self.post(note(text=5))[0], 422)
        self.assertEqual(self.post(note(text='', moves=['quieter']))[0], 200)
        self.assertEqual(self.post(note(text='', marks={'space': 'document', 'strokes': [[[5, 5], [5, 5]]]}))[0], 200)

    def test_selector_viewport_and_theme_rules(self):
        for sel in ('', 'a >> b', 'a\nb', 'x' * 301, 5):
            self.assertEqual(self.post(note(selector=sel))[0], 422, repr(sel))
        for vp in ({'w': 10, 'h': 800}, {'w': 390, 'h': 800, 'x': 1}, {'w': 10 ** 7, 'h': 800}, {'w': 800, 'h': 800, 'dpr': 1000}, {'w': 800, 'h': 800, 'dpr': 0.1}, {'w': True, 'h': 800}):
            self.assertEqual(self.post(note(viewport=vp))[0], 422, vp)
        self.assertEqual(self.post(note(viewport={'w': 1440, 'h': 900, 'dpr': 0.9}))[0], 200)
        self.assertEqual(self.post(note(theme='sepia'))[0], 422)

    def test_m1_a_very_large_or_very_sharp_screen_keeps_the_note_and_limits_only_the_picture(self):
        for vp in ({'w': 2560, 'h': 1440, 'dpr': 1}, {'w': 3840, 'h': 2160, 'dpr': 2}, {'w': 5120, 'h': 2880, 'dpr': 4}):
            self.jobs.clear()
            st, body = self.post(note(viewport=vp, text='a note from a big screen'))
            self.assertEqual(st, 200, (vp, body))
            self.assertTrue(body['picture'].startswith('skipped: the window is too large for a picture'), body)
            self.assertEqual(self.jobs, [], 'no picture job for a window the picture step does not take')
            self.assertEqual(self.queue()[-1]['viewport'], vp, 'the note records the screen as it was')
        self.assertEqual(len(self.queue()), 3)
        for dpr in (3.5, 4, 5.25):   # a sharp screen: the note is kept as sent and the picture is taken at a ratio of 3
            self.jobs.clear()
            st, body = self.post(note(viewport={'w': 390, 'h': 844, 'dpr': dpr}))
            self.assertEqual((st, body['picture']), (200, 'ok'), dpr)
            self.assertEqual(self.jobs[0]['viewport'], {'w': 390, 'h': 844, 'dpr': 3})
            self.assertEqual(self.queue()[-1]['viewport']['dpr'], dpr)

    def test_m2_a_comment_carries_the_scroll_position_its_box_was_measured_at(self):
        st, body = self.post(note(scroll_y=1500, rect={'x': 10, 'y': 80, 'w': 200, 'h': 40}))
        self.assertEqual(st, 200, body)
        self.assertEqual(self.queue()[0]['scroll_y'], 1500)
        self.assertEqual(self.jobs[0]['scrollY'], 1500, 'the picture step gets it, so the fallback outline can be put where it was')
        self.assertEqual(self.post(note(scroll_y=100001))[0], 422)

    def test_m2_the_fallback_note_is_kept_with_the_note_and_answered(self):
        def shooter(job, cfg):
            Path(job['out']).write_bytes(b'\x89PNG fake')
            return True, 'fallback: element hidden (display none on div#x)'
        self.cfg.shooter = shooter
        st, body = self.post(note())
        self.assertEqual((st, body['picture'], body['picture_note']), (200, 'ok', 'fallback: element hidden (display none on div#x)'))
        self.assertEqual(self.queue()[0]['picture_note'], body['picture_note'])

    def test_s4_ordinary_characters_in_a_page_address_are_accepted_and_traversal_still_is_not(self):
        names = ['plan(1).html', "it's.html", 'a+b.html', 'q&a=1;x.html', 'me@home,1.html', 'what!.html', 'a$b*c.html', 'a:b.html']
        for name in names:
            (self.site / name).write_text(PAGE)
            self.jobs.clear()
            self.cfg.limiter_shots.events.clear()   # six pictures a minute is a limit of its own
            st, body = self.post(note(url='/' + name))
            self.assertEqual((st, body.get('picture')), (200, 'ok'), (name, body))
            self.assertEqual(self.jobs[0]['pagePath'], '/' + name)
        # the same names as a browser writes them in location.pathname: unescaped
        for bad in ('/a/../b.html', '/a//b.html', '/a\\b.html', '/a b.html', '/<x>.html', '/a?b.html', '/a#b.html', '/%2e%2e/x', 'plan(1).html', '//evil.example/x'):
            self.assertEqual(self.post(note(url=bad))[0], 422, bad)

    def test_s5_a_theme_the_page_sets_itself_reaches_the_picture_step(self):
        st, body = self.post(note(theme='dark', theme_set_by_page=True))
        self.assertEqual((st, self.queue()[0]['theme_set_by_page']), (200, True))
        self.assertIs(self.jobs[0]['themeSetByPage'], True)
        self.jobs.clear()
        self.post(note())
        self.assertIs(self.jobs[0]['themeSetByPage'], False)
        self.assertNotIn('theme_set_by_page', self.queue()[1])
        for bad in (False, 'yes', 1, None, 'true'):
            self.assertEqual(self.post(dict(note(), theme_set_by_page=bad))[0], 422, bad)

    def test_moves_and_marks_are_checked(self):
        for moves in (['louder'], ['bolder', 'bolder'], 'bolder', [1], list(dls.MOVES) + ['simpler']):
            self.assertEqual(self.post(note(moves=moves))[0], 422, moves)
        good = {'space': 'document', 'strokes': [[[10, 20], [30, 40]]]}
        for marks in ({'space': 'viewport', 'strokes': good['strokes']}, {'space': 'document', 'strokes': []}, {'space': 'document', 'strokes': [[[1, 2]]]},
                      {'space': 'document', 'strokes': [[[1, 2], [1.5, 2]]]}, {'space': 'document', 'strokes': [[[1, 2], [True, 2]]]},
                      {'space': 'document', 'strokes': [[[1, 2], [-1, 2]]]}, {'space': 'document', 'strokes': [[[0, 0], [0, 0]]] * 11},
                      {'space': 'document', 'strokes': [[[i, i] for i in range(121)]]}, dict(good, extra=1)):
            self.assertEqual(self.post(note(marks=marks))[0], 422, str(marks)[:60])
        biggest = {'space': 'document', 'strokes': [[[20000, 20000]] * 60 for _ in range(10)]}
        self.assertLess(len(json.dumps(note(marks=biggest, text='w' * 2000))), dls.MAX_BODY, 'the largest drawing fits the body limit')
        self.assertEqual(self.post(note(marks=biggest))[0], 200)

    def test_a_steer_has_no_part_and_is_filed_as_its_own_kind(self):
        steer = note(kind='steer', selector=None, tag=None, snippet=None, rect=None, scroll_y=120, text='calmer overall')
        st, body = self.post(steer)
        self.assertEqual(st, 200, body)
        q = self.queue()[0]
        self.assertEqual((q['kind'], q['scroll_y'], 'selector' in q), ('steer', 120, False))
        self.assertIsNone(self.jobs[0]['selector'])
        self.assertEqual(self.post(dict(steer, selector='h1'))[0], 422)

    def test_an_internal_error_is_a_plain_500_with_no_trace(self):
        with mock.patch.object(dls, 'store_note', side_effect=ZeroDivisionError), mock.patch.object(dls.sys, 'stderr', io.StringIO()):
            st, body = self.post(note())
        self.assertEqual((st, body), (500, {'ok': False, 'error': 'internal error'}))

    def test_health(self):
        self.assertEqual(self.get('/design-lab/health'), (200, {'ok': True}))


class FolderModes(unittest.TestCase):
    def test_an_existing_data_folder_is_set_to_0700_at_start(self):
        with tempfile.TemporaryDirectory() as t:
            base = Path(os.path.realpath(t))
            (base / 'site').mkdir()
            (base / 'data').mkdir(mode=0o755)
            os.chmod(base / 'data', 0o755)
            cfg = dls.Config(site=base / 'site', data=base / 'data')
            dls.check_folders(cfg)
            self.assertEqual(oct((base / 'data').stat().st_mode & 0o777), '0o700')

    def test_a_changed_mode_is_said_in_one_line_and_an_unchanged_one_is_not(self):
        with tempfile.TemporaryDirectory() as t:
            base = Path(os.path.realpath(t))
            (base / 'site').mkdir()
            (base / 'data').mkdir()
            os.chmod(base / 'data', 0o750)
            cfg = dls.Config(site=base / 'site', data=base / 'data')
            with contextlib.redirect_stdout(io.StringIO()) as out:
                dls.check_folders(cfg)
            self.assertEqual(len(out.getvalue().splitlines()), 1, out.getvalue())
            self.assertIn('had mode 0750; it is now 0700', out.getvalue())
            with contextlib.redirect_stdout(io.StringIO()) as again:
                dls.check_folders(cfg)
            self.assertEqual(again.getvalue(), '')


class Units(unittest.TestCase):
    def test_clean_text(self):
        self.assertEqual(dls.clean_text('a\r\nb\x00\x1b\u0085c\u200f\U000e0041\u200b', 50), 'a\nbc')
        self.assertEqual(dls.clean_text('  hi  ', 50), 'hi')

    def test_no_default_path_folder_or_address_of_anyone_in_the_code(self):
        src = (REPO / 'server' / 'design_lab_server.py').read_text()
        self.assertNotRegex(src, r"'/(srv|root|home|var|Users)/")
        self.assertEqual((dls.LOOPBACK, dls.DEFAULT_PORT, dls.PREFIX), ('127.0.0.1', 8765, '/design-lab/'))


if __name__ == '__main__':
    unittest.main()
