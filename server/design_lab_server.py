#!/usr/bin/env python3
"""Design Lab server: serves one folder of your pages and files the notes you leave on them. Python standard library only.

    python3 server/design_lab_server.py --site <folder of your pages> --data <folder for the notes>

Then open http://127.0.0.1:8765/?lab=1 (any page of the folder, with ?lab=1 added to its address).

One process, one address:
  GET  /<path>                    a file from the --site folder, read only
  GET  /design-lab/panel/<file>   the panel's five files (the panel/ folder beside this one)
  GET  /design-lab/session        the secret for this run, for pages this server serves
  GET  /design-lab/status         what became of each note, newest first (read only)
  GET  /design-lab/health         {"ok": true}
  POST /design-lab/note           one note: a part of the page (kind "comment") or the whole page (kind "steer")

The rules, each with tests in tests/test_server.py (the tests name them rule 1 to rule 7):
  1. It listens on 127.0.0.1 only. --i-run-my-own-login-in-front (with --public-origin) lets a front server that asks for a
     login reach it from another address; listening on any address but 127.0.0.1 also needs
     --i-accept-direct-access-to-this-port, because the port itself then skips that login.
  2. The same process serves your pages and the API on one origin, so no other server is needed.
  3. At start it makes a secret of 32 random bytes. It is kept in memory only (never in the queue, a file or a log line) and is
     handed out only by /design-lab/session, to a request whose Host is this server, whose Origin (when sent) is this server,
     whose Sec-Fetch-Site (when sent) is same-origin, and which carries X-Design-Lab: 1 (a custom header, so another website
     cannot send it without a CORS preflight, which is refused). Every note and every status read must carry the secret in
     X-Design-Lab-Token, compared with hmac.compare_digest. A note must also carry this server's Origin. The Host header is
     checked on every request, so a DNS-rebinding page is refused.
  4. It writes only inside the --data folder: queue.jsonl and pictures named <id>.png. Every name is made here (time and
     random digits); nothing in a request becomes a file name or a path. The data folder is set to mode 0700 at start.
  5. A note body is JSON, at most 32 KB, with Content-Length. At most 30 notes and 240 reads a minute, 6 pictures a minute,
     64 open connections, 20 seconds to send one request, a queue of at most 8 MB. Unknown routes are 404, other methods 405.
  6. The picture step loads only the page's own files from the --site folder. An address that is not an HTML file in the
     folder is refused before any browser starts; shoot.mjs aborts every request to another address. The page's own
     scripts run in that browser, with Chromium's sandbox on unless --picture-without-browser-sandbox is given. Without
     Node.js or Playwright the note is kept without a picture.
  7. Note text is data: the characters in lab_text.py are removed, length is capped, and nothing here renders HTML.
"""
import argparse
import hmac
import json
import os
import re
import secrets
import shutil
import signal
import socket
import stat
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lab_status  # noqa: E402  (read-only status of each note)
import lab_text  # noqa: E402  (the one cleaning rule)

PANEL_DIR = HERE.parent / 'panel'
PANEL_FILES = ('lab-loader.js', 'lab-core.js', 'lab-ext.js', 'lab.js', 'lab.css')
SHOOT = HERE / 'shoot.mjs'
PREFIX = '/design-lab/'
LOOPBACK = '127.0.0.1'
RISK_FLAG = '--i-run-my-own-login-in-front'
EXPOSE_FLAG = '--i-accept-direct-access-to-this-port'
NO_SANDBOX_FLAG = '--picture-without-browser-sandbox'
DEFAULT_PORT = 8765
TOKEN_BYTES = 32
MAX_BODY = 32 * 1024
MAX_TEXT = 2000
FILE_CAP = 2000
MAX_QUEUE = 8 * 1024 * 1024
MAX_PICTURE = 6 * 1024 * 1024
MAX_VW, MAX_VH, MAX_DPR = 2000, 3000, 3   # what the PICTURE takes: a 2000 x 3000 viewport at 3x is already a 54 MP bitmap
NOTE_VW, NOTE_VH, NOTE_DPR = 100000, 100000, 100   # what the NOTE takes: any real screen; only nonsense is refused
NOT_INSTALLED = ('Node.js is not installed', 'Playwright is not installed')
# A browser that cannot start its sandbox is a set-up matter, like a missing Node.js, not a failed picture. shoot.mjs says it this way,
# and the README has a section of exactly this name.
SANDBOX_REASON = 'the browser sandbox could not start, see README "If the browser sandbox cannot start"'

