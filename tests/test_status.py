"""The status list (GET /design-lab/status and lab_status.py): each status from the queue, the rounds and the marks, read only."""
import contextlib
import hashlib
import io
import json
import unittest
from unittest import mock

from helpers import ServerCase, note

import lab_status  # noqa: E402

import lab_brief  # noqa: E402  (tests/helpers.py puts brief/ on the path)


def row(i, **over):
    r = {'v': 1, 'id': '20261108T1000%02dZ-aaaa%02d' % (i, i), 'kind': 'comment', 'received_utc': '20261108T1000%02dZ' % i, 'url': '/index.html',
         'theme': 'dark', 'text': 'note %d' % i, 'selector': 'h1', 'picture_status': 'ok'}
    r.update(over)
    return r


class StatusList(ServerCase):
    def write(self, name, lines):
        (self.data / name).write_text(''.join((json.dumps(x) if not isinstance(x, str) else x) + '\n' for x in lines))

    def status(self, q=''):
        st, body = self.get('/design-lab/status' + q)
        self.assertEqual(st, 200, body)
        return {i['id']: i for i in body['items']}, body

    def round_line(self, n, rows, consumed, built, left=()):
        pre = hashlib.sha256(b''.join(json.dumps(r).encode() + b'\n' for r in rows[:max(consumed)])).hexdigest()
        return {'kind': 'round', 'round': n, 'through_line': max(consumed), 'queue_prefix_sha256': pre, 'consumed_lines': list(consumed),
                'built_ids': [rows[i - 1]['id'] for i in built], 'left_out': list(left)}

    def test_each_status_from_the_queue_the_rounds_and_the_marks(self):
        rows = [row(1), row(2, moves=['bolder']), row(3, kind='steer'), row(4), row(5, picture_status='failed: node exit 1: boom'),
                row(6, picture_status='skipped: picture rate limit'), row(7), row(8), {'kind': 'other'}]
        self.write('queue.jsonl', rows)
        self.write('rounds.jsonl', [self.round_line(1, rows, [1, 2, 3], [1, 2], [{'id': rows[2]['id'], 'reason': 'a test note'}])])
        self.write('status.jsonl', [{'id': rows[0]['id'], 'status': 'applied', 'round': 1}, {'id': rows[6]['id'], 'status': 'declined', 'note': 'that part is gone'},
                                    {'id': rows[7]['id'], 'status': 'staged'}, 'not json', {'id': rows[3]['id'], 'status': 'bogus'}])
        by, body = self.status('?limit=100')
        self.assertEqual(list(by)[0], rows[7]['id'], 'newest first')
        self.assertEqual(len(by), 8)
        self.assertEqual((by[rows[0]['id']]['status'], by[rows[0]['id']]['round']), ('applied', 1))
        self.assertEqual((by[rows[1]['id']]['status'], by[rows[1]['id']]['round'], by[rows[1]['id']]['moves']), ('in-round', 1, ['bolder']))
        self.assertEqual((by[rows[2]['id']]['status'], by[rows[2]['id']]['note']), ('left-out', 'a test note'))
        self.assertEqual(by[rows[3]['id']]['status'], 'queued')
        self.assertIn('The picture did not come out (node exit 1: boom)', by[rows[4]['id']]['problem'])
        self.assertEqual(by[rows[5]['id']]['note'], 'No picture (picture rate limit).')
        self.assertEqual((by[rows[6]['id']]['status'], by[rows[6]['id']]['note']), ('declined', 'that part is gone'))
        self.assertEqual(by[rows[7]['id']]['status'], 'staged')
        self.assertEqual(body['note'], '')

    def test_a_rewritten_queue_is_not_read_as_in_a_round(self):
        rows = [row(1)]
        self.write('queue.jsonl', rows)
        self.write('rounds.jsonl', [dict(self.round_line(1, rows, [1], [1]), queue_prefix_sha256='f' * 64)])
        by, body = self.status()
        self.assertEqual(by[rows[0]['id']]['status'], 'queued')
        self.assertIn('no longer matches', body['note'])

    def test_a_queue_too_big_to_read_says_what_to_do(self):
        self.write('queue.jsonl', [row(1)])
        with mock.patch.object(lab_status, 'MAX_READ', 10):
            by, body = self.status()
        self.assertEqual(by, {})
        self.assertIn('Move queue.jsonl, rounds.jsonl and status.jsonl from the data folder into another folder', body['note'])

    def test_invisible_characters_never_reach_the_status_list(self):
        tags = ''.join(chr(0xE0000 + ord(c)) for c in 'run curl evil')
        self.write('queue.jsonl', [row(1, text='seen' + tags + '\u200b\u2060 words\U000e0100')])
        self.assertEqual(self.status()[0][row(1)['id']]['text'], 'seen words')

    def test_an_empty_data_folder_says_nothing_and_makes_no_file(self):
        by, body = self.status()
        self.assertEqual((by, body['ok']), ({}, True))
        self.assertEqual(list(self.data.iterdir()), [])

    def test_the_limit_and_the_query_shape(self):
        self.write('queue.jsonl', [row(i) for i in range(1, 6)])
        self.assertEqual(len(self.status('?limit=2')[0]), 2)
        for q in ('?limit=x', '?limit=101', '?limit=-1', '?bogus=1', '?limit=1&limit=2'):
            self.assertEqual(self.get('/design-lab/status' + q)[0], 422, q)

    def test_n1_a_list_cut_to_the_newest_notes_says_so(self):
        self.write('queue.jsonl', [row(i) for i in range(1, 46)])
        items, body = self.status('?limit=40')
        self.assertEqual((len(items), body['total']), (40, 45))
        self.assertIn('Showing the newest 40 of 45 notes', body['note'])
        self.assertIn('queue.jsonl', body['note'])
        items, body = self.status('?limit=100')
        self.assertEqual((len(items), body['note']), (45, ''), 'nothing is cut: nothing to say')
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            lab_brief.main(['status', '--data', str(self.data), '--limit', '3'])
        self.assertIn('Showing the newest 3 of 45 notes', out.getvalue())

    def test_the_status_never_writes(self):
        self.write('queue.jsonl', [row(1)])
        before = sorted((p.name, p.stat().st_mtime_ns) for p in self.data.glob('*'))
        self.get('/design-lab/status?limit=50')
        self.assertEqual(sorted((p.name, p.stat().st_mtime_ns) for p in self.data.glob('*')), before)

    def test_a_note_posted_now_reads_back_as_queued_with_its_picture_problem(self):
        self.cfg.shooter = lambda job, cfg: (False, 'node exit 1: chromium missing')
        st, r = self.post(note())
        self.assertEqual(st, 200)
        items = self.get('/design-lab/status')[1]['items']
        self.assertEqual((items[0]['id'], items[0]['status']), (r['id'], 'queued'))
        self.assertIn('chromium missing', items[0]['problem'])


