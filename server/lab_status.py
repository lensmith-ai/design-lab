"""What became of each note in the queue. Read only, Python standard library only.

The panel's status list asks the server (GET /design-lab/status), and `python3 brief/lab_brief.py status` prints the same
list in a terminal. Both read three files in the data folder:

  queue.jsonl    one line per note (the server appends it)
  rounds.jsonl   one line per confirmed round (`lab_brief.py confirm` appends it)
  status.jsonl   one line per mark (`lab_brief.py mark` appends it); the last mark of a note wins

Statuses, in the order a note lives them:
  queued     in the queue, not in a confirmed round
  in-round   in a confirmed round: its brief went to your coding agent
  staged     marked: the change is built and waiting for you to look
  applied    marked: the change is made
  declined   marked, with the reason
  left-out   marked with the reason, or read by a round but not a request (the round says why)

A note whose picture failed shows `problem`. Nothing here writes anything.
"""
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lab_text  # noqa: E402  (the one cleaning rule)

KINDS = ('comment', 'steer')
STATUSES = ('queued', 'in-round', 'staged', 'applied', 'declined', 'left-out')
MAX_READ = 16 * 1024 * 1024
TOO_BIG = ('%s is over %d MB, too big to read. Move queue.jsonl, rounds.jsonl and status.jsonl from the data folder into another '
           'folder: the server then starts a new queue, and the old files stay readable there.')


class TooBig(Exception):
    pass


def read_lines(path: Path) -> list:
    """The file's lines, split on \\n only (str.splitlines would also split on U+2028 and shift every line number); [] when it is
    missing. A file over MAX_READ raises TooBig: reading only part of it would put notes in the wrong round."""
    try:
        if path.stat().st_size > MAX_READ:
            raise TooBig(path.name)
        raw = path.read_bytes()
    except OSError:
        return []
    lines = raw.decode('utf-8', errors='replace').split('\n')
    if lines and lines[-1] == '':
        lines.pop()
    return lines


def json_rows(path: Path) -> list:
    """[(line_no, dict_or_None, raw)]; a bad line stays as None so the numbering never shifts."""
    out = []
    for i, line in enumerate(read_lines(path), 1):
        try:
            row = json.loads(line)
        except ValueError:
            row = None
        out.append((i, row if isinstance(row, dict) else None, line))
    return out


def prefix_hash(rows: list, upto: int) -> str:
    h = hashlib.sha256()
    for _i, _row, raw in rows[:upto]:
        h.update(raw.encode('utf-8') + b'\n')
    return h.hexdigest()


def clean(s, cap=300) -> str:
    """One line of plain text for a list: lab_text.clean_line (every control, format, invisible and separator character
    becomes a space)."""
    return lab_text.clean_line(s, cap)


def stamp_iso(s) -> str:
    """20261108T111844Z -> 2026-11-08T11:18:44Z; anything else is returned as given (capped)."""
    s = str(s or '')
    m = re.fullmatch(r'([0-9]{4})([0-9]{2})([0-9]{2})T([0-9]{2})([0-9]{2})([0-9]{2})Z', s)
    return '%s-%s-%sT%s:%s:%sZ' % m.groups() if m else clean(s, 32)


def rounds_of(data: Path, rows: list):
    """-> (line -> round, note). Rounds are trusted only while the queue still starts with the lines the last round read."""
    rounds = [r for _i, r, _raw in json_rows(Path(data) / 'rounds.jsonl') if r and r.get('kind') == 'round']
    if rounds:
        last = rounds[-1]
        n, want = last.get('through_line'), last.get('queue_prefix_sha256')
        if not isinstance(n, int) or len(rows) < n or prefix_hash(rows, n) != want:
            return {}, 'The queue no longer matches the last round (rotated or rewritten), so every note is shown as queued until you look.'
    by_line = {}
    for r in rounds:
        for ln in r.get('consumed_lines') or []:
            if isinstance(ln, int):
                by_line[ln] = r
    return by_line, ''


def build(data: Path, limit: int = 40) -> dict:
    try:
        return _build(Path(data), limit)
    except TooBig as e:
        return {'items': [], 'note': TOO_BIG % (e, MAX_READ // (1024 * 1024))}


def _build(data: Path, limit: int) -> dict:
    """{'items': [...newest first...], 'note': str}. A damaged file never raises: it is said in `note`."""
    rows = json_rows(data / 'queue.jsonl')
    by_line, note = rounds_of(data, rows)
    marks = {}
    for _i, r, _raw in json_rows(data / 'status.jsonl'):
        if r and isinstance(r.get('id'), str) and r.get('status') in STATUSES:
            marks[r['id']] = r
    items = []
    for ln, r, _raw in rows:
        if not r or r.get('kind') not in KINDS:
            continue
        rid = clean(r.get('id'), 40)
        item = {'id': rid, 'kind': r['kind'], 'at': stamp_iso(r.get('received_utc')), 'text': clean(r.get('text'), 220),
                'status': 'queued', 'round': '', 'note': '', 'problem': ''}
        if isinstance(r.get('moves'), list) and r['moves']:
            item['moves'] = [clean(x, 30) for x in r['moves']][:5]
        rd = by_line.get(ln)
        if rd is not None:
            item['round'] = rd.get('round') if isinstance(rd.get('round'), int) else ''
            if rid in (rd.get('built_ids') or []):
                item['status'] = 'in-round'
            else:
                item['status'] = 'left-out'
                reasons = {str(x.get('id')): x.get('reason') for x in (rd.get('left_out') or []) if isinstance(x, dict)}
                item['note'] = clean(reasons.get(rid) or 'Read by the round, not a request.', 200)
        m = marks.get(rid)
        if m and m['status'] == 'queued' and rd is not None:
            m = None   # a round has read the note: an earlier (or old-release) queued mark never hides the round's status
        if m:
            if m['status'] != item['status']:
                item['note'] = ''          # the round's reason belongs to the round's status, not to a later mark
            item['status'] = m['status']
            if isinstance(m.get('round'), int):
                item['round'] = m['round']
            if m.get('note'):
                item['note'] = clean(m.get('note'), 200)
        shot = str(r.get('picture_status') or '')
        if shot.startswith('failed'):
            item['problem'] = 'The picture did not come out (%s); your words are saved.' % clean(shot[len('failed:'):], 160)
        elif shot.startswith('skipped'):
            item['note'] = (item['note'] + ' ' if item['note'] else '') + 'No picture (%s).' % clean(shot[len('skipped:'):], 100).rstrip('.')
        items.append(item)
    items.reverse()
    shown = items[:max(0, limit)]
    if len(shown) < len(items):   # the list is the newest notes only: say so, and where the rest is
        note = (note + ' ' if note else '') + 'Showing the newest %d of %d notes. The older ones are in queue.jsonl in the data folder.' % (len(shown), len(items))
    return {'items': shown, 'note': note, 'total': len(items)}