URL_PATH = re.compile(r"/[A-Za-z0-9._~/%+()@,!'&=:;$*-]{0,300}")   # what location.pathname holds: browsers leave these unescaped
REDIRECT_QUERY = re.compile(r"[A-Za-z0-9._~/%+()@,!'&=:;$*?-]{1,300}")
SELECTOR = re.compile(r'[^\x00-\x1f\x7f]{1,300}')
PUBLIC_ORIGIN = re.compile(r'(https?)://([A-Za-z0-9.-]{1,253})(?::([0-9]{1,5}))?')
THEMES = ('dark', 'light')
MOVES = ('bolder', 'quieter', 'more space', 'simpler', 'bigger on phone')   # panel/lab-core.js MOVES says the same
MARK_STROKES, MARK_POINTS, MARK_TOTAL, MARK_COORD = 10, 120, 600, 20000      # a drawing is vector strokes, never an image
KINDS = ('comment', 'steer')
TYPES = {'.html': 'text/html; charset=utf-8', '.htm': 'text/html; charset=utf-8', '.css': 'text/css; charset=utf-8',
         '.js': 'text/javascript; charset=utf-8', '.mjs': 'text/javascript; charset=utf-8', '.json': 'application/json',
         '.svg': 'image/svg+xml', '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.gif': 'image/gif',
         '.webp': 'image/webp', '.avif': 'image/avif', '.ico': 'image/x-icon', '.woff': 'font/woff', '.woff2': 'font/woff2',
         '.ttf': 'font/ttf', '.otf': 'font/otf', '.txt': 'text/plain; charset=utf-8', '.mp4': 'video/mp4', '.webm': 'video/webm',
         '.pdf': 'application/pdf', '.xml': 'application/xml', '.map': 'application/json'}


