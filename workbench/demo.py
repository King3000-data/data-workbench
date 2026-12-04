"""Public demo server: the full Data Workbench in a browser, running only on the built-in made-up sample data.

    python -m workbench.demo            # listens on 0.0.0.0:$PORT (default 8000)

Each visitor gets a private workspace of their own (kept in memory and dropped after DW_DEMO_IDLE_MINUTES without
a request). Everything that reaches the server's files, settings or other programs is switched off by
``server.make_handler(..., demo=True)``: no uploads, no opening paths, no saving to disk, no plugins folder, no
server-side PDF. Reports come back as downloads. Settings, samples and the plugin folder live in a throwaway folder.

Environment:
    PORT                       port to listen on (hosts such as Render set it)
    DW_DEMO_MAX_SESSIONS       visitors kept at once; the longest-idle one makes room for a new one (default 12)
    DW_DEMO_IDLE_MINUTES       a visitor's workspace is dropped after this long without a request (default 30)
    DW_DEMO_MEMORY_MB          above this much memory, visitors idle for 2+ minutes are let go first (default 400)
    DW_DEMO_FRAME_ANCESTORS    sites allowed to show the demo in a frame (CSP frame-ancestors)
    DW_SQL_MEMORY_LIMIT        DuckDB memory cap per query (default 256MB here)
"""
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import urlparse, parse_qs
import gc
import json
import os
import secrets
import shutil
import sys
import tempfile
import threading
import time

# Before anything reads its settings location: a fresh, throwaway profile, never a real one.
DATA = Path(os.environ.get('DW_DEMO_DIR') or tempfile.mkdtemp(prefix='dw_demo_'))
os.environ['APPDATA'] = str(DATA)
os.environ.setdefault('DW_SQL_MEMORY_LIMIT', '256MB')
os.environ.setdefault('DW_SQL_THREADS', '2')

from .core import industries, rules, sample  # noqa: E402
from .studio import server  # noqa: E402

COOKIE = 'dw_demo'
MAX_TABLES = 12
MEMORY_MB = float(os.environ.get('DW_DEMO_MEMORY_MB') or 400)
FRAME_ANCESTORS = os.environ.get('DW_DEMO_FRAME_ANCESTORS', "'self' https://portfolio-jk-xi.vercel.app")
EXPIRED = {'error': 'This demo session ended after a while without use. Reload the page to start a fresh one.', 'expired': True}


def memory_mb():
    """This process's resident memory (Linux, where the demo is hosted); 0 where it can't be read."""
    try:
        with open('/proc/self/statm') as f:
            return int(f.read().split()[1]) * os.sysconf('SC_PAGE_SIZE') / 1048576
    except (OSError, ValueError, AttributeError, IndexError):
        return 0.0


class DemoStudio(server.Studio):
    """One visitor's studio, with a cap on open tables so one visitor can't use the memory meant for everyone."""

    def add(self, *args, **kwargs):
        if len(self.workspace.documents) >= MAX_TABLES:
            raise server.ApiError(f'The demo keeps up to {MAX_TABLES} tables open at once. Close one (the × on its tab) to open another.')
        return super().add(*args, **kwargs)


class Session:
    def __init__(self, folder, studio, token, handler):
        self.folder, self.studio, self.token, self.handler = folder, studio, token, handler
        self.seen = time.time()


