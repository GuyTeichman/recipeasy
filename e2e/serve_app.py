"""Serve the real Recipeasy app for the browser tests (#222): its API and the built web app on one port.

Started by conftest.py as its own process, on a temporary data dir and a free port (never 8000). It is the app
`recipeasy` serves, with one change: URL imports are fetched by the real fetcher over a mock transport that answers
every address with an invented page from `pages/`, so no test reaches the network.
"""

import argparse
from functools import partial
from pathlib import Path

import httpx
import uvicorn
from recipeasy.fetcher import fetch_page
from recipeasy.main import create_app

PAGES = Path(__file__).parent / 'pages'
PUBLIC = '93.184.216.34'  # what every host name resolves to, so the fetcher's public-address check passes


def invented_site(request: httpx.Request) -> httpx.Response:
    """`https://<any host>/<name>` is `pages/<name>.html`."""
    page = PAGES / f'{request.url.path.strip("/")}.html'
    if page.parent != PAGES or not page.is_file():
        return httpx.Response(404)
    body = httpx.ByteStream(page.read_bytes())
    return httpx.Response(200, headers={'content-type': 'text/html; charset=utf-8'}, stream=body)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, required=True)
    parser.add_argument('--port', type=int, required=True)
    args = parser.parse_args()
    app = create_app(data_dir=args.data_dir, schedule_backups=False)
    app.state.fetch_page = partial(
        fetch_page, resolve=lambda host, port: [PUBLIC], transport=httpx.MockTransport(invented_site)
    )
    uvicorn.run(app, host='127.0.0.1', port=args.port, log_level='warning')


if __name__ == '__main__':
    main()
