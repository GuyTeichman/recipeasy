"""Serve the real Recipeasy app for the browser tests (#222): its API and the built web app on one port.

Started by conftest.py as its own process, on a temporary data dir and a free port (never 8000). It is the app
`recipeasy` serves, with one change: URL imports are fetched by the real fetcher over a mock transport that answers
every address with an invented page from `pages/`, or a photo drawn here, so no test reaches the network. With
`--model-reply`, the models are mocked at the `Extractor` `build_extractor` returns: the ones on this PC answer every
reading with that file's text (and what each step uses with nothing), and Claude is out of credits.
"""

import argparse
import io
import os
import re
import time
from dataclasses import dataclass, field
from fractions import Fraction
from functools import partial
from pathlib import Path

import httpx
import uvicorn
from PIL import Image, ImageDraw
from recipeasy.config import Settings
from recipeasy.domain import step_input_reading
from recipeasy.domain.extractor import ExtractionFailedError, ModelDocument, ModelReply, Price
from recipeasy.fetcher import fetch_image, fetch_page
from recipeasy.main import create_app
from recipeasy.providers.anthropic import NO_CREDITS
from recipeasy.services import readers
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


# The longest a held reading waits: a test that forgets to let it go still ends.
HOLD_S = 60


@dataclass
class InventedModel:
    """The models on this PC: they read every original as the reply they were given, never a network."""

    reply: str
    model: str
    text_model: str
    # While this file is there, a reading waits for it to go (#360): a test sees the review while the model reads.
    hold: Path | None = None
    provider: str = 'ollama'
    local: bool = True
    max_scan_pages: int = 10

    def installed(self) -> dict[str, int | None]:
        """The models a cook can choose from."""
        return {'gemma3:12b': 8_100_000_000, 'invented:7b': None, 'qwen2.5vl:7b': 6_000_000_000}

    def check(self, document: ModelDocument) -> None:
        """Takes every document."""

    def extract(self, document: ModelDocument) -> ModelReply:
        """The reply, whatever was sent; asked what each step uses (#484), it reads no step's, so the rules' stand."""
        if step_input_reading.is_task(document.task):
            return ModelReply(text='{"steps": [], "unused": []}', stop='end', model=self.text_model)
        deadline = time.monotonic() + HOLD_S
        while self.hold is not None and self.hold.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        return ModelReply(text=self.reply, stop='end', model=self.model)


@dataclass
class BrokeClaude:
    """Claude on an account with no credits: a reading fails, charged nothing."""

    model: str
    provider: str = 'anthropic'
    local: bool = False
    price: Price = field(default_factory=lambda: Price(Fraction(4), Fraction(20)))
    fallback_price: None = None
    max_pdf_pages: int = 100
    max_pdf_bytes: None = None

    def ready(self) -> None:
        """It has credentials."""

    def check(self, document: ModelDocument) -> None:
        """Takes every document."""

    def count_input_tokens(self, document: ModelDocument) -> int:
        """Some."""
        return 1_000

    def extract(self, document: ModelDocument) -> ModelReply:
        """Never read."""
        raise ExtractionFailedError('auth', NO_CREDITS)


def invented_readers(reply: str, default: str, hold: Path | None = None) -> None:
    """Have the app build these two in place of the real ones, and `default` read unless another is chosen."""
    os.environ['RECIPEASY_EXTRACT_PROVIDER'] = default

    def build(settings: Settings, provider: str) -> InventedModel | BrokeClaude:
        if provider == 'anthropic':
            return BrokeClaude(settings.anthropic_model)
        return InventedModel(reply, settings.ollama_model, settings.ollama_text_model, hold)

    readers.build_extractor = build


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, required=True)
    parser.add_argument('--port', type=int, required=True)
    parser.add_argument('--model-reply', type=Path, help="a file holding the model's reply to every reading")
    parser.add_argument(
        '--claude-default', action='store_true', help='Claude, out of credits, reads unless told not to'
    )
    parser.add_argument('--model-hold', type=Path, help='while this file is there, a reading on this PC waits')
    args = parser.parse_args()
    Settings.model_config['env_file'] = None  # never the developer's .env: see conftest.start_server
    if args.model_reply is not None:
        reply = args.model_reply.read_text(encoding='utf-8')
        invented_readers(reply, 'anthropic' if args.claude_default else 'ollama', args.model_hold)
    app = create_app(data_dir=args.data_dir, schedule_backups=False)
    site = {'resolve': lambda host, port: [PUBLIC], 'transport': httpx.MockTransport(invented_site)}
    app.state.fetch_page = partial(fetch_page, **site)
    app.state.fetch_image = partial(fetch_image, limits=PAGE_PHOTO_LIMITS, **site)
    uvicorn.run(app, host='127.0.0.1', port=args.port, log_level='warning')


if __name__ == '__main__':
    main()
