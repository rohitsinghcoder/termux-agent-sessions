"""Codex stdio adapter with a private socket for pairing and status queries."""
import json
import queue
import socket
import subprocess
import threading
import time

STARTUP_SECONDS = 45
RPC_SECONDS = 12
CHECK_SECONDS = 3
LIST_SECONDS = 4
CHECK_TIMEOUT = CHECK_SECONDS + LIST_SECONDS + 2
PAIR_TIMEOUT = RPC_SECONDS * 2 + 2


def serve(folder, report):
    with subprocess.Popen(['codex', 'app-server', '--stdio'], text=True, errors='replace',
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
        try:
            run(process, folder / 'pair.sock', report)
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()


def run(process, path, report):
    replies = queue.Queue()
    closed = threading.Event()
    serial = 0

    def read():
        try:
            for line in process.stdout:
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(event, dict):
                    continue
                if 'method' not in event and 'id' in event:
                    replies.put(event)
                elif str(event.get('method', '')).startswith('remoteControl/'):
                    params = event.get('params')
                    state = params.get('status') if isinstance(params, dict) else None
                    if state in ('connecting', 'errored', 'disabled'):
                        report(state)
        finally:
            closed.set()
            replies.put(None)

    threading.Thread(target=read, daemon=True).start()
    startup_deadline = time.monotonic() + STARTUP_SECONDS

    def send(obj):
        if closed.is_set():
            raise RuntimeError('Codex closed its output stream')
        print(json.dumps(obj), file=process.stdin, flush=True)

    def request(method, params=None, timeout=RPC_SECONDS):
        nonlocal serial
        serial += 1
        deadline = time.monotonic() + timeout
        if startup_deadline is not None:
            deadline = min(deadline, startup_deadline)
        send(dict(id=serial, method=method, params=params))
        while True:
            try:
                reply = replies.get(timeout=max(0, deadline - time.monotonic()))
            except queue.Empty:
                raise RuntimeError(f'Codex timed out during {method}') from None
            if reply is None:
                raise RuntimeError('Codex closed its output stream')
            if reply['id'] != serial:
                continue
            if 'error' in reply:
                error = reply['error']
                message = error.get('message') if isinstance(error, dict) else None
                raise RuntimeError(str(message or f'Codex rejected {method}'))
            if not isinstance(reply.get('result'), dict):
                raise RuntimeError(f'Invalid Codex response to {method}')
            return reply['result']

    request('initialize', dict(clientInfo=dict(name='termux_remote', version='1.0'),
                               capabilities=dict(experimentalApi=True)))
    send({'method': 'initialized'})
    info = request('remoteControl/enable', {'ephemeral': True})
    while info.get('status') == 'connecting' and time.monotonic() < startup_deadline:
        time.sleep(.4)
        info = request('remoteControl/status/read')
    if info.get('status') != 'connected':
        raise RuntimeError('Check Codex login and network')

    def connection_state(status):
        state = status.get('status')
        if state != 'connected':
            return state if state in ('disabled', 'connecting', 'errored') else 'unverified'
        env_id = status.get('environmentId') or info.get('environmentId')
        if not env_id:
            return 'unverified'
        try:
            clients = request('remoteControl/client/list', {'environmentId': env_id, 'limit': 1},
                              timeout=LIST_SECONDS)
        except RuntimeError:
            return 'unverified'
        if not isinstance(clients.get('data'), list):
            return 'unverified'
        return 'connected' if clients['data'] else 'pair'

    def handle(cmd):
        if cmd == b'check':
            status = request('remoteControl/status/read', timeout=CHECK_SECONDS)
            report(connection_state(status))
            return b'ok'
        if cmd not in (b'link', b'pair'):
            raise RuntimeError('Unknown Codex request')
        manual = cmd == b'pair'
        result = request('remoteControl/pairing/start', {'manualCode': manual})
        key = 'manualPairingCode' if manual else 'pairingCode'
        code = result.get(key)
        if not isinstance(code, str) or not code.strip():
            raise RuntimeError('Codex returned no pairing code. Request a new one.')
        try:
            status = request('remoteControl/pairing/status', {key: code})
        except RuntimeError as exc:
            raise RuntimeError(str(exc).replace(code, '[redacted]')) from None
        if status.get('claimed') is not False:
            raise RuntimeError('Pairing code unavailable or already used. Request a new one.')
        return json.dumps({'code': code}).encode()

    initial = connection_state(info)
    startup_deadline = None
    if closed.is_set():
        raise RuntimeError('Codex closed during startup')
    # The session manager removes the old path under its lifecycle lock.
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(str(path))
        listener.listen(2)
        listener.settimeout(.5)
        print('Connected host:', info.get('serverName'), flush=True)
        report(initial)
        while process.poll() is None and not closed.is_set():
            try:
                client, _ = listener.accept()
            except socket.timeout:
                continue
            with client:
                client.settimeout(2)
                try:
                    try:
                        data = handle(client.recv(32))
                    except RuntimeError as exc:
                        data = json.dumps({'error': str(exc)[:240]}).encode()
                    client.sendall(data)
                except OSError:
                    # Client disconnected or stopped reading. EOF on Codex is fatal.
                    if closed.is_set():
                        break
    raise RuntimeError('Codex app server disconnected. Restart Codex.')
