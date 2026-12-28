"""The server down behind a proxy that still answers for it, with an empty 502, as `tailscale serve` does.

The app takes that as offline: the service worker answers from the saved copy, and once the server is back the page
reads everything again. Only a real worker, behind a real proxy, shows the whole of it.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread

import httpx
import pytest
from playwright.sync_api import Page, expect

from conftest import Server
from test_offline_draft import wait_until_answered_offline

SKIPPED = {'connection', 'content-encoding', 'content-length', 'date', 'server', 'transfer-encoding'}

# A PUT says every field, the empty ones too.
BLANK = (
    *('description', 'yield_quantity', 'yield_unit', 'yield_label', 'work_time_s', 'total_time_s', 'complexity'),
    *('tin_size', 'servings_low', 'servings_high', 'measured_weight_g', 'source', 'region'),
)
BLANK_STEP = ('duration_s', 'temperature', 'temperature_unit')


@dataclass
class Proxy:
    """A proxy in front of `server`: its address, and whether it finds the server down.

    While `variants_sent` is set to an event, an answer listing a recipe's variants waits for it.
    """

    url: str
    server: Server
    down: bool = False
    variants_sent: Event | None = None


@pytest.fixture
def proxy(server) -> Iterator[Proxy]:
    class Handler(BaseHTTPRequestHandler):
        def answer(self) -> None:
            body = self.rfile.read(int(self.headers.get('content-length', 0)))
            if state.down:
                response = httpx.Response(502)
            else:
                # Without the page's origin, which is the proxy's: the server refuses a POST from any but its own.
                sent = {k: v for k, v in self.headers.items() if k.lower() not in ('host', 'connection', 'origin')}
                response = httpx.request(self.command, server.url + self.path, content=body, headers=sent)
                if state.variants_sent is not None and self.path.endswith('/variants'):
                    state.variants_sent.wait(5)
            try:
                self.send_response(response.status_code)
                for name, value in response.headers.items():
                    if name.lower() not in SKIPPED:
                        self.send_header(name, value)
                self.send_header('content-length', str(len(response.content)))
                self.end_headers()
                self.wfile.write(response.content)
            except ConnectionError:
                pass  # the page moved on

        do_GET = do_POST = do_PUT = do_DELETE = answer

        def log_message(self, *args) -> None:
            """Quiet."""

    listener = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    state = Proxy(f'http://127.0.0.1:{listener.server_port}', server)
    thread = Thread(target=listener.serve_forever, daemon=True)
    thread.start()
    yield state
    listener.shutdown()
    listener.server_close()
    thread.join()


def test_a_502_from_the_proxy_shows_the_saved_recipe_and_the_fresh_one_once_back(page: Page, proxy: Proxy):
    recipe = {'title': 'Invented oat squares', 'notes': 'Keep in a tin.', 'steps': [{'text': 'Bake until golden.'}]}
    created = proxy.server.api.post('/api/recipes', json=recipe).json()
    path = f'/recipes/{created["id"]}'
    page.goto(proxy.url)
    wait_until_answered_offline(page, '/api/units')  # saved last

    proxy.down = True
    page.goto(proxy.url + path)
    banner = page.locator('.offline-banner')
    expect(banner).to_contain_text('Offline.')
    expect(page.get_by_role('heading', name='Invented oat squares')).to_be_visible()
    expect(page.get_by_text('Bake until golden.')).to_be_visible()

    # A new variant does not start from the saved copy, which may not be the base as the server has it.
    page.goto(f'{proxy.url}{path}/variants/new')
    expect(page.get_by_text('Could not load the recipe.')).to_be_visible()
    expect(page.get_by_label('Variant name')).to_have_count(0)
    page.goto(proxy.url + path)
    expect(page.get_by_text('Bake until golden.')).to_be_visible()

    # The recipe is changed meanwhile, straight on the server.
    step = dict.fromkeys(BLANK_STEP) | {
        'text': 'Bake until deep brown.',
        'input_lines': [],
        'input_steps': [],
        'portions': [],
    }
    changed = dict.fromkeys(BLANK) | recipe | {'region_inferred': True, 'lines': [], 'tags': [], 'steps': [step]}
    put = proxy.server.api.put(f'/api/recipes/{created["id"]}', json=changed)
    assert put.status_code == 200, put.text
    proxy.down = False
    # What makes the app ask at once whether the server is back; it also asks by itself every 30 s.
    page.evaluate("window.dispatchEvent(new Event('online'))")
    expect(banner).to_have_count(0)
    expect(page.get_by_text('Bake until deep brown.')).to_be_visible()
    expect(page.get_by_text('Bake until golden.')).to_have_count(0)

    page.goto(f'{proxy.url}{path}/variants/new')
    expect(page.get_by_label('Variant name')).to_be_visible()
    expect(page.get_by_text('Bake until deep brown.')).to_be_visible()


def test_a_shopping_list_stays_usable_when_reading_it_again_gets_no_answer(page: Page, proxy: Proxy):
    """A phone woken in the shop, the server out of reach (#380): the list is not in the offline copy."""
    api = proxy.server.api
    sugar = api.post('/api/ingredients', json={'name': 'Test sugar'}).json()['id']
    lines = [{'ingredient_id': sugar, 'quantity_text': '150', 'unit': 'g'}]
    recipe = api.post('/api/recipes', json={'title': 'Invented oat squares', 'lines': lines}).json()['id']
    page.goto(proxy.url)
    wait_until_answered_offline(page, '/api/units')
    proxy.variants_sent = Event()
    page.goto(f'{proxy.url}/shopping-list?r={recipe}')
    tick = page.get_by_role('checkbox', name='Test sugar')
    expect(tick).to_be_visible()
    page.get_by_role('button', name='Make it my list').click()  # opened by its address: ticked once it is mine (#472)
    expect(tick).to_be_enabled()

    proxy.down = True
    page.evaluate("window.dispatchEvent(new Event('visibilitychange'))")  # the app is looked at again
    alert = page.get_by_role('alert').filter(has_text='the list')
    expect(alert).to_have_text('Could not update the list; showing it as last loaded.')
    # An answer from before the server went, only now here, does not say that it is back. Taken for that, it had
    # everything read again at once, and the list then waited out the gap before the next time (10 s) once it was.
    with page.expect_response(lambda response: response.url.endswith('/variants') and response.from_service_worker):
        proxy.variants_sent.set()
    settings = page.locator('.list-settings')
    expect(settings).not_to_have_attribute('open', '')
    expect(page.get_by_role('button', name='Copy as text')).to_be_visible()
    expect(page.get_by_role('button', name='Print')).to_be_visible()
    tick.click()
    expect(page.get_by_text('0 left to buy')).to_be_visible()

    proxy.down = False
    page.evaluate("window.dispatchEvent(new Event('online'))")
    expect(alert).to_have_count(0)
    expect(settings).not_to_have_attribute('open', '')
    expect(tick).to_be_checked()
