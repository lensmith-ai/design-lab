"""Shared test helpers: a Design Lab server on a free loopback port, with temporary site and data folders."""
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / 'server'))
sys.path.insert(0, str(REPO / 'brief'))
import design_lab_server as dls  # noqa: E402

NODE = shutil.which('node')
PAGE = '<!doctype html><meta charset=utf-8><title>t</title><h1>Hello</h1><p class="lede">Words</p>'


def playwright_found() -> bool:
    """True when Node.js can load Playwright from this repository's node_modules or from NODE_PATH."""
    if not NODE:
        return False
    r = subprocess.run([NODE, '-e', "require('playwright')"], cwd=str(REPO), capture_output=True, text=True, timeout=60)
    return r.returncode == 0


_SANDBOX_PROBE = None


def chromium_problem():
    """None when Playwright's Chromium starts (with its sandbox, unless we are root, where it cannot), else why not.
    It really tries one launch, once, and remembers the answer; it does not guess from the operating system."""
    global _SANDBOX_PROBE
    if _SANDBOX_PROBE is None:
        sandbox = 'false' if os.geteuid() == 0 else 'true'
        js = ("const {chromium}=require('playwright');"
              "chromium.launch({chromiumSandbox:%s}).then(b=>b.close()).then(()=>process.exit(0),"
              "e=>{console.error(String(e&&e.message||e));process.exit(1)})" % sandbox)
        try:
            r = subprocess.run([NODE, '-e', js], cwd=str(REPO), capture_output=True, text=True, timeout=90)
            rc, err = r.returncode, ' '.join((r.stderr or '').split())
        except subprocess.TimeoutExpired:
            rc, err = 1, 'the launch took more than 90 seconds'
        if rc == 0:
            _SANDBOX_PROBE = ''
        elif re.search('sandbox', err, re.I):
            _SANDBOX_PROBE = "Chromium's sandbox cannot start here (see the README section \"If the browser sandbox cannot start\")"
        else:
            _SANDBOX_PROBE = 'Chromium cannot start here: ' + err[:160]
    return _SANDBOX_PROBE or None


def note(**over) -> dict:
    body = {'v': 1, 'kind': 'comment', 'url': '/index.html', 'viewport': {'w': 390, 'h': 844, 'dpr': 3}, 'theme': 'light',
            'selector': 'main > h1', 'text': 'Make this bigger', 'tag': 'h1', 'snippet': 'Hello', 'rect': {'x': 1, 'y': 2, 'w': 3, 'h': 4}}
    body.update(over)
    return {k: v for k, v in body.items() if v is not None}


class ServerCase(unittest.TestCase):
    """A server in a thread. self.site holds index.html; self.data is the data folder; pictures come from a fake shooter."""
    shooter_ok = True

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(os.path.realpath(self.tmp.name))
        self.site = self.base / 'site'
        self.site.mkdir()
        (self.site / 'index.html').write_text(PAGE)
        self.data = self.base / 'data'
        self.jobs = []

        def fake(job, cfg):
            self.jobs.append(job)
            if os.path.dirname(os.path.abspath(job['out'])) != str(self.data):
                return False, 'fake shooter: out is outside the data folder, nothing written'   # harmless even against a broken server
            Path(job['out']).write_bytes(b'\x89PNG fake')
            return True, 'fake'
        self.cfg = dls.Config(site=self.site, data=self.data, port=0, shooter=fake, log=False)
        dls.check_folders(self.cfg)
        self.srv = dls.make_server(self.cfg)
        self.port = self.srv.server_address[1]
        self.origin = 'http://127.0.0.1:%d' % self.port
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def headers(self, extra=None, api=True, token=True, origin=True):
        h = {'Host': '127.0.0.1:%d' % self.port}
        if api:
            h['X-Design-Lab'] = '1'
        if token:
            h['X-Design-Lab-Token'] = self.cfg.token
        if origin:
            h['Origin'] = self.origin
        h.update(extra or {})
        return {k: v for k, v in h.items() if v is not None}

    def request(self, method, path, body=None, headers=None, raw=None):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=20)
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        c.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        for k, v in (headers or {}).items():
            c.putheader(k, v)
        if data is not None:
            c.putheader('Content-Length', str(len(data)))
        c.endheaders(data)
        r = c.getresponse()
        payload = r.read()
        out = (r.status, payload, dict(r.getheaders()))
        c.close()
        return out

    def post(self, body, extra=None, path='/design-lab/note', raw=None, **kw):
        h = self.headers(dict({'Content-Type': 'application/json'}, **(extra or {})), **kw)
        st, payload, _h = self.request('POST', path, body, h, raw=raw)
        return st, (json.loads(payload) if payload.startswith(b'{') else payload)

    def get(self, path, extra=None, **kw):
        st, payload, h = self.request('GET', path, None, self.headers(extra, **kw))
        return st, (json.loads(payload) if payload.startswith(b'{') else payload)

    def queue(self):
        p = self.data / 'queue.jsonl'
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []

    def files_outside(self):
        """Every file under the temporary folder that is not in site/ or data/."""
        return sorted(str(p.relative_to(self.base)) for p in self.base.rglob('*')
                      if p.is_file() and p.relative_to(self.base).parts[0] not in ('site', 'data'))