class Refusal(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


def utc_stamp(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).strftime('%Y%m%dT%H%M%SZ')


def clean_text(s: str, limit: int) -> str:
    """A note's words: lab_text.clean_block (newlines and tabs kept, invisible and control characters removed)."""
    return lab_text.clean_block(s, limit)


def is_v1(v) -> bool:
    return type(v) is int and v == 1


def num(v, lo, hi, what):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or not lo <= v <= hi:
        raise Refusal(422, '%s out of range' % what)
    return round(float(v), 3)


def check_url(v) -> str:
    """The page's own path (location.pathname). A plain path: no scheme, no host, no '..', no '//'."""
    if not isinstance(v, str) or not URL_PATH.fullmatch(v) or '//' in v:
        raise Refusal(422, 'url is not a plain path')
    try:
        decoded = unquote(v, errors='strict')
    except UnicodeDecodeError:
        raise Refusal(422, 'url is not a plain path')
    if any(seg in ('.', '..') for seg in decoded.split('/')) or '\\' in decoded or '\x00' in decoded or '//' in decoded:
        raise Refusal(422, 'url is not a plain path')
    return v


def check_viewport(v) -> dict:
    if not isinstance(v, dict) or set(v) - {'w', 'h', 'dpr'} or not {'w', 'h'} <= set(v):
        raise Refusal(422, 'viewport shape')
    return {'w': int(num(v['w'], 200, NOTE_VW, 'viewport w')), 'h': int(num(v['h'], 120, NOTE_VH, 'viewport h')),
            'dpr': num(v.get('dpr', 1), 0.25, NOTE_DPR, 'viewport dpr')}


def check_moves(v) -> list:
    if not isinstance(v, list) or len(v) > len(MOVES) or any(not isinstance(m, str) or m not in MOVES for m in v) or len(set(v)) != len(v):
        raise Refusal(422, 'moves must be a list of the named moves: ' + ', '.join(MOVES))
    return list(v)


def check_marks(v) -> dict:
    """Drawn marks as vector strokes in document pixels: {'space': 'document', 'strokes': [[[x, y], ...], ...]}."""
    if not isinstance(v, dict) or set(v) != {'space', 'strokes'} or v.get('space') != 'document' or not isinstance(v['strokes'], list):
        raise Refusal(422, 'marks shape')
    strokes, total = v['strokes'], 0
    if not 1 <= len(strokes) <= MARK_STROKES:
        raise Refusal(422, 'marks: 1 to %d strokes' % MARK_STROKES)
    out = []
    for s in strokes:
        if not isinstance(s, list) or not 2 <= len(s) <= MARK_POINTS:
            raise Refusal(422, 'marks: each stroke has 2 to %d points' % MARK_POINTS)
        pts = []
        for p in s:
            if not isinstance(p, list) or len(p) != 2 or any(isinstance(c, bool) or not isinstance(c, int) or not 0 <= c <= MARK_COORD for c in p):
                raise Refusal(422, 'marks: a point is two whole numbers from 0 to %d' % MARK_COORD)
            pts.append([p[0], p[1]])
        total += len(pts)
        out.append(pts)
    if total > MARK_TOTAL:
        raise Refusal(422, 'marks: at most %d points in all' % MARK_TOTAL)
    return {'space': 'document', 'strokes': out}


def check_note(body) -> dict:
    """kind 'comment' (one part of the page: selector, tag, snippet, rect) or kind 'steer' (the whole page). Unknown fields are refused."""
    kind = body.get('kind') if isinstance(body, dict) else None
    if kind not in KINDS:
        raise Refusal(422, 'note shape')
    allowed = {'v', 'kind', 'url', 'viewport', 'theme', 'theme_set_by_page', 'text', 'moves', 'marks'}
    allowed |= {'selector', 'tag', 'snippet', 'rect', 'scroll_y'} if kind == 'comment' else {'scroll_y'}
    if set(body) - allowed or not is_v1(body.get('v')):
        raise Refusal(422, 'note shape')
    if body.get('theme') not in THEMES:
        raise Refusal(422, 'theme must be dark or light')
    out = {'kind': kind, 'url': check_url(body.get('url')), 'viewport': check_viewport(body.get('viewport')), 'theme': body['theme']}
    if 'theme_set_by_page' in body:
        if body['theme_set_by_page'] is not True:
            raise Refusal(422, 'theme_set_by_page is true or left out')
        out['theme_set_by_page'] = True
    text = body.get('text', '')
    if not isinstance(text, str):
        raise Refusal(422, 'text must be text')
    out['text'] = clean_text(text, MAX_TEXT)
    if body.get('moves') is not None:
        moves = check_moves(body['moves'])
        if moves:
            out['moves'] = moves
    if body.get('marks') is not None:
        out['marks'] = check_marks(body['marks'])
    if not out['text'] and not out.get('moves') and not out.get('marks'):
        raise Refusal(422, 'text is empty: write a few words, pick a named move or draw a mark')
    if kind == 'comment':
        sel = body.get('selector')
        if not isinstance(sel, str) or not SELECTOR.fullmatch(sel) or '>>' in sel:
            raise Refusal(422, 'selector refused')
        out['selector'] = lab_text.clean_line(sel, 300)
        if not out['selector']:
            raise Refusal(422, 'selector refused')
        tag = body.get('tag', '')
        if not isinstance(tag, str) or not re.fullmatch(r'[a-z][a-z0-9-]{0,30}', tag or 'x'):
            raise Refusal(422, 'tag refused')
        out['tag'] = tag
        snippet = body.get('snippet', '')
        if not isinstance(snippet, str):
            raise Refusal(422, 'snippet must be text')
        out['snippet'] = lab_text.clean_line(snippet, 120)
        rect = body.get('rect')
        if rect is not None:
            if not isinstance(rect, dict) or set(rect) != {'x', 'y', 'w', 'h'}:
                raise Refusal(422, 'rect shape')
            out['rect'] = {k: int(num(rect[k], -100000, 100000, 'rect ' + k)) for k in ('x', 'y', 'w', 'h')}
    if body.get('scroll_y') is not None:   # where the page was scrolled to: a comment's rect is measured there
        out['scroll_y'] = int(num(body['scroll_y'], 0, 100000, 'scroll_y'))
    return out


class Limiter:
    """Sliding window: at most `limit` events per `window` seconds."""

    def __init__(self, limit: int, window: float, clock=time.monotonic):
        self.limit, self.window, self.clock = limit, window, clock
        self.events, self.lock = deque(), threading.Lock()

    def allow(self) -> bool:
        now = self.clock()
        with self.lock:
            while self.events and now - self.events[0] > self.window:
                self.events.popleft()
            if len(self.events) >= self.limit:
                return False
            self.events.append(now)
            return True


def resolve_static(base: Path, url_path: str):
    """A URL path -> a regular file inside base, or None. A folder serves its index.html. No '..', no hidden names (a part
    starting with '.'), no backslash or NUL, and no symlink that leaves the folder or leads to a hidden name inside it."""
    try:
        p = unquote(url_path, errors='strict')
    except UnicodeDecodeError:
        return None
    if not p.startswith('/') or '\x00' in p or '\\' in p or '//' in p:
        return None
    parts = [s for s in p.split('/') if s]
    if any(s.startswith('.') for s in parts):
        return None
    root = os.path.realpath(base)
    f = os.path.join(root, *parts) if parts else root
    try:
        if os.path.isdir(f):
            f = os.path.join(f, 'index.html')
        real = os.path.realpath(f)
    except (OSError, ValueError):
        return None
    if not real.startswith(root + os.sep) or not os.path.isfile(real):
        return None
    if any(s.startswith('.') for s in os.path.relpath(real, root).split(os.sep)):
        return None   # a symlink to a hidden name inside the folder is as hidden as the name itself
    return Path(real)


def descendants(pid: int) -> list:
    """Every process whose chain of parents reaches pid, read from /proc (Linux). [] where /proc is missing."""
    kids = {}
    try:
        names = os.listdir('/proc')
    except OSError:
        return []
    for d in names:
        if not d.isdigit():
            continue
        try:
            with open('/proc/%s/stat' % d, 'rb') as f:
                st = f.read().decode('latin-1')
            kids.setdefault(int(st[st.rindex(')') + 2:].split()[1]), []).append(int(d))
        except (OSError, ValueError, IndexError):
            continue
    out, todo = [], [pid]
    while todo:
        for c in kids.get(todo.pop(), []):
            if c not in out:
                out.append(c)
                todo.append(c)
    return out


def kill_tree(pid: int):
    """Stop pid, its process group and every descendant, including one that started its own session (Chromium does)."""
    tree = descendants(pid)
    for p in [pid] + tree:
        try:
            os.kill(p, signal.SIGKILL)
        except OSError:
            pass
    for p in [pid] + tree:
        try:
            os.killpg(p, signal.SIGKILL)
        except OSError:
            pass


def node_shooter(job: dict, cfg: 'Config') -> tuple:
    """The picture: one short Chromium run (Playwright through Node.js) on the page's own file. -> (ok, detail)."""
    node = shutil.which(cfg.node)
    if not node:
        return False, 'Node.js is not installed'
    cmd = [node, str(cfg.shoot), json.dumps(job)]
    if shutil.which('nice'):
        cmd = ['nice', '-n', '10'] + cmd
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True,
                             start_new_session=True)
    except OSError as e:
        return False, 'could not start node: %s' % e
    try:
        out, err = p.communicate(timeout=cfg.shot_timeout)
    except subprocess.TimeoutExpired:
        kill_tree(p.pid)   # node, its group, and Chromium, which Playwright starts in a session of its own
        p.communicate()
        return False, 'timed out after %ds' % cfg.shot_timeout
    lines = [x for x in out.splitlines() if x.strip()]
    res = None
    if lines:
        try:
            res = json.loads(lines[-1])
        except ValueError:
            res = None
    if not isinstance(res, dict):
        res = None
    if p.returncode != 0 or not lines:
        why = str(res.get('detail', '')).strip() if res else ''
        if not why:
            why = (err or '').strip()[-200:] or (lines[-1][-200:] if lines else '') or 'no output'
        return False, ('node exit %d: %s' % (p.returncode, why)).replace('\n', ' ')[:240]
    if res is None:
        return False, 'unreadable picture output'
    return bool(res.get('ok')), str(res.get('detail', ''))[:200]


