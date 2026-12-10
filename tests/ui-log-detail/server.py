"""Local log-detail fixture: only its data and route allowlist are test-owned."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
from urllib.parse import urlsplit


READS = {'/api/auth', '/api/license', '/api/changelog', '/api/campaign/status', '/api/stream'}
EVENT = 'Fixture event: visible at both detail levels.'
DETAIL = 'Fixture detail: visible only in verbose logs.'


def main():
    # Never import client code or launch a browser outside the runner's sandbox.
    if (os.readlink('/proc/self/ns/net') == os.environ['HOST_NETNS']
            or [name for _, name in socket.if_nameindex()] != ['lo']
            or os.environ['HOME'] != '/home/qa' or os.environ['NIMBUS_DATA_ROOT'] != '/state'
            or any(var in os.environ for var in ('DISPLAY', 'WAYLAND_DISPLAY', 'DBUS_SESSION_BUS_ADDRESS'))):
        raise RuntimeError('A fresh, loopback-only sandbox is required')
    if {entry.name for entry in Path('/checks').iterdir()} != {'server.py', 'preference.mjs'}:
        raise RuntimeError('The sandbox must mount exactly the two fixture scripts')
    print('Isolation: private network namespace; lo only; synthetic HOME and data root.', flush=True)
    state = Path('/state/config.json')
    synthetic = json.dumps({'license_key': '', 'phone_access': False, 'proxy_enabled': False})
    with state.open('x', encoding='utf-8') as f:
        f.write(synthetic)
    sys.path.insert(0, '/app')
    from main import Handler, build_server
    from modules import eventlog

    denied = []

    class ReadsOnly(Handler):
        def parse_request(self):
            if not super().parse_request():
                return False
            path = urlsplit(self.path).path
            static = path in ('/', '/favicon.svg', '/theme.js') or path.startswith('/assets/')
            if self.command == 'GET' and (static or path in READS):
                return True
            denied.append((self.command, path))
            self.send_error(405, 'Outside read-only fixture scope')
            return False

    # The standard client server, including its startup hooks, lives inside the network namespace.
    with build_server(port=8740, host='127.0.0.1') as server:
        server.RequestHandlerClass = ReadsOnly
        eventlog.say(EVENT, source='fixture')
        eventlog.add(DETAIL, source='fixture')
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            subprocess.run(['node', sys.argv[1], f'http://127.0.0.1:{server.server_port}',
                            EVENT, DETAIL], check=True, timeout=60)
        finally:
            server.shutdown()
            worker.join()
    if denied or state.read_text(encoding='utf-8') != synthetic:
        raise AssertionError(f'Unexpected request or local settings write: {denied!r}')
    print('PASS: only allowlisted GETs; synthetic server config unchanged.', flush=True)


if __name__ == '__main__':
    main()
