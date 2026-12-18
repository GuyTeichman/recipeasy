"""Serve the built web app (web/dist) beside the API, so one process is the whole of Recipeasy (#50)."""

import re
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from starlette.types import Receive, Scope, Send

# Backend paths: the API and FastAPI's own pages. An unknown one is a 404, never the app shell; the service
# worker's navigation denylist (web/src/sw.ts) names the same paths.
_BACKEND = re.compile(r'^(api|docs|redoc|openapi\.json)(/|$)')

# Set here rather than guessed: on Windows, mimetypes reads the registry, which can say text/plain for .js, and a
# browser refuses to run a module script served as that.
_MEDIA_TYPES = {
    '.html': 'text/html; charset=utf-8',
    '.js': 'text/javascript; charset=utf-8',
    '.mjs': 'text/javascript; charset=utf-8',
    '.css': 'text/css; charset=utf-8',
    '.json': 'application/json',
    '.webmanifest': 'application/manifest+json',
    '.svg': 'image/svg+xml',
    '.png': 'image/png',
    '.ico': 'image/x-icon',
    '.woff2': 'font/woff2',
}

# Vite names everything under assets/ by its content hash, so a file there never changes; anything else (the shell,
# the service worker, the manifest, icons) keeps its name across releases and must be revalidated.
_IMMUTABLE = {'Cache-Control': 'public, max-age=31536000, immutable'}
_REVALIDATE = {'Cache-Control': 'no-cache'}
# No page or file of the app has a path this long; a longer one is refused before it reaches the file system.
_MAX_PATH = 1024


def install(app: FastAPI, dist: Path) -> None:
    """Serve files from `dist`, and its index.html for any other page, where no API route matched."""
    dist = dist.resolve()
    index = dist / 'index.html'

    def response_for(path: str) -> FileResponse:
        # A NUL byte, or a name too long for the file system, is no file and no page of the app.
        if _BACKEND.match(path) or '\x00' in path or len(path) > _MAX_PATH:
            raise HTTPException(status_code=404, detail='Not Found')
        try:
            file = (dist / path).resolve()
            found = bool(path) and file.is_relative_to(dist) and file.is_file()
        except OSError:
            # Any other name this file system refuses (a part over 255 bytes on Linux): not a file here.
            found = False
        if found:
            headers = _IMMUTABLE if file.is_relative_to(dist / 'assets') else _REVALIDATE
            return FileResponse(file, media_type=_MEDIA_TYPES.get(file.suffix.lower()), headers=headers)
        if Path(path).suffix:
            # A missing file, such as an old release's hashed script: the shell in its place would be run as code.
            raise HTTPException(status_code=404, detail='Not Found')
        # A client route (/recipes/12): the app shell, whose router draws the page.
        return FileResponse(index, media_type=_MEDIA_TYPES['.html'], headers=_REVALIDATE)

    async def web_app(scope: Scope, receive: Receive, send: Send) -> None:
        if scope['type'] != 'http' or scope['method'] not in ('GET', 'HEAD'):
            raise HTTPException(status_code=404, detail='Not Found')
        await response_for(scope['path'].lstrip('/'))(scope, receive, send)

    # The router's default runs only when no route matched, after its own 405 for a wrong method and its redirect
    # for a trailing slash; a catch-all route would match first and swallow both. Not a route, so not in the schema.
    app.router.default = web_app
