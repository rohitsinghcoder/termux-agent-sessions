"""Isolate lifecycle and host failure tests from every real session."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import agents


class Lifecycle(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        override = patch.object(agents, 'private', Path(temp.name))
        override.start()
        self.addCleanup(override.stop)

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
