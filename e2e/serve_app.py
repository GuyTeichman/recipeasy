"""Serve the real Recipeasy app for the browser tests (#222): its API and the built web app on one port.

Started by conftest.py as its own process, on a temporary data dir and a free port (never 8000). It is the app
`recipeasy` serves, with one change: URL imports are fetched by the real fetcher over a mock transport that answers
every address with an invented page from `pages/`, or a photo drawn here, so no test reaches the network. With
`--model-reply`, the model is mocked at the `Extractor` `build_extractor` returns: a local one that answers every
reading with that file's text.
"""

import argparse
import io
import re
from dataclasses import dataclass
from functools import partial
from pathlib import Path

import httpx
import uvicorn
from PIL import Image, ImageDraw
from recipeasy.config import Settings
from recipeasy.domain.extractor import ModelDocument, ModelReply
from recipeasy.fetcher import fetch_image, fetch_page
from recipeasy.main import create_app
from recipeasy.services.photo_suggestion import PAGE_PHOTO_LIMITS

PAGES = Path(__file__).parent / 'pages'
PUBLIC = '93.184.216.34'  # what every host name resolves to, so the fetcher's public-address check passes


def invented_site(request: httpx.Request) -> httpx.Response:
    """`https://<any host>/<name>` is `pages/<name>.html`; `/<six hex digits>.png` a disc drawn in that colour."""
    if drawn := re.fullmatch(r'/([0-9a-f]{6})\.png', request.url.path):
        image, out = Image.new('RGB', (480, 360), '#efe6d8'), io.BytesIO()
        ImageDraw.Draw(image).ellipse((90, 30, 390, 330), fill=f'#{drawn[1]}', outline='#8a7a66', width=8)
        image.save(out, 'PNG')
        return httpx.Response(200, headers={'content-type': 'image/png'}, stream=httpx.ByteStream(out.getvalue()))
    page = PAGES / f'{request.url.path.strip("/")}.html'
    if page.parent != PAGES or not page.is_file():
        return httpx.Response(404)
    body = httpx.ByteStream(page.read_bytes())
    return httpx.Response(200, headers={'content-type': 'text/html; charset=utf-8'}, stream=body)


@dataclass
class InventedModel:
    """A local model (nothing is charged) that reads every original as the reply it was given: never a network."""

    reply: str
    provider: str = 'ollama'
    model: str = 'invented-model'
    local: bool = True

    def check(self, document: ModelDocument) -> None:
        """Takes every document."""

    def extract(self, document: ModelDocument) -> ModelReply:
        """The reply, whatever was sent."""
        return ModelReply(text=self.reply, stop='end', model=self.model)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, required=True)
    parser.add_argument('--port', type=int, required=True)
    parser.add_argument('--model-reply', type=Path, help="a file holding the model's reply to every reading")
    args = parser.parse_args()
    Settings.model_config['env_file'] = None  # never the developer's .env: see conftest.start_server
    app = create_app(data_dir=args.data_dir, schedule_backups=False)
    site = {'resolve': lambda host, port: [PUBLIC], 'transport': httpx.MockTransport(invented_site)}
    app.state.fetch_page = partial(fetch_page, **site)
    app.state.fetch_image = partial(fetch_image, limits=PAGE_PHOTO_LIMITS, **site)
    if args.model_reply is not None:
        app.state.extractor = InventedModel(args.model_reply.read_text(encoding='utf-8'))
    uvicorn.run(app, host='127.0.0.1', port=args.port, log_level='warning')


if __name__ == '__main__':
    main()