@dataclass
class Config:
    site: Path
    data: Path
    host: str = LOOPBACK
    port: int = DEFAULT_PORT
    risk_accepted: bool = False          # --i-run-my-own-login-in-front
    expose_accepted: bool = False        # --i-accept-direct-access-to-this-port
    public_origin: str = ''              # only with risk_accepted: the address a front server shows the browser
    picture_sandbox: bool = True         # False only with --picture-without-browser-sandbox
    token: str = field(default_factory=lambda: secrets.token_hex(TOKEN_BYTES))
    panel: Path = PANEL_DIR
    shoot: Path = SHOOT
    node: str = 'node'
    shooter: object = None               # callable(job, cfg) -> (ok, detail); None = node_shooter
    shot_timeout: int = 60
    log: bool = True
    rate_notes: tuple = (30, 60.0)       # 30 notes a minute
    rate_reads: tuple = (240, 60.0)      # 240 session and status reads a minute
    rate_shots: tuple = (6, 60.0)        # 6 pictures a minute
    max_connections: int = 64
    request_deadline: float = 20.0       # seconds to send the request line, the headers and the body
    max_queue: int = MAX_QUEUE
    file_cap: int = FILE_CAP
    clock: object = time.time
    allowed_hosts: frozenset = frozenset()
    allowed_origins: frozenset = frozenset()
    origin: str = ''
    picture_origin: str = ''
    limiter_notes: Limiter = field(init=False)
    limiter_reads: Limiter = field(init=False)
    limiter_shots: Limiter = field(init=False)
    shot_lock: threading.Lock = field(default_factory=threading.Lock)
    write_lock: threading.Lock = field(default_factory=threading.Lock)
    pictures_reserved: int = 0           # picture slots promised to notes still being filed (changed only under write_lock)

    def __post_init__(self):
        self.site, self.data = Path(os.path.realpath(self.site)), Path(os.path.abspath(self.data))
        self.limiter_notes = Limiter(*self.rate_notes)
        self.limiter_reads = Limiter(*self.rate_reads)
        self.limiter_shots = Limiter(*self.rate_shots)

    def bind_to(self, port: int):
        """Called once the port is known: the Host and Origin values this server answers to."""
        self.port = port
        names = {self.host} | ({'localhost'} if self.host == LOOPBACK else set())
        hosts = {'%s:%d' % (n, port) for n in names}
        origins = {'http://%s:%d' % (n, port) for n in names}
        if self.public_origin:
            u = urlsplit(self.public_origin)
            hosts.add(u.netloc.lower())
            origins.add('%s://%s' % (u.scheme, u.netloc.lower()))
        self.allowed_hosts, self.allowed_origins = frozenset(hosts), frozenset(origins)
        self.origin = 'http://%s:%d' % (self.host, port)
        self.picture_origin = 'http://%s:%d' % (LOOPBACK, port)   # the picture is read from disk; it only needs a name


def check_bind(cfg: Config):
    """Rule 1: loopback only; a front login needs RISK_FLAG and --public-origin; any other address also needs EXPOSE_FLAG."""
    if cfg.expose_accepted and not cfg.risk_accepted:
        raise Refusal(2, 'REFUSED: %s only goes with %s.' % (EXPOSE_FLAG, RISK_FLAG))
    if cfg.host != LOOPBACK and not cfg.risk_accepted:
        raise Refusal(2, 'REFUSED: Design Lab listens on %s only. To use it from another device, run your own login in front of it '
                      'and add %s with --public-origin.' % (LOOPBACK, RISK_FLAG))
    if cfg.host != LOOPBACK and not cfg.expose_accepted:
        raise Refusal(2, 'REFUSED: with %s, keep --host %s and let your front server reach it there. Listening on %s lets anyone '
                      'who reaches the port skip your login; add %s only if a firewall stops that.' % (RISK_FLAG, LOOPBACK, cfg.host, EXPOSE_FLAG))
    if cfg.risk_accepted and not cfg.public_origin:
        raise Refusal(2, 'REFUSED: %s needs --public-origin, the https address your front server shows the browser.' % RISK_FLAG)
    if cfg.public_origin:
        if not cfg.risk_accepted:
            raise Refusal(2, 'REFUSED: --public-origin needs %s.' % RISK_FLAG)
        m = PUBLIC_ORIGIN.fullmatch(cfg.public_origin)
        if not m or (m.group(3) is not None and not 1 <= int(m.group(3)) <= 65535):
            raise Refusal(2, 'REFUSED: --public-origin is scheme://name[:port] with a port from 1 to 65535, nothing else.')
        if m.group(1) == 'http' and m.group(2).lower() not in ('localhost', LOOPBACK):
            raise Refusal(2, 'REFUSED: --public-origin must be https: over http the secret crosses the network in clear.')


