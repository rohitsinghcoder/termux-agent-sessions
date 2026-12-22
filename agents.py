#!/data/data/com.termux/files/usr/bin/python
"""Local launcher for three independent Termux sessions."""
import fcntl
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess as sp
import sys
import time

os.umask(0o077)
home = Path.home()
base = Path(__file__).resolve().parent
private = base / 'run'
private.mkdir(exist_ok=True, mode=0o700)
prefix = '/data/data/com.termux/files/usr'
os.environ['PATH'] = f'{home}/.local/bin:{prefix}/bin:{home}/bin:' + os.environ['PATH']
os.environ['TMUX_TMPDIR'] = prefix + '/var/run'
agents = ('agy', 'codex', 'claude')
tm = ['tmux', '-L', 'termux-agent-sessions']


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


def worker(name):
    def finish(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGHUP, finish)
    signal.signal(signal.SIGTERM, finish)
    try:
        if name == 'codex':
            import host
            host.serve(private, lambda state: save(name, state))
        else:
            args = ['agy', '--remote-control'] if name == 'agy' else ['claude', 'remote-control']
            with sp.Popen(args) as proc:
                try:
                    proc.wait()
                finally:
                    if proc.poll() is None:
                        proc.terminate()
                        try:
                            proc.wait(3)
                        except sp.TimeoutExpired:
                            proc.kill()
        save(name, 'exited')
    except KeyboardInterrupt:
        pass
    except Exception as err:
        print(str(err), file=sys.stderr)
        save(name, 'failed')
    finally:
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
        # Avoid releasing another agent's lock on simultaneous exits.
        with (private / 'lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if load(name + '.pid') == str(os.getpid()):
                (private / (name + '.pid')).unlink(missing_ok=True)
                wake(any(load(a + '.pid') for a in sessions() - {name}))


def start(name):
    if name in sessions():
        return
    if name == 'claude':
        auth = run('claude', 'auth', 'status', timeout=10)
        if not json.loads(auth.stdout or '{}').get('loggedIn'):
            save(name, 'login')
            return
    save(name, 'connecting')
    launch = run(*tm, 'new-session', '-d', '-x', '118', '-y', '38', '-s', name,
                 '-c', str(home), '-P', '-F', '#{pane_pid}', sys.executable,
                 str(base / 'agents.py'), 'worker', name)
    if launch.returncode:
        save(name, 'failed')
        raise RuntimeError('Could not create a Termux session')
    save(name + '.pid', launch.stdout.strip())
    wake(True)


def stop(name):
    if name in sessions():
        run(*tm, 'send-keys', '-t', name, 'C-c')
        time.sleep(.28)
        if name in sessions():
            run(*tm, 'kill-session', '-t', name)
    (private / (name + '.pid')).unlink(missing_ok=True)
    save(name, 'off')


def inspect():
    active = sessions()
    states = {}
    for name in agents:
        state = load(name)
        if name not in active:
            states[name] = state if state in ('failed', 'login', 'exited') else 'off'
        elif name == 'codex':
            states[name] = state or 'connecting'
        else:
            states[name] = 'running'
            if name == 'agy':
                pane = run(*tm, 'capture-pane', '-p', '-t', 'agy', '-S', '-80').stdout
                match = re.search(r'(?i)hostname\s*[:·]\s*([a-z0-9-]{3,70})', pane)
                if match:
                    states[name] = 'host ' + match[1]
                elif re.search(r'(?i)(trust (this|the) (folder|directory)|sign in with google)', pane):
                    states[name] = 'prompt'
    return dict(agents=states, wake=bool(load('awake')))


def action(cmd, name):
    if cmd == 'attach' and name in agents:
        os.execvp('tmux', tm + ['attach-session', '-t', name])
    if cmd == 'login' and name == 'claude':
        os.chdir(home)
        os.execlp('claude', 'claude', 'auth', 'login')
    if cmd == 'status':
        if 'codex' in sessions() and load('codex') in ('pair','errored','disabled','unverified','connected'):
            with socket.socket(socket.AF_UNIX) as conn:
                try:
                    conn.settimeout(4)
                    conn.connect(str(private / 'pair.sock'))
                    conn.sendall(b'check')
                    verified = conn.recv(8) == b'ok'
                except OSError:
                    verified = False
                if not verified and load('codex') == 'connected':
                    save('codex', 'unverified')
        if load('claude') == 'login':
            auth = run('claude','auth','status', timeout=7)
            if json.loads(auth.stdout or '{}').get('loggedIn'):
                save('claude','off')
        return inspect()
    if name not in agents and (cmd, name) != ('stop', 'all'):
        raise ValueError('Unknown agent')
    with (private / 'lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if cmd == 'start' or (cmd in ('pair', 'link') and name == 'codex'):
            if not sessions() and load('awake'):
                (private / 'awake').unlink(missing_ok=True)
            start(name)
        elif cmd == 'stop':
            for a in (agents if name == 'all' else (name,)):
                stop(a)
            wake(bool(sessions()))
        else:
            raise ValueError('Unknown action')
    if cmd in ('pair', 'link'):
        for _ in range(45):
            if load('codex') in ('connected', 'pair', 'failed', 'errored'):
                break
            time.sleep(.25)
        with socket.socket(socket.AF_UNIX) as conn:
            conn.settimeout(14)
            conn.connect(str(private / 'pair.sock'))
            conn.sendall(cmd.encode())
            data = json.loads(conn.recv(8192) or b'{}')
            if not data.get('code'):
                raise RuntimeError('No pairing code returned')
            return dict(inspect(), **{cmd:data['code']})
    if cmd == 'start':
        if name == 'codex' and load('codex') == 'pair':
            return action('status', 'all')
        for _ in range(48 if name == 'codex' else 9):
            if load(name) != 'connecting' or (name == 'agy' and inspect()['agents']['agy'].startswith('host ')):
                break
            time.sleep(.25)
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
