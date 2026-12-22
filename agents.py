#!/data/data/com.termux/files/usr/bin/python
"""Local launcher for three independent Termux sessions."""
from contextlib import closing, contextmanager
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import re
import signal
import socket
import sqlite3
import subprocess as sp
import sys
import time

import host

os.umask(0o077)
home = Path.home()
base = Path(__file__).resolve().parent
private = base / 'run'
private.mkdir(exist_ok=True, mode=0o700)
prefix = '/data/data/com.termux/files/usr'
bins = [f'{home}/.local/bin', f'{prefix}/bin', f'{home}/bin', *os.get_exec_path()]
os.environ['PATH'] = os.pathsep.join(dict.fromkeys(path for path in bins if path))
os.environ.setdefault('TMUX_TMPDIR', prefix + '/var/run')
DROP_ENV = (
    'NO_COLOR', 'CODEX_CI', 'CODEX_SANDBOX_NETWORK_DISABLED',
    'CODEX_TOOL_CALL_ID', 'CODEX_SESSION_ID', 'CODEX_THREAD_ID',
    'CODEX_PERMISSION_PROFILE', 'CODEX_APPLY_PATCH_PRESERVE_LINE_ENDINGS',
)
AGY_DATA = home / '.gemini' / 'antigravity-cli'
UUID_RE = re.compile(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$', re.I)
HOST_RE = re.compile(r'(?i)hostname\s*[:·]\s*([a-z0-9-]{3,70})')
PROMPT_RE = re.compile(r'(?i)(trust (this|the) (folder|directory)|sign in with google)')
agents = ('agy', 'codex', 'claude')
tm = ['tmux', '-L', 'termux-agent-sessions']


def clean_env(env=None):
    target = os.environ if env is None else env
    for key in DROP_ENV:
        target.pop(key, None)
    target.setdefault('COLORTERM', 'truecolor')
    return target


clean_env()


def run(*args, timeout=6):
    return sp.run(args, capture_output=True, text=True, timeout=timeout)


def sessions():
    out = run(*tm, 'list-sessions', '-F', '#{session_name}')
    if out.returncode and not any(s in out.stderr for s in ('No such file', 'no server running', 'no sessions')):
        raise RuntimeError('Termux could not reach tmux')
    return set(out.stdout.splitlines()) & set(agents)


def save(name, state):
    target = private / name
    tmp = private / (name + '.' + str(os.getpid()) + '.tmp')
    tmp.write_text(state)
    tmp.replace(target)


def load(name):
    try:
        return (private / name).read_text()
    except FileNotFoundError:
        return ''


def wake(active):
    # Termux has one shared lock. Change it only when crossing zero agents.
    if active and not load('awake'):
        result = run('termux-wake-lock')
        if not result.returncode and 'Error' not in result.stderr:
            save('awake', '1')
    elif not active and load('awake'):
        result = run('termux-wake-unlock')
        if not result.returncode and 'Error' not in result.stderr:
            (private / 'awake').unlink(missing_ok=True)


@contextmanager
def locked():
    with (private / 'lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def claude_auth():
    try:
        auth = run('claude', 'auth', 'status', timeout=4)
        data = json.loads(auth.stdout)
        if isinstance(data, dict) and isinstance(data.get('loggedIn'), bool):
            return 'off' if data['loggedIn'] else 'login'
    except FileNotFoundError:
        return 'missing'
    except (OSError, sp.TimeoutExpired, ValueError):
        pass
    return 'auth-unavailable'


def update_worker(name, state, final=False):
    with locked():
        if load(name + '.pid') != str(os.getpid()):
            return
        save(name, state)
        if final:
            (private / (name + '.pid')).unlink(missing_ok=True)
            if name == 'codex':
                (private / 'pair.sock').unlink(missing_ok=True)
            if name == 'agy':
                (private / 'agy.host').unlink(missing_ok=True)
            wake(any(load(a + '.pid') for a in sessions() - {name}))


def worker(name):
    def finish(*_):
        raise KeyboardInterrupt
    clean_env()
    signal.signal(signal.SIGHUP, finish)
    signal.signal(signal.SIGTERM, finish)
    outcome = 'exited'
    try:
        if name == 'codex':
            host.serve(private, lambda state: update_worker(name, state))
        else:
            args = ['agy', '--remote-control'] if name == 'agy' else ['claude', 'remote-control']
            with sp.Popen(args) as proc:
                try:
                    update_worker(name, 'running')
                    if proc.wait():
                        outcome = 'failed'
                finally:
                    if proc.poll() is None:
                        proc.terminate()
                        try:
                            proc.wait(3)
                        except sp.TimeoutExpired:
                            proc.kill()
    except KeyboardInterrupt:
        outcome = 'off'
    except Exception as err:
        print(str(err), file=sys.stderr)
        outcome = 'failed'
    finally:
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
        update_worker(name, outcome, final=True)


def start(name):
    if name in sessions():
        return False
    if name == 'claude':
        state = claude_auth()
        if state != 'off':
            save(name, state)
            return False
    if name == 'codex':
        (private / 'pair.sock').unlink(missing_ok=True)
    if name == 'agy':
        (private / 'agy.host').unlink(missing_ok=True)
    save(name, 'connecting')
    launch = run(*tm, 'new-session', '-d', '-x', '118', '-y', '38', '-s', name,
                 '-e', 'COLORTERM=truecolor', '-c', str(home), '-P', '-F', '#{pane_pid}',
                 sys.executable, str(base / 'agents.py'), 'worker', name)
    if launch.returncode:
        save(name, 'failed')
        raise RuntimeError('Could not create a Termux session')
    save(name + '.pid', launch.stdout.strip())
    for key in DROP_ENV:
        run(*tm, 'set-environment', '-gu', key)
    run(*tm, 'set-environment', '-g', 'COLORTERM', 'truecolor')
    if name == 'agy':
        run(*tm, 'set-option', '-t', name, 'status', 'off')
    else:
        run(*tm, 'set-option', '-t', name, 'mouse', 'off')
        run(*tm, 'rename-window', '-t', name, name.title() + ' host')
    wake(True)
    return True


def stop(name):
    if name in sessions():
        run(*tm, 'send-keys', '-t', name, 'C-c')
        time.sleep(.28)
        if name in sessions():
            run(*tm, 'kill-session', '-t', name)
    (private / (name + '.pid')).unlink(missing_ok=True)
    if name == 'codex':
        (private / 'pair.sock').unlink(missing_ok=True)
    if name == 'agy':
        (private / 'agy.host').unlink(missing_ok=True)
    save(name, 'off')


def cached_agy_host():
    pid = load('agy.pid').strip()
    owner, sep, hostname = load('agy.host').strip().partition(':')
    return hostname if sep and pid and owner == pid and hostname else ''


def capture_agy_host(pane):
    match = HOST_RE.search(pane)
    if match:
        pid = load('agy.pid').strip()
        if pid:
            save('agy.host', f'{pid}:{match[1]}')
        return match[1]
    return cached_agy_host()


def parse_iso_ts(raw):
    if not raw or not isinstance(raw, str):
        return 0.0
    text = re.sub(r'(\.\d{6})\d+', r'\1', raw.strip()).replace('Z', '+00:00')
    try:
        return datetime.fromisoformat(text).timestamp()
    except ValueError:
        return 0.0


def latest_agy_conversation():
    db = AGY_DATA / 'conversation_summaries.db'
    if not db.exists():
        return None
    try:
        with closing(sqlite3.connect(f'file:{db}?mode=ro', uri=True, timeout=1)) as con:
            row = con.execute(
                "SELECT conversation_id, last_modified_time, status "
                "FROM conversation_summaries "
                "WHERE parent_conversation_id = '' AND step_count > 0 "
                "ORDER BY (status = 'CASCADE_RUN_STATUS_RUNNING') DESC, "
                "last_modified_time DESC LIMIT 1"
            ).fetchone()
    except sqlite3.Error:
        return None
    if not row or not UUID_RE.fullmatch(row[0] or ''):
        return None
    return row[0], parse_iso_ts(row[1]), row[2] or ''


def agy_conversation_steps(conv_id):
    db = AGY_DATA / 'conversation_summaries.db'
    if not conv_id or not db.exists():
        return 0
    try:
        with closing(sqlite3.connect(f'file:{db}?mode=ro', uri=True, timeout=1)) as con:
            row = con.execute(
                'SELECT step_count FROM conversation_summaries WHERE conversation_id = ?',
                (conv_id,),
            ).fetchone()
    except sqlite3.Error:
        return 0
    return int(row[0]) if row and row[0] else 0


def agy_tui_open_conversation(pane_pid):
    target_pid = None
    for item in Path('/proc').iterdir():
        if not item.name.isdigit():
            continue
        pid = int(item.name)
        try:
            raw = (item / 'stat').read_text()
            title, fields = raw.rsplit(')', 1)
            comm = title.split('(', 1)[1]
            ppid = int(fields.split()[1])
        except (OSError, ValueError, IndexError):
            continue
        if comm == 'agy' and (ppid == pane_pid or pid == pane_pid):
            target_pid = pid
            if ppid == pane_pid:
                break
    if not target_pid:
        return None, 0.0
    presence_dir = AGY_DATA / 'presence'
    try:
        for fd in (Path('/proc') / str(target_pid) / 'fd').iterdir():
            try:
                dest = Path(os.readlink(fd))
            except OSError:
                continue
            if dest.parent == presence_dir and dest.suffix == '.lock' and UUID_RE.fullmatch(dest.stem):
                try:
                    mtime = dest.stat().st_mtime
                except OSError:
                    mtime = 0.0
                return dest.stem, mtime
    except OSError:
        pass
    return None, 0.0


def agy_prompt_ready(pane):
    lines = [line.rstrip() for line in pane.splitlines() if line.strip()]
    if len(lines) < 4:
        return False
    tail = '\n'.join(lines[-12:])
    if PROMPT_RE.search(tail) or re.search(r'(?i)(allow once|deny|\[y/n\]|select conversation)', tail):
        return False
    footer = lines[-1].lower()
    return (
        bool(re.fullmatch(r'─{10,}', lines[-4]))
        and bool(re.fullmatch(r'>\s*', lines[-3]))
        and bool(re.fullmatch(r'─{10,}', lines[-2]))
        and ('shortcuts' in footer or 'esc to cancel' in footer)
    )


def sync_agy():
    if 'agy' not in sessions():
        return False
    meta = run(*tm, 'list-panes', '-t', 'agy', '-F', '#{pane_pid} #{pane_in_mode}').stdout.strip().split()
    if len(meta) != 2 or meta[1] != '0' or not meta[0].isdigit():
        return False
    latest = latest_agy_conversation()
    if not latest:
        return False
    target_id, target_ts, target_status = latest
    open_id, lock_ts = agy_tui_open_conversation(int(meta[0]))
    if open_id == target_id:
        return False
    if open_id and agy_conversation_steps(open_id) > 0:
        if target_status != 'CASCADE_RUN_STATUS_RUNNING' and target_ts <= lock_ts:
            return False
    pane = run(*tm, 'capture-pane', '-p', '-t', 'agy').stdout
    capture_agy_host(pane)
    if not agy_prompt_ready(pane):
        return False
    run(*tm, 'send-keys', '-t', 'agy', '-l', f'/resume {target_id}')
    run(*tm, 'send-keys', '-t', 'agy', 'Enter')
    return True


def inspect():
    active = sessions()
    states = {}
    for name in agents:
        state = load(name)
        if name not in active:
            states[name] = state if state in ('failed', 'login', 'exited', 'missing', 'auth-unavailable') else 'off'
        elif name == 'codex':
            states[name] = state or 'connecting'
        else:
            states[name] = 'running'
            if name == 'agy':
                pane = run(*tm, 'capture-pane', '-p', '-t', 'agy', '-S', '-80').stdout
                hostname = capture_agy_host(pane)
                if hostname:
                    states[name] = 'host ' + hostname
                elif PROMPT_RE.search(pane):
                    states[name] = 'prompt'
    return dict(agents=states, wake=bool(load('awake')))


def query_codex(cmd):
    timeout = host.CHECK_TIMEOUT if cmd == 'check' else host.PAIR_TIMEOUT
    try:
        with socket.socket(socket.AF_UNIX) as conn:
            conn.settimeout(timeout)
            conn.connect(str(private / 'pair.sock'))
            conn.sendall(cmd.encode())
            response = conn.makefile('rb')
            with response:
                payload = response.read(8192)
    except socket.timeout:
        raise RuntimeError('Codex did not reply in time. Try again.') from None
    except OSError:
        raise RuntimeError('Codex host unavailable. Restart Codex and try again.') from None
    if cmd == 'check' and payload == b'ok':
        return
    try:
        data = json.loads(payload)
    except ValueError:
        raise RuntimeError('Invalid response from the Codex host. Restart Codex.') from None
    if not isinstance(data, dict):
        raise RuntimeError('Invalid response from the Codex host.')
    if data.get('error'):
        raise RuntimeError(str(data['error']))
    if not data.get('code') or cmd == 'check':
        raise RuntimeError('Codex did not return a pairing code.')
    return data['code']


def status():
    with locked():
        active = sessions()
        if not active:
            (private / 'awake').unlink(missing_ok=True)
        for name in active - {'codex'}:
            # Repair the marker left by older, still-running launchers.
            if load(name) == 'connecting':
                save(name, 'running')
        owner = load('codex.pid')
        auth_state = load('claude')
    if 'codex' in active and (load('codex') == 'connected' or (private / 'pair.sock').exists()):
        try:
            query_codex('check')
        except RuntimeError:
            with locked():
                if owner and owner == load('codex.pid') and load('codex') == 'connected':
                    save('codex', 'unverified')
    if 'claude' not in active and auth_state in ('login', 'missing', 'auth-unavailable'):
        state = claude_auth()
        with locked():
            if load('claude') == auth_state:
                save('claude', state)
    return inspect()


def pairing(cmd, owner):
    deadline = time.monotonic() + host.STARTUP_SECONDS + 2
    while True:
        state = load('codex')
        if not owner or load('codex.pid') != owner or state in ('failed', 'off', 'exited', 'disabled', 'errored'):
            raise RuntimeError('Codex stopped or failed to connect. Check login and restart Codex.')
        if state in ('connected', 'pair', 'unverified'):
            return query_codex(cmd)
        if time.monotonic() >= deadline:
            raise RuntimeError('Codex is still connecting. Refresh before pairing.')
        time.sleep(.2)


def action(cmd, name):
    if cmd == 'attach' and name in agents:
        if name == 'agy':
            sync_agy()
        os.execvp('tmux', tm + ['attach-session', '-t', name])
    if cmd == 'login' and name == 'claude':
        os.chdir(home)
        os.execlp('claude', 'claude', 'auth', 'login')
    if cmd == 'status':
        return status()
    if name not in agents and (cmd, name) != ('stop', 'all'):
        raise ValueError('Unknown agent')
    with locked():
        if cmd == 'start' or (cmd in ('pair', 'link') and name == 'codex'):
            if not sessions() and load('awake'):
                (private / 'awake').unlink(missing_ok=True)
            started = start(name)
            owner = load(name + '.pid')
        elif cmd == 'stop':
            for a in (agents if name == 'all' else (name,)):
                stop(a)
            wake(bool(sessions()))
        else:
            raise ValueError('Unknown action')
    if cmd in ('pair', 'link'):
        code = pairing(cmd, owner)
        return dict(inspect(), **{cmd: code})
    if cmd == 'start':
        if not started:
            if name == 'codex' and load(name) == 'pair':
                return status()
            return inspect()
        deadline = time.monotonic() + (host.STARTUP_SECONDS + 2 if name == 'codex' else 2.25)
        while time.monotonic() < deadline:
            if load(name + '.pid') != owner:
                break
            if name == 'agy':
                if inspect()['agents']['agy'].startswith('host '):
                    break
            elif load(name) != 'connecting':
                break
            time.sleep(.15)
    return inspect()


if __name__ == '__main__':
    cmd, name = (sys.argv[1] if len(sys.argv)>1 else 'status', sys.argv[2] if len(sys.argv)>2 else '')
    if cmd == 'worker' and name in agents:
        worker(name)
    else:
        try:
            print(json.dumps(action(cmd, name)))
        except (OSError, RuntimeError, ValueError, sp.TimeoutExpired) as e:
            print(json.dumps({'error': str(e)[:140]}))
            sys.exit(1)
