import io
import unittest
from unittest.mock import patch
import pair_chatgpt


class PairCLI(unittest.TestCase):
    @patch('pair_chatgpt.action', return_value={'agents': {'codex': 'connected'}})
    @patch('pair_chatgpt.subprocess.run')
    def test_skip_and_force(self, launch, action):
        with patch('sys.stdout', new=io.StringIO()):
            pair_chatgpt.main([])
            launch.assert_not_called()
            action.return_value = {'link': 'test-token'}
            launch.return_value.returncode = 0
            launch.return_value.stdout = launch.return_value.stderr = b''
            pair_chatgpt.main(['--force'])
            action.assert_called_with('link', 'codex')
            launch.assert_called_once()

    @patch('pair_chatgpt.action', side_effect=RuntimeError('Host offline'))
    def test_clean_error(self, action):
        with patch('sys.stderr', new=io.StringIO()) as output:
            with self.assertRaises(SystemExit):
                pair_chatgpt.main([])
            self.assertIn('Host offline', output.getvalue())
            self.assertNotIn('Traceback', output.getvalue())
