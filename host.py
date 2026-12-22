"""Codex stdio endpoint. Only pairing requests are accepted on a private local socket."""
import json
import queue
import socket
import subprocess
import threading
import time


def serve(folder, report):
    path = folder / 'pair.sock'
    path.unlink(missing_ok=True)
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(str(path))
        listener.listen(2)
        listener.settimeout(1)
        with subprocess.Popen(['codex', 'app-server', '--stdio'], text=True,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) as p:
            try:
                run(p, listener, report)
            finally:
                path.unlink(missing_ok=True)
                if p.poll() is None:
                    p.terminate()
                    try:
                        p.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        p.kill()


def run(p, listener, report):
    replies = queue.Queue()
    serial = 0

    def read():
        try:
            for line in p.stdout:
                event = json.loads(line)
                if 'method' not in event and 'id' in event:
                    replies.put(event)
                elif event.get('method', '').startswith('remoteControl/'):
                    state = (event.get('params') or {}).get('status')
                    if state in ('connecting', 'errored', 'disabled'):
                        report(state)
        finally:
            replies.put(None)

    threading.Thread(target=read, daemon=True).start()

    def send(obj):
        print(json.dumps(obj), file=p.stdin, flush=True)

    def request(method, params=None, timeout=12):
        nonlocal serial
        serial += 1
        send(dict(id=serial, method=method, params=params))
        while True:
            try:
                reply = replies.get(timeout=timeout)
            except queue.Empty:
                raise RuntimeError('Codex timed out')
            if reply is None:
                raise RuntimeError('Codex closed')
            if reply['id'] == serial:
                if 'error' in reply:
                    raise RuntimeError(reply['error']['message'])
                return reply['result']

    request('initialize', dict(clientInfo=dict(name='termux_remote', version='1.0'),
                               capabilities=dict(experimentalApi=True)))
    send({'method': 'initialized'})
    info = request('remoteControl/enable', {'ephemeral': True})
    deadline = time.monotonic() + 45
    while info['status'] == 'connecting' and time.monotonic() < deadline:
        time.sleep(.4)
        info = request('remoteControl/status/read')
    if info['status'] != 'connected':
        raise RuntimeError('Check Codex login and network')
    print('Connected host:', info.get('serverName'), flush=True)
    def paired():
        clients = request('remoteControl/client/list', {'environmentId': info['environmentId'], 'limit': 1}, timeout=4)
        return bool(clients['data'])
    try:
        report('connected' if paired() else 'pair')
    except (RuntimeError, KeyError):
        report('unverified')
    while p.poll() is None:
        try:
            client, _ = listener.accept()
        except socket.timeout:
            continue
        with client:
            client.settimeout(2)
            try:
                cmd = client.recv(32)
                if cmd == b'check':
                    status = request('remoteControl/status/read', timeout=3)
                    value = status['status']
                    if value == 'connected' and not paired():
                        value = 'pair'
                    report(value)
                    client.sendall(b'ok')
                    continue
                if cmd not in (b'pair', b'link'):
                    continue
                manual = cmd == b'pair'
                result = request('remoteControl/pairing/start', {'manualCode': manual})
                key = 'manualPairingCode' if manual else 'pairingCode'
                code = result.get(key)
                status = request('remoteControl/pairing/status', {key:code})
                if not status.get('claimed') and code:
                    client.sendall(json.dumps({'code': code}).encode())
            except (OSError, RuntimeError):
                continue
