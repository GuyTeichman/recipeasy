"""The review while a model reads the import, as a background job (#360): it says so, holds the form, survives a
reload, and shows the draft once the reading ends; a failed one says why, with "Try again"."""

import json
import re
import time

from PIL import Image
from playwright.sync_api import Page, expect

from test_choose_reader import CARD


def photo_import(server, tmp_path) -> dict:
    photo = tmp_path / 'card.png'
    Image.new('RGB', (300, 400), '#efe6d8').save(photo)
    with photo.open('rb') as file:
        return server.api.post('/api/imports/file', files={'file': ('card.png', file, 'image/png')}).json()


def held(page: Page) -> bool:
    """Whether the review's form is out of reach (inert) now."""
    return page.get_by_label('Title').evaluate("element => element.closest('[inert]') !== null")


def wait_until_running(server, path: str, seconds: float = 10) -> None:
    """Wait for the import's reading to run (#570): the page says so on the click, before the request lands and the
    worker takes the queued job up, so only never asked yet (None) or 'queued' may come before it."""
    deadline = time.monotonic() + seconds
    while (state := server.api.get(f'{path}/reading').json()['state']) != 'running':
        assert state in (None, 'queued'), f'the reading went {state!r} before running'
        assert time.monotonic() < deadline, f'the reading was still {state!r} after {seconds} s'
        time.sleep(0.05)


def test_the_review_follows_a_reading_through_a_reload_and_shows_its_draft(page: Page, start, tmp_path):
    reply, hold = tmp_path / 'reply.json', tmp_path / 'hold'
    reply.write_text(json.dumps({'recipes': [CARD], 'source_language': None}), encoding='utf-8')
    hold.touch()  # the model on this PC answers only once this is gone
    server = start(model_reply=reply, model_hold=hold)
    job = photo_import(server, tmp_path)
    path = f'/api/imports/{job["id"]}'

    page.goto(f'{server.url}/imports/{job["id"]}')
    page.get_by_role('button', name='Read with the local model').click()
    status = page.get_by_text('Reading on this PC… this can take several minutes.')
    expect(status).to_be_visible()
    expect(page.get_by_text('You can leave this page meanwhile')).to_be_visible()
    expect(page.get_by_role('button', name='Read with the local model')).to_be_disabled()
    assert held(page)
    wait_until_running(server, path)
    # Edited elsewhere meanwhile: refused, the import is the reading's until it ends.
    refused = server.api.put(f'{path}/draft', json={'title': 'Typed elsewhere', 'lines': [], 'steps': []})
    assert (refused.status_code, refused.json()['code']) == (409, 'import_reading')

    # Another use of the model meanwhile is refused, saying what holds it and since when, with a way to it (#583).
    made = server.api.post('/api/recipes', json={'title': 'Invented toast', 'steps': [{'text': 'Toast.'}]})
    assert made.status_code == 201, made.text
    page.goto(f'{server.url}/suggest-tags')
    page.get_by_role('button', name='Suggest tags with the local model').click()
    busy = page.get_by_role('alert')
    # However long the reading has gone on by then: under a minute as a rule, a minute or more on a slow runner.
    started = r'started (just now|\d+ minutes? ago)'
    expect(busy).to_contain_text(
        re.compile(rf'The model is reading “card\.png”, {started}\. Try again when it is done\.')
    )
    busy.get_by_role('link', name='Open the import being read').click()
    expect(page).to_have_url(f'{server.url}/imports/{job["id"]}')
    expect(status).to_be_visible()

    page.reload()  # the page picks the reading up again
    expect(status).to_be_visible()
    expect(page.get_by_role('button', name='Read with the local model')).to_be_disabled()

    hold.unlink()
    expect(page.get_by_label('Title')).to_have_value('Invented honey cake', timeout=20_000)
    expect(status).to_have_count(0)
    assert not held(page)
    expect(page.get_by_role('button', name='Read again with the local model')).to_be_enabled()
    assert server.api.get(f'{path}/reading').json()['state'] == 'done'


def test_a_failed_reading_says_why_and_offers_to_try_again(page: Page, start, tmp_path):
    reply = tmp_path / 'reply.json'
    reply.write_text(json.dumps({'recipes': [CARD], 'source_language': None}), encoding='utf-8')
    server = start(model_reply=reply, claude_default=True)  # Claude is out of credits
    job = photo_import(server, tmp_path)

    page.goto(f'{server.url}/imports/{job["id"]}')
    page.get_by_role('button', name='Read with Claude').click()
    alert = page.get_by_role('alert')
    expect(alert).to_contain_text('out of credits', timeout=20_000)
    expect(alert.get_by_role('button', name='Try again')).to_be_enabled()
    expect(alert).to_contain_text('Sends the original to Anthropic again.')
    assert not held(page)

    page.reload()  # the failure is the import's, not the page's
    expect(page.get_by_role('alert')).to_contain_text('out of credits')
    expect(page.get_by_role('alert').get_by_role('button', name='Try again')).to_be_visible()