class Sessions:
    """Visitors' workspaces, by token. Bounded in number and idle time, so memory stays bounded."""

    def __init__(self, root, limit=12, idle=30 * 60):
        self.root = Path(root)
        self.limit, self.idle = max(1, int(limit)), float(idle)
        self.lock = threading.Lock()
        self.items = {}

    def get(self, token):
        if not token:
            return None
        with self.lock:
            s = self.items.get(token)
            if s is not None:
                s.seen = time.time()
            return s

    def create(self):
        token = secrets.token_urlsafe(24)
        folder = self.root / 'sessions' / secrets.token_hex(8)
        (folder / 'work').mkdir(parents=True)
        studio = DemoStudio(recipes_path=folder / 'workflows.json', upload_dir=folder / 'work')
        studio.warming = True  # warmed once for everyone at start-up
        handler = type('DemoSessionHandler', (DemoHeaders, server.make_handler(studio, token, demo=True)), {})
        session = Session(folder, studio, token, handler)
        with self.lock:
            dropped = self._expired()
            while len(self.items) >= self.limit:  # room for the newcomer: the visitor idle the longest goes
                oldest = min(self.items.values(), key=lambda x: x.seen)
                dropped.append(self.items.pop(oldest.token))
            if memory_mb() > MEMORY_MB:  # running short: visitors who stepped away make room first
                idle = sorted((x for x in self.items.values() if time.time() - x.seen > 120), key=lambda x: x.seen)
                dropped.extend(self.items.pop(x.token) for x in idle[:max(1, len(idle) // 2)])
            self.items[token] = session
        self._drop(dropped)
        return session

    def sweep(self):
        with self.lock:
            dropped = self._expired()
        self._drop(dropped)

    def _expired(self):
        now = time.time()
        gone = [t for t, s in self.items.items() if now - s.seen > self.idle]
        return [self.items.pop(t) for t in gone]

    @staticmethod
    def _drop(sessions):
        for s in sessions:
            s.studio.workspace.documents.clear()
            s.studio.models.clear()
            s.studio.next_models.clear()
            shutil.rmtree(s.folder, ignore_errors=True)
        if sessions:
            gc.collect()

    def __len__(self):
        return len(self.items)


class DemoHeaders:
    """Mixed into every response: browser hardening, plus the visitor's session cookie when one was just made."""
    set_cookie = None

    def end_headers(self):
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'same-origin')
        self.send_header('Content-Security-Policy', f'frame-ancestors {FRAME_ANCESTORS}')
        if self.set_cookie:
            secure = '; Secure' if self.headers.get('X-Forwarded-Proto', '') == 'https' else ''
            self.send_header('Set-Cookie', f'{COOKIE}={self.set_cookie}; Path=/; HttpOnly; SameSite=Lax{secure}')
        super().end_headers()


def make_router(sessions):
    static = type('DemoStaticHandler', (DemoHeaders, server.make_handler(None, secrets.token_urlsafe(24), demo=True)), {})

    class Router(DemoHeaders, BaseHTTPRequestHandler):
        """Finds the visitor's own studio and hands the request to its handler (same request, that studio's class)."""
        server_version = 'DataWorkbench/' + server.VERSION
        timeout = 120  # a connection that stalls is closed instead of holding a thread

        def log_message(self, fmt, *args):
            pass

        def handle_one_request(self):
            try:
                super().handle_one_request()
            except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
                self.close_connection = True

        def reply(self, status, payload, ctype='application/json; charset=utf-8'):
            body = payload if isinstance(payload, bytes) else json.dumps(payload).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)

        def cookie(self):
            try:
                jar = SimpleCookie(self.headers.get('Cookie') or '')
                return jar[COOKIE].value if COOKIE in jar else None
            except Exception:
                return None

        def hand_to(self, cls, method, set_cookie=None):
            self.__class__ = cls
            self.set_cookie = set_cookie
            return getattr(self, method)()

        def do_HEAD(self):
            path = urlparse(self.path).path
            self.reply(200 if path in ('/', '/healthz') else 404, b'', 'text/plain')

        def do_GET(self):
            url = urlparse(self.path)
            if url.path == '/healthz':
                return self.reply(200, b'ok', 'text/plain')
            if url.path in ('/', '/index.html'):  # the same visitor keeps their workspace across reloads
                session = sessions.get(self.cookie())
                fresh = session is None
                if fresh:
                    session = sessions.create()
                return self.hand_to(session.handler, 'do_GET', session.token if fresh else None)
            if url.path.startswith('/static/'):
                return self.hand_to(static, 'do_GET')
            if url.path == '/api/download':
                session = sessions.get(parse_qs(url.query).get('token', [''])[0])
                if session is None:
                    return self.reply(403, EXPIRED)
                return self.hand_to(session.handler, 'do_GET')
            return self.reply(404, {'error': 'Not found'})

        def do_POST(self):
            url = urlparse(self.path)
            token = self.headers.get('X-DW-Token') or parse_qs(url.query).get('token', [''])[0]
            session = sessions.get(token)
            if session is None:
                return self.reply(403, EXPIRED)
            return self.hand_to(session.handler, 'do_POST')

    return Router


def prepare_samples():
    """Write every sample dataset once, before any visitor arrives (so two first visits never write the same files)."""
    folder = rules.APP_DIR / 'Sample data'
    sample.write(folder)
    for kind in industries.INDUSTRIES:
        industries.write(kind, folder)


def main(argv=None):
    port = int(os.environ.get('PORT') or 8000)
    sessions = Sessions(DATA, int(os.environ.get('DW_DEMO_MAX_SESSIONS') or 12), 60 * float(os.environ.get('DW_DEMO_IDLE_MINUTES') or 30))
    prepare_samples()
    threading.Thread(target=server.warm_up, daemon=True).start()

    def sweep():
        while True:
            time.sleep(60)
            sessions.sweep()
    threading.Thread(target=sweep, daemon=True).start()
    httpd = ThreadingHTTPServer(('0.0.0.0', port), make_router(sessions))
    httpd.daemon_threads = True
    print(f'Data Workbench public demo (sample data only) on port {port}', flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
