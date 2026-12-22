"""Isolate lifecycle and host failure tests from every real session."""
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import agents


SAMPLE_READY_PANE = '\n'.join([
    'Hostname: localhost-bright-fox',
    '─' * 24,
    '>',
    '─' * 24,
    '? for shortcuts    Gemini Neon · xhigh',
])


class Lifecycle(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)
        override = patch.object(agents, 'private', self.tmp / 'run')
        (self.tmp / 'run').mkdir()
        override.start()
        self.addCleanup(override.stop)
        agy_override = patch.object(agents, 'AGY_DATA', self.tmp / 'agy')
        (self.tmp / 'agy').mkdir()
        agy_override.start()
        self.addCleanup(agy_override.stop)

    def seed_db(self, rows):
        db = self.tmp / 'agy' / 'conversation_summaries.db'
        con = sqlite3.connect(db)
        try:
            con.execute(
                'CREATE TABLE conversation_summaries ('
                'conversation_id TEXT PRIMARY KEY, step_count INTEGER, '
                'last_modified_time TEXT, status TEXT, parent_conversation_id TEXT)'
            )
            con.executemany(
                'INSERT INTO conversation_summaries VALUES (?, ?, ?, ?, ?)', rows
            )
            con.commit()
        finally:
            con.close()

    @patch('agents.sessions',return_value={'agy'})
    def test_auth_problems_do_not_hide_running_agents(self, sessions):
        def stub(*args, **kwargs):
            if args[0] != 'claude':
                return subprocess.CompletedProcess(args,0,stdout='')
            if isinstance(result,Exception):
                raise result
            return subprocess.CompletedProcess(args,1,stdout=result)
        for result in [FileNotFoundError(),subprocess.TimeoutExpired('claude',4),'invalid','[]']:
            agents.save('claude','login')
            with patch('agents.run',side_effect=stub):
                status=agents.action('status','all')['agents']
                self.assertEqual(status['agy'],'running')
                self.assertIn(status['claude'],('missing','auth-unavailable'))
                self.assertFalse(agents.start('claude'))

    @patch('agents.sessions',return_value=set())
    def test_stale_marker(self, sessions):
        agents.save('awake','1')
        self.assertFalse(agents.status()['wake'])

    def test_stale_worker(self):
        agents.save('agy.pid','old')
        agents.save('agy','off')
        agents.update_worker('agy','failed',final=True)
        self.assertEqual(agents.load('agy'),'off')
        self.assertEqual(agents.load('agy.pid'),'old')

    @patch('agents.query_codex',return_value='ok')
    def test_pairing_states(self, query):
        agents.save('codex.pid','12')
        agents.save('codex','failed')
        with self.assertRaisesRegex(RuntimeError,'restart Codex'):
            agents.pairing('pair','12')
        query.assert_not_called()
        agents.save('codex','unverified')
        self.assertEqual(agents.pairing('pair','12'),'ok')

    @patch('agents.sessions',return_value={'claude'})
    @patch('agents.time.sleep',side_effect=AssertionError('unnecessary wait'))
    def test_repeated_start(self,sleep,sessions):
        agents.save('claude','connecting')
        self.assertEqual(agents.action('start','claude')['agents']['claude'],'running')

    def test_clean_env_drops_no_color_and_sets_truecolor(self):
        env = {'NO_COLOR': '1', 'CODEX_CI': '1', 'CODEX_HOME': '/keep', 'PATH': '/bin'}
        cleaned = agents.clean_env(env)
        self.assertNotIn('NO_COLOR', cleaned)
        self.assertNotIn('CODEX_CI', cleaned)
        self.assertEqual(cleaned['CODEX_HOME'], '/keep')
        self.assertEqual(cleaned['COLORTERM'], 'truecolor')

    @patch('agents.sessions', return_value={'agy'})
    def test_agy_hostname_cached_after_scroll_and_cleared_on_restart(self, sessions):
        agents.save('agy.pid', '42')
        with patch('agents.run', return_value=subprocess.CompletedProcess([], 0, stdout='Hostname: localhost-bright-fox\n')):
            self.assertEqual(agents.inspect()['agents']['agy'], 'host localhost-bright-fox')
        with patch('agents.run', return_value=subprocess.CompletedProcess([], 0, stdout='conversation text without banner\n')):
            self.assertEqual(agents.inspect()['agents']['agy'], 'host localhost-bright-fox')
        agents.save('agy.pid', '99')
        with patch('agents.run', return_value=subprocess.CompletedProcess([], 0, stdout='conversation text without banner\n')):
            self.assertEqual(agents.inspect()['agents']['agy'], 'running')

    @patch('agents.sessions', return_value={'agy'})
    def test_sync_agy_resumes_active_chat_and_guards_drafts(self, sessions):
        cid_new = 'f9e46ef0-1fd8-497c-bf5b-6f3d95424618'
        cid_old = '45dd88a9-bfc2-4eda-85ec-74a4de884597'
        cid_blank = '51d28e7d-17cf-49cb-a859-45768d8570b3'
        self.seed_db([
            (cid_new, 12, '2026-12-22 11:36:09.027465778+00:00', 'CASCADE_RUN_STATUS_IDLE', ''),
            (cid_old, 8, '2026-12-21 10:00:00.000000+00:00', 'CASCADE_RUN_STATUS_IDLE', ''),
        ])
        agents.save('agy.pid', '200')
        sent = []

        def fake_run(*args, **kwargs):
            if 'list-panes' in args:
                return subprocess.CompletedProcess(args, 0, stdout='200 0\n')
            if 'capture-pane' in args:
                return subprocess.CompletedProcess(args, 0, stdout=current_pane)
            if 'send-keys' in args:
                sent.append(args)
            return subprocess.CompletedProcess(args, 0, stdout='')

        current_pane = SAMPLE_READY_PANE
        with patch('agents.run', side_effect=fake_run), \
             patch('agents.agy_tui_open_conversation', return_value=(cid_blank, 100.0)):
            self.assertTrue(agents.sync_agy())
            self.assertEqual(agents.cached_agy_host(), 'localhost-bright-fox')
            self.assertTrue(any(f'/resume {cid_new}' in a for a in sent))

        sent.clear()
        with patch('agents.run', side_effect=fake_run), \
             patch('agents.agy_tui_open_conversation', return_value=(cid_new, 100.0)):
            self.assertFalse(agents.sync_agy())
            self.assertEqual(sent, [])

        future_lock_ts = agents.parse_iso_ts('2026-12-22 12:00:00+00:00')
        with patch('agents.run', side_effect=fake_run), \
             patch('agents.agy_tui_open_conversation', return_value=(cid_old, future_lock_ts)):
            self.assertFalse(agents.sync_agy())
            self.assertEqual(sent, [])

        current_pane = SAMPLE_READY_PANE.replace('\n>\n', '\n> draft text\n')
        with patch('agents.run', side_effect=fake_run), \
             patch('agents.agy_tui_open_conversation', return_value=(cid_blank, 100.0)):
            self.assertFalse(agents.sync_agy())
            self.assertEqual(sent, [])
