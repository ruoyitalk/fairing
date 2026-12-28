"""Internal book processing for Shuying. The web listener serves only redirects and health."""
from contextlib import asynccontextmanager, contextmanager
import asyncio
import os
import re
from pathlib import Path
import socket
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
import uvicorn

from . import bookmarks, content, orders, store

ROOT = '/cinema/reading'
PAGES = ('/', '/search', '/shelf', '/articles', '/weekly', '/requests')


def private_app():
    """Mount only the content API. No second login, sessions, callback or publisher routes."""
    bookmarks.setup()
    content.ratings.setup()
    inner = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)
    inner.include_router(content.api)
    inner.mount(content.ASSETS, StaticFiles(directory=content.PUBLIC), name="assets")
    page = content.PAGE

    def home():
        return HTMLResponse(page, headers={'Cache-Control':'private, no-store'})

    for path in PAGES:
        if path != '/requests':
            inner.add_api_route(path, home, methods=['GET', 'HEAD'])
    return inner


class LocalServer(uvicorn.Server):
    # The outer server owns process signals and graceful shutdown.
    @contextmanager
    def capture_signals(self):
        yield

    def install_signal_handlers(self):
        pass


@asynccontextmanager
async def serve_private(path):
    """Only the dedicated directory is shared with the Go service. Never listen on TCP."""
    if path.is_socket():
        # Refuse to unlink a live socket, including one owned by an earlier release.
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
            probe.settimeout(2)
            try:
                probe.connect(str(path))
            except ConnectionRefusedError:
                path.unlink()
            else:
                raise RuntimeError('Another reader is active')
    if path.exists() or path.is_symlink():
        raise RuntimeError('Unexpected socket path')
    server = LocalServer(uvicorn.Config(private_app(), lifespan='off', access_log=False,
                                        proxy_headers=False, server_header=False, log_level='warning',
                                        timeout_graceful_shutdown=8))
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.bind(str(path))
        inode = path.stat().st_ino
        task = None
        try:
            path.chmod(0o660)
            sock.listen(64)
            sock.setblocking(False)
            task = asyncio.create_task(server.serve(sockets=[sock]))
            for _ in range(100):
                if task.done():
                    await task
                    raise RuntimeError('Reader stopped during startup')
                if server.started:
                    break
                await asyncio.sleep(.04)
            if not server.started:
                raise RuntimeError('Reader was not ready')
            # No network, no database writes. Build private previews lazily.
            content.previews.start()
            yield task
        finally:
            server.should_exit = True
            try:
                if task:
                    await asyncio.wait_for(task, 12)
            finally:
                if path.is_socket() and path.stat().st_ino == inode:
                    path.unlink()


def public_app(path, destination):
    url = urlsplit(destination)
    if (not re.fullmatch(r'https://[a-z0-9.-]+', destination) or not url.hostname
            or any(not part or part.startswith('-') or part.endswith('-') for part in url.hostname.split('.'))):
        raise RuntimeError('Invalid Shuying origin')

    @asynccontextmanager
    async def life(app):
        async with serve_private(path) as service:
            with orders.running():
                app.state.engine = service
                yield

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=life, redirect_slashes=False)

    @app.middleware('http')
    async def boundary(req: Request, _):
        # Do not forward a stale login, private path, query parameters or other user input.
        original = req.url.path
        if req.method not in ('GET', 'HEAD'):
            result = Response(status_code=404)
        elif original in ('/health', '/_stcore/health'):
            working = not app.state.engine.done() and path.is_socket()
            with store.db() as db:
                working = working and db.execute('SELECT 1 FROM files LIMIT 1').fetchone() is not None
            result = JSONResponse({'status': 'ok' if working else 'unavailable'}, status_code=200 if working else 503)
        elif original in PAGES or original in ('/login', '/oauth2callback'):
            target = original if original in PAGES else '/'
            page = '/cinema/requests?scope=books' if target == '/requests' else ROOT + target
            result = RedirectResponse(destination + page, status_code=302)
        else:
            result = Response(status_code=404)
        result.headers['Referrer-Policy'] = 'no-referrer'
        result.headers['Cache-Control'] = 'no-store'
        return result
    return app


def create():
    origin = os.environ['SHUYING_ORIGIN']
    return public_app(Path('/run/shuying/content.sock'), origin)