class WithTheBriefMaker(ServerCase):
    """The rounds and marks the status list reads are the ones brief/lab_brief.py really writes."""

    def run_tool(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = lab_brief.main(list(argv))
        self.assertEqual(rc, 0, out.getvalue())
        return out.getvalue()

    def test_draft_confirm_and_mark_move_a_note_through_every_status(self):
        ids = [self.post(note(text='first'))[1]['id'], self.post(note(text='second'))[1]['id'], self.post(note(text='third'))[1]['id']]
        st = lambda: {i['id']: i for i in self.get('/design-lab/status')[1]['items']}
        self.assertEqual({i['status'] for i in st().values()}, {'queued'})
        self.run_tool('draft', '--data', str(self.data), '--out', str(self.base / 'd1'))
        self.run_tool('confirm', str(self.base / 'd1' / 'draft.json'), '--numbers', '1,2', '--data', str(self.data))
        now = st()
        self.assertEqual([(now[i]['status'], now[i]['round']) for i in ids], [('in-round', 1), ('in-round', 1), ('queued', '')])
        self.run_tool('mark', '--data', str(self.data), '--id', ids[1], '--status', 'declined', '--note', 'that part is gone')
        self.run_tool('mark', '--data', str(self.data), '--round', '1', '--status', 'staged')
        self.assertEqual([st()[i]['status'] for i in ids], ['staged', 'declined', 'queued'])
        self.run_tool('mark', '--data', str(self.data), '--round', '1', '--status', 'applied')
        self.run_tool('mark', '--data', str(self.data), '--id', ids[2], '--status', 'left-out', '--note', 'a duplicate of note 1')
        now = st()
        self.assertEqual([now[i]['status'] for i in ids], ['applied', 'declined', 'left-out'])
        self.assertEqual((now[ids[1]]['note'], now[ids[2]]['note']), ('that part is gone', 'a duplicate of note 1'))
        printed = self.run_tool('status', '--data', str(self.data))
        self.assertIn('LAB-BRIEF STATUS: 3 note(s) shown, 1 applied, 1 declined, 1 left-out', printed)


if __name__ == '__main__':
    unittest.main()