def check_folders(cfg: Config):
    """The site folder exists; the data folder is a real folder (made if missing, set to 0700) and is not inside the site folder,
    or the other way round (the site folder is served without the secret)."""
    if not cfg.site.is_dir():
        raise Refusal(2, 'REFUSED: --site %s is not a folder' % cfg.site)
    if cfg.data.is_symlink():
        raise Refusal(2, 'REFUSED: --data %s is a symlink; name the real folder' % cfg.data)
    if not cfg.data.exists():
        if not cfg.data.parent.is_dir():
            raise Refusal(2, 'REFUSED: the folder that would hold --data (%s) does not exist' % cfg.data.parent)
        cfg.data.mkdir(mode=0o700)
    if not cfg.data.is_dir() or os.path.realpath(cfg.data) != str(cfg.data):
        raise Refusal(2, 'REFUSED: --data %s is not a real folder (a symlink in its path?); name the real folder' % cfg.data)
    s, d = str(cfg.site), str(cfg.data)
    if d == s or d.startswith(s + os.sep) or s.startswith(d + os.sep):
        raise Refusal(2, 'REFUSED: --data must be outside --site (the site folder is served to the browser)')
    mode = stat.S_IMODE(os.stat(cfg.data).st_mode)
    if mode != 0o700:
        os.chmod(cfg.data, 0o700)   # notes and pictures are for your account only
        print('Note: the data folder %s had mode %04o; it is now 0700, so only your account can read it.' % (cfg.data, mode), flush=True)


def new_id(cfg: Config) -> str:
    return '%s-%s' % (utc_stamp(cfg.clock()), secrets.token_hex(3))


