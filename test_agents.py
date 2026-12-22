"""Integration tests with a unique tmux socket and fake providers. No live accounts."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


class TestSessions(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.env = dict(os.environ, HOME=temp.name)
        self.socket = str(self.root / "t")
        self.tm = ['tmux','-S',self.socket]
        self.addCleanup(subprocess.run, self.tm+['kill-server'], capture_output=True)
        script = Path(__file__).with_name('agents.py').read_text()
        script = script.replace("['tmux', '-L', 'termux-agent-sessions']", repr(self.tm))
        assert 'termux-agent-sessions' not in script
        (self.root / 'agents.py').write_text(script)
        shutil.copy(Path(__file__).with_name("host.py"),self.root)
        (self.root / '.local/bin').mkdir(parents=True)
        self.stub('termux-wake-lock', 'open("calls","a").write("on\\n")')
        self.stub('termux-wake-unlock', 'open("calls","a").write("off\\n")')
        self.stub('agy', 'import time; print("Hostname: test-host",flush=True);time.sleep(90)')
        self.stub('claude', '''import sys,time
if sys.argv[1]=="auth":
    print('{"loggedIn":true}')
else:
    time.sleep(90)''')
        self.stub('codex', '''import json,sys,os
for line in sys.stdin:
    m=json.loads(line)
    if 'id' not in m: continue
    result={"status":"connected","environmentId":"local","serverName":"test",
            "claimed":False,"pairingCode":"test-link","manualPairingCode":"test-code",
            "data":[{"clientId":"fake"}] if os.path.exists("paired") else []}
    print(json.dumps({"id":m["id"],"result":result}),flush=True)''')

    def stub(self,name,contents):
        dest=self.root / '.local/bin' / name
        dest.write_text('#!'+sys.executable+'\n'+contents+'\n')
        dest.chmod(0o700)

    def call(self,*args):
        r=subprocess.run([sys.executable,'agents.py',*args],cwd=self.root,
                         env=self.env,capture_output=True,text=True,timeout=20)
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        return json.loads(r.stdout)

    def test_concurrency(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda k:self.call('start',k),['codex','agy','claude','agy']))
        status=self.call('status')
        self.assertEqual(status['agents'],dict(agy='host test-host',codex='pair',claude='running'))
        self.assertEqual(self.call('link','codex')['link'],'test-link')
        self.assertEqual(self.call('pair','codex')['pair'],'test-code')
        self.assertEqual(self.call('status')['agents']['codex'],'pair')
        (self.root/'paired').touch()
        self.assertEqual(self.call('status')['agents']['codex'],'connected')
        self.assertTrue(self.call('stop','claude')['wake'])
        self.assertTrue(self.call('stop','agy')['wake'])
        self.assertFalse(self.call('stop','all')['wake'])
        self.assertEqual((self.root/'calls').read_text().splitlines(),['on','off'])

    def test_claude_login(self):
        self.stub('claude','print(\'{"loggedIn":false}\')')
        result=self.call('start','claude')
        self.assertEqual(result['agents']['claude'],'login')
        self.assertFalse(result['wake'])


if __name__=='__main__':
    unittest.main()
