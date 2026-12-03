"""Run the Data Studio server: python -m workbench.studio [--open FILE] [--port N] [--no-browser]."""
import argparse
import json
import os
import secrets
import sys
import urllib.request
from pathlib import Path

from ..core import rules
from . import server

RUNNING = rules.APP_DIR / 'studio_running.json'
LAST_PORT = rules.APP_DIR / 'studio_port.json'  # remembered so a window left open finds the app again
ROOT = Path(__file__).resolve().parents[2]


def code_fingerprint():
    """Changes whenever the app's Python files change (an update), so an older running engine is not reused."""
    import hashlib
    h = hashlib.sha1()
    for p in sorted((ROOT / 'workbench').rglob('*.py')):
        try:
            st = p.stat()
            h.update(f'{p.relative_to(ROOT).as_posix()}|{st.st_size}|{int(st.st_mtime)}\n'.encode())
        except OSError:
            pass
    return f'{server.VERSION}-{h.hexdigest()[:12]}'


def running_instance():
    """The url/token of a studio already running on this computer, if any."""
    try:
        info = json.loads(RUNNING.read_text(encoding='utf-8'))
        req = urllib.request.Request(info['url'] + 'api/ping', data=b'{}', headers={'X-DW-Token': info['token'], 'Content-Type': 'application/json'})
        urllib.request.urlopen(req, timeout=1.5).read()
        if info.get('code') != code_fingerprint():  # running an older version: stop it so the update takes effect
            print('An older Data Workbench engine is running; stopping it so the update takes effect.', flush=True)
            stop = urllib.request.Request(info['url'] + 'api/shutdown', data=b'{}', headers={'X-DW-Token': info['token'], 'Content-Type': 'application/json'})
            try:
                urllib.request.urlopen(stop, timeout=3).read()
            except Exception:
                pass
            import time
            time.sleep(1.0)
            return None
        return info
    except Exception:
        return None


def send_open(info, path):
    req = urllib.request.Request(info['url'] + 'api/open', data=json.dumps({'path': str(path)}).encode('utf-8'),
                                 headers={'X-DW-Token': info['token'], 'Content-Type': 'application/json'})
    try:
        urllib.request.urlopen(req, timeout=30).read()
    except Exception as exc:
        print('Could not open', path, '-', exc, file=sys.stderr)


def main(argv=None):
    parser = argparse.ArgumentParser(prog='workbench.studio', description='Data Workbench Studio')
    parser.add_argument('--open', action='append', default=[], help='CSV or Excel file to open')
    parser.add_argument('--port', type=int, default=0)
    parser.add_argument('--no-browser', action='store_true')
    parser.add_argument('--app-window', action='store_true', help='open in its own window and stop when it is closed')
    args = parser.parse_args(argv)
    existing = running_instance()
    if existing:
        for path in args.open:
            send_open(existing, path)
        if not args.no_browser:
            server.open_window(existing['url']) if args.app_window else __import__('webbrowser').open(existing['url'])
        print('Data Workbench is already running at ' + existing['url'])
        return 0
    studio = server.Studio()
    for path in args.open:
        try:
            result = studio.open_path(path)
            if 'choose_sheet' in result:
                studio.open_path(path, result['choose_sheet'][0])
        except Exception as exc:
            print('Could not open', path, '-', exc, file=sys.stderr)
    token = secrets.token_urlsafe(24)
    port = args.port
    if not port:
        # the same port as last time when it's free, so a window left open reconnects by itself after a restart
        try:
            port = int(json.loads(LAST_PORT.read_text(encoding='utf-8'))['port'])
        except (OSError, ValueError, KeyError, TypeError):
            port = 0

    def ready(url, token_, httpd):
        RUNNING.parent.mkdir(parents=True, exist_ok=True)
        try:
            LAST_PORT.write_text(json.dumps({'port': httpd.server_address[1]}), encoding='utf-8')
        except OSError:
            pass
        RUNNING.write_text(json.dumps({'url': url, 'token': token_, 'pid': os.getpid(), 'code': code_fingerprint()}), encoding='utf-8')

    try:
        server.serve(port, not args.no_browser, studio, token, ready, app_window=args.app_window)
    finally:
        try:
            if json.loads(RUNNING.read_text(encoding='utf-8')).get('pid') == os.getpid():
                RUNNING.unlink()
        except (OSError, ValueError):
            pass
    return 0


if __name__ == '__main__':
    sys.exit(main())