def ensure_data(cfg: Config):
    """The data folder is the real folder, and the queue has room."""
    if os.path.islink(cfg.data) or not os.path.isdir(cfg.data) or os.path.realpath(cfg.data) != str(cfg.data):
        raise Refusal(500, 'the data folder is not its real path')
    try:
        size = os.lstat(cfg.data / 'queue.jsonl').st_size
    except OSError:
        size = 0
    if size >= cfg.max_queue:
        raise Refusal(507, 'the queue is full (%d MB). Move queue.jsonl, rounds.jsonl and status.jsonl from the data folder into '
                      'another folder to start a new queue.' % (cfg.max_queue // (1024 * 1024)))


def reserve_picture(cfg: Config) -> bool:
    """Call with write_lock held. The data folder holds at most cfg.file_cap entries. Counted here: what is in the folder now, the
    queue file when it does not exist yet (this note will make it), and the picture slots promised to notes still being filed.
    -> True: one picture slot is now reserved (give it back with cfg.pictures_reserved -= 1). False: only the queue fits, so the
    note is kept without a picture. Refusal 507, before anything is written, when not even the queue file fits."""
    n = len(os.listdir(cfg.data))
    queue_missing = not os.path.lexists(cfg.data / 'queue.jsonl')
    room = cfg.file_cap - n - cfg.pictures_reserved
    if queue_missing and room < 1:
        raise Refusal(507, 'the data folder is full (%d entries: the queue files, the drafts folder and one picture per note). Move the '
                      'pictures of finished notes into another folder, then send the note again.' % cfg.file_cap)
    if room - (1 if queue_missing else 0) < 1:
        return False
    cfg.pictures_reserved += 1
    return True


def append_queue(cfg: Config, entry: dict):
    line = (json.dumps(entry, sort_keys=True, ensure_ascii=True) + '\n').encode('ascii')
    fd = os.open(str(cfg.data / 'queue.jsonl'), os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
    try:
        os.write(fd, line)
    finally:
        os.close(fd)


def picture_job(cfg: Config, data: dict, out: Path):
    """Rule 6: the page must be an HTML file of the site folder. None = no picture."""
    page = resolve_static(cfg.site, data['url'])
    if page is None or page.suffix.lower() not in ('.html', '.htm'):
        return None
    return {'origin': cfg.picture_origin, 'siteRoot': str(cfg.site), 'pagePath': data['url'], 'selector': data.get('selector'),
            'viewport': dict(data['viewport'], dpr=min(data['viewport']['dpr'], MAX_DPR)), 'theme': data['theme'], 'out': str(out), 'rect': data.get('rect'),
            'marks': (data.get('marks') or {}).get('strokes'), 'scrollY': data.get('scroll_y'), 'sandbox': cfg.picture_sandbox,
            'themeSetByPage': data.get('theme_set_by_page') is True}


def take_picture(cfg: Config, data: dict, png: Path) -> tuple:
    """-> (picture status, note). A picture that fails never loses the note. Missing Node.js or Playwright is not a failure."""
    vp = data['viewport']
    if vp['w'] > MAX_VW or vp['h'] > MAX_VH:   # the note is kept as sent; only the picture is limited
        return 'skipped: the window is too large for a picture (over %d x %d pixels)' % (MAX_VW, MAX_VH), None
    job = picture_job(cfg, data, png)
    if job is None:
        return 'skipped: the page is not an HTML file in the site folder', None
    if not cfg.limiter_shots.allow():
        return 'skipped: picture rate limit', None
    if not cfg.shot_lock.acquire(timeout=20):
        return 'skipped: another picture is being taken', None
    note = None
    try:
        if os.path.lexists(png):
            return 'skipped: the picture name is taken', None
        ok, detail = (cfg.shooter or node_shooter)(job, cfg)
        missing = [m for m in NOT_INSTALLED if m in (detail or '')] if not ok else []
        good = ok and png.is_file() and not png.is_symlink() and png.stat().st_size <= MAX_PICTURE
        if missing:
            shot = 'skipped: ' + missing[0]
        elif not ok and 'the browser sandbox could not start' in (detail or ''):
            shot = 'skipped: ' + SANDBOX_REASON
        else:
            shot = 'ok' if good else 'failed: ' + ((detail or 'no reason given') if not ok else 'no usable picture file')
        if good and (detail or '').startswith('fallback:'):
            note = detail   # a viewport picture with the pressed spot outlined, not the part itself: say so, keep 'ok'
        if not good and os.path.lexists(png):
            os.unlink(png)
        if good:
            os.chmod(png, 0o600)
        return shot, note
    except Exception as e:  # a picture failure must never lose the note
        return 'failed: %s' % type(e).__name__, None
    finally:
        cfg.shot_lock.release()


def store_note(cfg: Config, data: dict) -> dict:
    with cfg.write_lock:
        ensure_data(cfg)
        reserved = reserve_picture(cfg)
        rid = new_id(cfg)
    png = cfg.data / (rid + '.png')
    try:
        if reserved:
            shot, note = take_picture(cfg, data, png)
        else:
            shot, note = 'skipped: no room for a picture in the data folder', None
        with cfg.write_lock:
            ensure_data(cfg)
            line = dict(data, v=1, id=rid, received_utc=utc_stamp(cfg.clock()), picture=(png.name if shot == 'ok' else None), picture_status=shot)
            if note:
                line['picture_note'] = note
            append_queue(cfg, line)
            if reserved:   # the picture (if any) is in the folder now, so it counts as a file and no longer as a promise
                cfg.pictures_reserved -= 1
                reserved = False
    finally:
        if reserved:
            with cfg.write_lock:
                cfg.pictures_reserved -= 1
    return {'id': rid, 'picture': shot, **({'picture_note': note} if note else {})}


def tokens_match(got: str, want: str) -> bool:
    """The secret, compared with hmac.compare_digest."""
    return hmac.compare_digest(got.encode('latin-1', 'replace'), want.encode('ascii'))


def make_handler(cfg: Config):
    class Handler(BaseHTTPRequestHandler):
        server_version = 'design-lab'
        sys_version = ''
        timeout = 15   # seconds for any one read or write on the connection

        # ---------------------------------------------------------------- one deadline for the whole request (rule 5)
        def setup(self):
            super().setup()
            self._deadline = threading.Timer(cfg.request_deadline, self._expire)
            self._deadline.daemon = True
            self._deadline.start()

        def _expire(self):
            try:
                self.connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

        def finish(self):
            self._deadline.cancel()
            try:
                super().finish()
            except OSError:
                pass

        def send_response(self, code, message=None):
            self._deadline.cancel()   # the request has been read; answering has no deadline but the per-write timeout
            super().send_response(code, message)

        def log_message(self, fmt, *args):  # one terse line: method, path, status. Never a header, a body or the secret.
            if cfg.log:
                line = ''.join(c if 32 <= ord(c) < 127 else '\\x%02x' % ord(c) if ord(c) < 256 else '?' for c in fmt % args)
                sys.stderr.write('%s design-lab %s\n' % (utc_stamp(time.time()), line))   # control characters cannot reach your terminal

        def send_bytes(self, status: int, body: bytes, ctype: str, head_only=False, extra=None):
            try:
                self.send_response(status)
                self.send_header('Content-Type', ctype)
                self.send_header('Content-Length', str(len(body)))
                self.send_header('Cache-Control', 'no-store')
                self.send_header('X-Content-Type-Options', 'nosniff')
                for k, v in (extra or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                if not head_only:
                    self.wfile.write(body)
            except OSError:
                self.close_connection = True   # the other side went away: nothing to tell it

        def send_json(self, status: int, obj: dict, extra=None):
            self.send_bytes(status, json.dumps(obj).encode('utf-8'), 'application/json', extra=extra)

        # ---------------------------------------------------------------- the checks (rules 3 and 5)
        def check_host(self):
            hosts = self.headers.get_all('Host') or []
            if len(hosts) != 1 or hosts[0].strip().lower() not in cfg.allowed_hosts:
                raise Refusal(403, 'wrong Host: this server answers only to its own address')

        def check_fetch_site(self):
            site = self.headers.get('Sec-Fetch-Site')
            if site is not None and site.strip().lower() not in ('same-origin', 'none'):
                raise Refusal(403, 'cross-site request refused')

        def check_origin(self, required: bool):
            origins = self.headers.get_all('Origin') or []
            if not origins:
                if required:
                    raise Refusal(403, 'a note must carry this server\'s Origin')
                return
            if len(origins) != 1 or origins[0].strip().lower() not in cfg.allowed_origins:
                raise Refusal(403, 'cross-site request refused')

        def check_api_headers(self, token: bool, origin_required: bool):
            self.check_host()
            site = self.headers.get('Sec-Fetch-Site')
            if site is not None and site.strip().lower() != 'same-origin':
                raise Refusal(403, 'cross-site request refused')
            self.check_origin(origin_required)
            if self.headers.get('X-Design-Lab') != '1':
                raise Refusal(400, 'missing X-Design-Lab header')
            if token:
                got = self.headers.get_all('X-Design-Lab-Token') or []
                if len(got) != 1 or not tokens_match(got[0], cfg.token):
                    raise Refusal(403, 'missing or wrong secret')

        def check_no_body(self):
            te = self.headers.get('Transfer-Encoding')
            cl = self.headers.get('Content-Length')
            if te is not None or (cl is not None and cl.strip() != '0'):
                raise Refusal(400, 'this request has no body')

        def refuse(self, r: Refusal):
            extra = {'Allow': 'GET, HEAD, POST'} if r.status == 405 else None
            self.send_json(r.status, {'ok': False, 'error': r.message}, extra=extra)

        def internal_error(self, e: Exception):   # never leak a trace, to the page or to the terminal
            sys.stderr.write('design-lab internal error: %s\n' % type(e).__name__)
            self.send_json(500, {'ok': False, 'error': 'internal error'})

        # ---------------------------------------------------------------- GET and HEAD
        def serve_file(self, path: Path, head_only: bool):
            ctype = TYPES.get(path.suffix.lower(), 'application/octet-stream')
            try:
                f = open(path, 'rb')
            except OSError:
                return self.send_json(404, {'ok': False, 'error': 'not found'})
            with f:
                try:
                    size = os.fstat(f.fileno()).st_size
                    self.send_response(200)
                    self.send_header('Content-Type', ctype)
                    self.send_header('Content-Length', str(size))
                    self.send_header('Cache-Control', 'no-store')
                    self.send_header('X-Content-Type-Options', 'nosniff')
                    self.send_header('X-Frame-Options', 'SAMEORIGIN')
                    self.end_headers()
                    if not head_only:
                        shutil.copyfileobj(f, self.wfile, 64 * 1024)
                except OSError:
                    self.close_connection = True   # the browser stopped reading: not an error worth a trace

        def handle_read(self, head_only: bool):
            try:
                parts = urlsplit(self.path)
                path = parts.path
                self.check_no_body()
                if path.startswith(PREFIX):
                    name = path[len(PREFIX):]
                    if name.startswith('panel/') and name[len('panel/'):] in PANEL_FILES:
                        self.check_host()
                        self.check_fetch_site()
                        return self.serve_file(cfg.panel / name[len('panel/'):], head_only)
                    if head_only:
                        raise Refusal(405, 'HEAD is for files only')
                    if name == 'health':
                        self.check_host()
                        return self.send_json(200, {'ok': True})
                    if name == 'session':
                        self.check_api_headers(token=False, origin_required=False)
                        if parts.query:
                            raise Refusal(422, 'session takes no query')
                        if not cfg.limiter_reads.allow():
                            raise Refusal(429, 'slow down')
                        return self.send_json(200, {'ok': True, 'token': cfg.token})
                    if name == 'status':
                        self.check_api_headers(token=True, origin_required=False)
                        if not cfg.limiter_reads.allow():
                            raise Refusal(429, 'slow down')
                        q = parse_qs(parts.query, keep_blank_values=True)
                        if set(q) - {'limit'} or len(q.get('limit', [])) > 1:
                            raise Refusal(422, 'status query shape')
                        lim = (q.get('limit') or ['40'])[0]
                        if not lim.isascii() or not lim.isdigit() or len(lim) > 3 or int(lim) > 100:
                            raise Refusal(422, 'limit is 0 to 100')
                        return self.send_json(200, dict(lab_status.build(cfg.data, int(lim)), ok=True))
                    raise Refusal(404, 'not found')
                self.check_host()
                self.check_fetch_site()
                f = resolve_static(cfg.site, path)
                if f is None:
                    raise Refusal(404, 'not found')
                if URL_PATH.fullmatch(path) and os.path.isdir(os.path.join(str(cfg.site), *[s for s in unquote(path).split('/') if s])) and not path.endswith('/'):
                    keep = '?' + parts.query if REDIRECT_QUERY.fullmatch(parts.query) else ''   # ?lab=1 must survive the slash
                    return self.send_bytes(301, b'', 'text/plain', head_only, extra={'Location': path + '/' + keep})
                return self.serve_file(f, head_only)
            except Refusal as r:
                self.refuse(r)
            except Exception as e:
                self.internal_error(e)

        def do_GET(self):
            self.handle_read(False)

        def do_HEAD(self):
            self.handle_read(True)

        # ---------------------------------------------------------------- POST
        def do_POST(self):
            try:
                if urlsplit(self.path).path != PREFIX + 'note' or urlsplit(self.path).query:
                    raise Refusal(404, 'not found')
                self.check_api_headers(token=True, origin_required=True)
                if not cfg.limiter_notes.allow():
                    raise Refusal(429, 'slow down: at most %d notes a minute' % cfg.rate_notes[0])
                ctype = (self.headers.get('Content-Type') or '').split(';')[0].strip().lower()
                if ctype != 'application/json':
                    raise Refusal(415, 'JSON only')
                if self.headers.get('Transfer-Encoding') is not None:
                    raise Refusal(411, 'Content-Length required')
                length = self.headers.get('Content-Length')
                if length is None or not (length.isascii() and length.isdigit()):
                    raise Refusal(411, 'Content-Length required')
                if len(length) > 8 or int(length) > MAX_BODY:
                    raise Refusal(413, 'body over %d bytes' % MAX_BODY)
                try:
                    raw = self.rfile.read(int(length))
                except OSError:
                    raw = b''
                if len(raw) != int(length):
                    raise Refusal(400, 'short body')
                try:
                    body = json.loads(raw.decode('utf-8'))
                except (ValueError, UnicodeDecodeError, RecursionError):
                    raise Refusal(400, 'not JSON')
                self.send_json(200, dict(store_note(cfg, check_note(body)), ok=True))
            except Refusal as r:
                self.refuse(r)
            except Exception as e:
                self.internal_error(e)

        def refuse_method(self):
            self.refuse(Refusal(405, 'method not allowed'))

        do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_TRACE = do_CONNECT = refuse_method

    return Handler


class LabServer(ThreadingHTTPServer):
    """ThreadingHTTPServer with a cap on open connections and one-line error reports."""
    daemon_threads = True

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.slots = threading.BoundedSemaphore(cfg.max_connections)
        super().__init__((cfg.host, cfg.port), make_handler(cfg))

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            try:
                request.sendall(b'HTTP/1.0 503 Service Unavailable\r\nContent-Length: 0\r\nConnection: close\r\n\r\n')
            except OSError:
                pass
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def handle_error(self, request, client_address):
        if self.cfg.log:
            sys.stderr.write('design-lab connection error: %s\n' % (sys.exc_info()[0].__name__ if sys.exc_info()[0] else 'unknown'))


def make_server(cfg: Config) -> ThreadingHTTPServer:
    check_bind(cfg)
    srv = LabServer(cfg)
    cfg.bind_to(srv.server_address[1])
    return srv


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description='Design Lab: serve a folder of pages and file the notes left on them.')
    p.add_argument('--site', required=True, help='the folder of pages to serve (read only)')
    p.add_argument('--data', required=True, help='the folder for the queue and the pictures (made if missing; outside --site)')
    p.add_argument('--port', type=int, default=DEFAULT_PORT, help='default %d' % DEFAULT_PORT)
    p.add_argument('--host', default=LOOPBACK, help='default %s; any other address needs %s and %s' % (LOOPBACK, RISK_FLAG, EXPOSE_FLAG))
    p.add_argument(RISK_FLAG, dest='risk', action='store_true',
                   help='only when your own front server (https, with a login) stands in front of this one; needs --public-origin')
    p.add_argument('--public-origin', default='', help='with %s: the https address your front server shows the browser' % RISK_FLAG)
    p.add_argument(EXPOSE_FLAG, dest='expose', action='store_true',
                   help='with %s: allow --host other than %s. Anyone who reaches the port then skips your login; firewall it.' % (RISK_FLAG, LOOPBACK))
    p.add_argument(NO_SANDBOX_FLAG, dest='no_sandbox', action='store_true',
                   help='take pictures with Chromium\'s sandbox off. Only for pages you trust, where the sandbox cannot start; see the README.')
    p.add_argument('--quiet', action='store_true', help='no request log lines')
    a = p.parse_args(argv)
    try:
        cfg = Config(site=Path(a.site), data=Path(a.data), host=a.host, port=a.port, risk_accepted=a.risk, expose_accepted=a.expose,
                     public_origin=a.public_origin.rstrip('/'), picture_sandbox=not a.no_sandbox, log=not a.quiet)
        check_bind(cfg)
        check_folders(cfg)
        srv = make_server(cfg)
    except Refusal as r:
        print(r.message, file=sys.stderr)
        return 2
    except OSError as e:
        print('REFUSED: cannot listen on %s:%d (%s)' % (a.host, a.port, e.strerror or e), file=sys.stderr)
        return 2
    print('Design Lab is serving %s at %s/' % (cfg.site, cfg.origin), flush=True)
    print('Open a page with ?lab=1 added, for example %s/?lab=1' % cfg.origin, flush=True)
    print('Notes go to %s' % (cfg.data / 'queue.jsonl'), flush=True)
    if not cfg.picture_sandbox:
        print('Pictures are taken with the browser sandbox OFF (%s).' % NO_SANDBOX_FLAG, flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
