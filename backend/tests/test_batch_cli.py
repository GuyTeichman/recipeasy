"""`recipeasy-batch-import` (#45) end to end: the real database and capture service, a fake transport, a fake model.

No test touches the network: pages come from the real fetcher over an `httpx.MockTransport` and a fake resolver,
and the model is a fake extractor. Every file, page and bookmark is invented, and built by the test itself.
"""

import io
import json
import socket

import httpx
import pytest
from images import encode
from model_fakes import FakeExtractor, ok, unreachable
from PIL import Image
from test_batch_gather import tiny_pdf

from recipeasy import batch_cli, batch_import, db, fetcher, photos
from recipeasy.config import Settings
from recipeasy.domain.extractor import ExtractionFailedError
from recipeasy.fetcher import FetchedPage, FetchError, FetchLimits, fetch_page
from recipeasy.main import create_app
from recipeasy.services import import_capture, model_extraction

PUBLIC = '93.184.216.34'
RECIPE_PAGE = (
    b'<html><head><script type="application/ld+json">{"@context": "https://schema.org", "@type": "Recipe", '
    b'"name": "Invented lemon drizzle", "recipeIngredient": ["200 g sugar", "3 eggs"], '
    b'"recipeInstructions": ["Mix.", "Bake."]}</script></head><body><h1>Invented lemon drizzle</h1></body></html>'
)
# The drizzle again, naming its photo the way schema.org pages do (#220).
PHOTO_PAGE = RECIPE_PAGE.replace(b'"name":', b'"image": "https://cdn.cakes.example/drizzle.jpg", "name":')
# Without recipe data, naming its photo only in og:image (#433).
OG_PAGE = (
    b'<html><head><meta property="og:image" content="https://cdn.cakes.example/plain.jpg"></head>'
    b'<body><h1>Invented plain cake</h1><p>Mix and bake.</p></body></html>'
)
BLOG_PAGE = b'<html><body><h1>Invented news</h1><p>Nothing to cook here.</p></body></html>'


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    """Fail any test that reaches for a real socket or real DNS, instead of quietly going online."""

    def refuse(*args, **kwargs):
        raise AssertionError('a test tried to use the real network')

    monkeypatch.setattr(socket, 'create_connection', refuse)
    monkeypatch.setattr(socket, 'getaddrinfo', refuse)


def site(request: httpx.Request) -> httpx.Response:
    pages = {'/recipe': RECIPE_PAGE, '/blog': BLOG_PAGE, '/photo-recipe': PHOTO_PAGE, '/og': OG_PAGE}
    if request.url.path in pages:
        body = httpx.ByteStream(pages[request.url.path])
        return httpx.Response(200, headers={'content-type': 'text/html; charset=utf-8'}, stream=body)
    return httpx.Response(404)


def fake_fetch(url, **kwargs):
    """The real fetcher over a mock transport: example.com is public, private.example resolves to 10.0.0.1."""

    def resolve(host, port):
        return ['10.0.0.1'] if host == 'private.example' else [PUBLIC]

    return fetch_page(url, resolve=resolve, transport=httpx.MockTransport(site))


@pytest.fixture
def data_dir(tmp_path):
    path = tmp_path / 'data'
    db.open_database(path).close()  # the server has started there once
    return path


def jobs(data_dir):
    conn = db.connect(data_dir / db.DATABASE_FILENAME)
    try:
        return [dict(r) for r in conn.execute('SELECT * FROM import_job ORDER BY created_at, rowid')]
    finally:
        conn.close()


def png() -> bytes:
    return encode(Image.new('RGB', (40, 30), 'white'), 'PNG')


def run(data_dir, *args, library=None):
    out = io.StringIO()
    code = batch_cli.main([*args, '--data-dir', str(data_dir)], out=out, library_factory=library)
    return code, out.getvalue()


def library(extractor=None, waits=None):
    """The real library over the fake site, with `extractor` as the model; waits are recorded, never slept."""

    def factory(conn, data_dir, settings, *, extract, reader):
        return batch_cli.DatabaseLibrary(
            conn, data_dir, settings, extract=extract, extractor=extractor, fetch_page=fake_fetch,
            sleep=(waits if waits is not None else []).append,
        )  # fmt: skip

    return factory


@pytest.fixture
def cards(tmp_path):
    """A mixed folder: a PDF and a photo (one in a subfolder), files that aren't, and two that fail."""
    folder = tmp_path / 'cards'
    (folder / 'cakes').mkdir(parents=True)
    (folder / 'honey-cake.pdf').write_bytes(tiny_pdf(1))
    (folder / 'cakes' / 'sponge.png').write_bytes(png())
    (folder / 'cakes' / 'notes.txt').write_text('invented notes', encoding='utf-8')
    (folder / 'cakes' / 'phone.heic').write_bytes(b'invented')
    (folder / 'empty.pdf').write_bytes(b'')
    (folder / 'renamed.jpg').write_bytes(b'invented, not a photo at all')
    return folder


def test_a_mixed_folder_is_captured_to_wait_and_each_failure_is_reported(data_dir, cards):
    code, out = run(data_dir, '--folder', str(cards), library=library())

    assert code == 1  # two items failed
    rows = jobs(data_dir)
    assert [(r['source_kind'], r['original_name'], r['media_type'], r['draft']) for r in rows] == [
        ('file', 'honey-cake.pdf', 'application/pdf', None),
        ('file', 'sponge.png', 'image/png', None),
    ]
    assert 'Drafts created: 0' in out
    assert 'Captured with no draft yet: 2' in out
    assert f'{cards / "cakes" / "phone.heic"}: HEIC photos are not supported: save it as JPEG first' in out
    assert 'Other files ignored: 1' in out
    assert 'Failed: 2' in out
    assert f'{cards / "empty.pdf"}: the file is empty' in out
    assert f'{cards / "renamed.jpg"}: the file is not a PDF, JPEG, PNG or WebP image' in out


def test_with_extract_the_model_drafts_each_file_and_a_rerun_sends_nothing_again(data_dir, cards):
    (cards / 'empty.pdf').unlink()
    (cards / 'renamed.jpg').unlink()
    model = FakeExtractor()

    code, out = run(data_dir, '--folder', str(cards), '--extract', library=library(model))

    assert code == 0
    assert [d.kind for d in model.sent] == ['pdf', 'image']
    rows = jobs(data_dir)
    assert [(json.loads(r['draft'])['title'], r['model_outcome']) for r in rows] == [
        ('Invented honey cake', 'ok'),
        ('Invented honey cake', 'ok'),
    ]
    assert 'Drafts created: 2' in out

    model.sent.clear()
    code, out = run(data_dir, '--folder', str(cards), '--extract', library=library(model))

    assert code == 0
    assert model.sent == []
    assert len(jobs(data_dir)) == 2
    assert 'Drafts created: 0' in out
    assert 'Skipped, already imported: 2' in out


def test_the_same_bytes_under_another_name_are_not_imported_again(data_dir, cards, tmp_path):
    run(data_dir, '--folder', str(cards), library=library())
    other = tmp_path / 'copies'
    other.mkdir()
    (other / 'copy of honey cake.pdf').write_bytes((cards / 'honey-cake.pdf').read_bytes())

    code, out = run(data_dir, '--folder', str(other), library=library())

    assert code == 0
    assert len(jobs(data_dir)) == 2
    assert 'already imported, waiting for extraction' in out


def test_a_file_captured_earlier_is_extracted_on_a_later_run_without_a_second_capture(data_dir, cards):
    (cards / 'empty.pdf').unlink()
    (cards / 'renamed.jpg').unlink()
    run(data_dir, '--folder', str(cards), library=library())
    model = FakeExtractor()

    code, _ = run(data_dir, '--folder', str(cards), '--extract', library=library(model))

    assert code == 0
    assert len(model.sent) == 2
    assert [r['model_outcome'] for r in jobs(data_dir)] == ['ok', 'ok']


def test_a_model_failure_is_reported_and_the_run_goes_on_to_resume_later(data_dir, cards):
    (cards / 'empty.pdf').unlink()
    (cards / 'renamed.jpg').unlink()
    model = FakeExtractor(replies=[unreachable(), ok()])

    code, out = run(data_dir, '--folder', str(cards), '--extract', library=library(model))

    assert code == 1
    assert f'{cards / "honey-cake.pdf"}: The model could not be reached; try again' in out
    assert [r['model_outcome'] for r in jobs(data_dir)] == [None, 'ok']

    code, _ = run(data_dir, '--folder', str(cards), '--extract', library=library(FakeExtractor()))
    assert code == 0
    assert [r['model_outcome'] for r in jobs(data_dir)] == ['ok', 'ok']


def test_a_refused_key_stops_the_run_and_leaves_the_rest_for_later(data_dir, cards):
    (cards / 'empty.pdf').unlink()
    (cards / 'renamed.jpg').unlink()
    refused = ExtractionFailedError('auth', 'The API key was refused; check RECIPEASY_LLM_API_KEY')
    model = FakeExtractor(replies=[refused])

    code, out = run(data_dir, '--folder', str(cards), '--extract', library=library(model))

    assert code == 1
    assert len(model.sent) == 1  # the photo was never sent, nor even captured
    assert len(jobs(data_dir)) == 1
    assert 'Stopped: The API key was refused; check RECIPEASY_LLM_API_KEY. 2 item(s) left' in out


def test_a_run_without_credentials_stops_naming_the_setting_for_whoever_runs_it(data_dir, cards):
    (cards / 'empty.pdf').unlink()
    (cards / 'renamed.jpg').unlink()
    missing = ExtractionFailedError('auth', 'No credentials on the server', for_server='Set RECIPEASY_INVENTED_KEY')
    model = FakeExtractor(replies=[missing])

    code, out = run(data_dir, '--folder', str(cards), '--extract', library=library(model))

    assert code == 1
    # The terminal is the server's: it gets the exact setting, not the page's plain words.
    assert 'Stopped: Set RECIPEASY_INVENTED_KEY. 2 item(s) left' in out


def test_a_busy_model_is_waited_for_once_as_told(data_dir, cards):
    (cards / 'empty.pdf').unlink()
    (cards / 'renamed.jpg').unlink()
    (cards / 'cakes' / 'sponge.png').unlink()
    busy = ExtractionFailedError('busy', 'The model is busy; try again in 7 s', retry_after_s=7)
    waits = []
    model = FakeExtractor(replies=[busy, ok()])

    code, _ = run(data_dir, '--folder', str(cards), '--extract', library=library(model, waits))

    assert code == 0
    assert waits == [7]
    assert [r['model_outcome'] for r in jobs(data_dir)] == ['ok']


# ---- bookmarks and URLs ----


@pytest.fixture
def bookmarks(tmp_path):
    """An invented Chrome bookmarks file: a Recipes folder on the bar, a nested one, and one elsewhere."""
    document = {
        'roots': {
            'bookmark_bar': {'type': 'folder', 'name': 'Bookmarks bar', 'children': [
                {'type': 'folder', 'name': 'Recipes', 'children': [
                    {'type': 'url', 'name': 'Lemon', 'url': 'https://cakes.example/recipe'},
                    {'type': 'folder', 'name': 'To try', 'children': [
                        {'type': 'url', 'name': 'Blog', 'url': 'https://cakes.example/blog'},
                        {'type': 'url', 'name': 'Router', 'url': 'https://private.example/recipe'},
                    ]},
                    {'type': 'url', 'name': 'Script', 'url': 'javascript:alert(1)'},
                ]},
            ]},
            'other': {'type': 'folder', 'name': 'Other bookmarks', 'children': [
                {'type': 'folder', 'name': 'Recipes', 'children': []},
            ]},
        }
    }  # fmt: skip
    path = tmp_path / 'Bookmarks'
    path.write_text(json.dumps(document), encoding='utf-8')
    return path


def test_a_bookmarks_folder_drafts_pages_from_their_recipe_data_and_refuses_private_addresses(data_dir, bookmarks):
    args = ('--bookmarks-folder', 'Bookmarks bar/Recipes', '--bookmarks-file', str(bookmarks))

    code, out = run(data_dir, *args, library=library())

    assert code == 1  # the private address
    rows = jobs(data_dir)
    assert [(r['source_url'], r['draft'] is not None) for r in rows] == [
        ('https://cakes.example/recipe', True),
        ('https://cakes.example/blog', False),
    ]
    assert json.loads(rows[0]['draft'])['title'] == 'Invented lemon drizzle'
    assert 'https://private.example/recipe: ' in out
    assert 'Drafts created: 1' in out

    # With --extract, only the page without recipe data goes to the model, as its text; nothing is captured again.
    model = FakeExtractor()
    code, out = run(data_dir, *args, '--extract', library=library(model))

    assert [(d.kind, 'Nothing to cook here.' in d.text) for d in model.sent] == [('text', True)]
    assert len(jobs(data_dir)) == 2
    assert 'Drafts created: 1' in out
    assert 'Skipped, already imported: 1' in out


def test_an_ambiguous_bookmarks_folder_is_refused_before_anything_is_done(data_dir, bookmarks, capsys):
    code, _ = run(data_dir, '--bookmarks-folder', 'Recipes', '--bookmarks-file', str(bookmarks), library=library())

    assert code == 1
    assert "'Bookmarks bar/Recipes'" in capsys.readouterr().err
    assert jobs(data_dir) == []


def test_a_url_list_is_imported_once_each(data_dir, tmp_path):
    urls = tmp_path / 'urls.txt'
    urls.write_text('https://cakes.example/recipe\n# later\nhttps://cakes.example/recipe\n', encoding='utf-8')

    code, out = run(data_dir, '--urls', str(urls), library=library())

    assert code == 0
    assert len(jobs(data_dir)) == 1
    assert '1 item(s) to import' in out


# ---- the page's own photo (#250) ----


def jpeg() -> bytes:
    return encode(Image.new('RGB', (60, 40), (200, 150, 90)), 'JPEG')


def capture_with(data_dir, url, **fetchers):
    """Capture `url` through the real library over the fake site, with `fetchers` (e.g. `fetch_image`) given."""
    conn = db.open_database(data_dir)
    try:
        library = batch_cli.DatabaseLibrary(
            conn, data_dir, Settings(), extract=False, fetch_page=fake_fetch, **fetchers
        )
        return library.capture_url(url)
    finally:
        conn.close()


def test_a_captured_page_offers_the_photo_it_names(data_dir):
    asked = []

    def fake_image(url):
        asked.append(url)
        return FetchedPage(url, 'image/jpeg', None, jpeg())

    job_id = capture_with(data_dir, 'https://cakes.example/photo-recipe', fetch_image=fake_image)

    assert asked == ['https://cdn.cakes.example/drizzle.jpg']
    (row,) = jobs(data_dir)
    assert row['id'] == job_id
    assert json.loads(row['draft'])['title'] == 'Invented lemon drizzle'
    assert row['suggested_photo_note'] is None
    assert row['photo'] is None  # offered, never applied
    with Image.open(data_dir / row['suggested_photo']) as kept:
        assert kept.size == (60, 40)


def test_a_captured_page_without_recipe_data_offers_its_photo_too(data_dir):
    asked = []

    def fake_image(url):
        asked.append(url)
        return FetchedPage(url, 'image/jpeg', None, jpeg())

    capture_with(data_dir, 'https://cakes.example/og', fetch_image=fake_image)

    assert asked == ['https://cdn.cakes.example/plain.jpg']
    (row,) = jobs(data_dir)
    assert row['draft'] is None and row['suggested_photo_note'] is None
    with Image.open(data_dir / row['suggested_photo']) as kept:
        assert kept.size == (60, 40)


def test_a_photo_that_cannot_be_fetched_only_leaves_a_note(data_dir):
    def refuse(url):
        raise FetchError('the image server answered 404')

    capture_with(data_dir, 'https://cakes.example/photo-recipe', fetch_image=refuse)

    (row,) = jobs(data_dir)
    assert json.loads(row['draft'])['title'] == 'Invented lemon drizzle'
    assert row['suggested_photo'] is None
    assert row['suggested_photo_note'] == "The page's own photo could not be offered: the image server answered 404."


def test_a_photo_fetch_that_breaks_unexpectedly_still_leaves_the_batch_item_done(data_dir, tmp_path):
    def broken(url):
        raise RuntimeError('invented failure')

    def factory(conn, data_dir, settings, *, extract, reader):
        return batch_cli.DatabaseLibrary(
            conn, data_dir, settings, extract=extract, fetch_page=fake_fetch, fetch_image=broken
        )

    urls = tmp_path / 'urls.txt'
    urls.write_text('https://cakes.example/photo-recipe\n', encoding='utf-8')
    code, out = run(data_dir, '--urls', str(urls), library=factory)

    assert code == 0
    assert 'Drafts created: 1' in out
    assert 'Failed: 0' in out
    (row,) = jobs(data_dir)
    assert row['suggested_photo'] is None
    assert row['suggested_photo_note'] == "The page's own photo could not be offered: something went wrong reading it."


def test_ctrl_c_during_the_photo_fetch_reports_the_item_drafted_with_a_note_and_stops_the_run(data_dir, tmp_path):
    # The job is stored before its photo is fetched (up to 30 s): stopping there must not lose track of it.
    def interrupted(url):
        raise KeyboardInterrupt

    def factory(conn, data_dir, settings, *, extract, reader):
        return batch_cli.DatabaseLibrary(
            conn, data_dir, settings, extract=extract, fetch_page=fake_fetch, fetch_image=interrupted
        )

    urls = tmp_path / 'urls.txt'
    urls.write_text('https://cakes.example/photo-recipe\nhttps://cakes.example/recipe\n', encoding='utf-8')
    code, out = run(data_dir, '--urls', str(urls), library=factory)

    assert code == 1  # stopped early
    assert '[1/2] https://cakes.example/photo-recipe: drafted from its recipe data' in out
    assert 'Drafts created: 1' in out
    assert 'Stopped: interrupted. 1 item(s) left' in out
    (row,) = jobs(data_dir)  # the second URL was never fetched
    assert row['source_url'] == 'https://cakes.example/photo-recipe'
    assert json.loads(row['draft'])['title'] == 'Invented lemon drizzle'
    assert row['suggested_photo'] is None
    assert row['suggested_photo_note'] == (
        "The page's own photo could not be offered: the batch import was stopped before it was fetched."
    )

    # Run again: the drafted page is skipped, the one never reached is imported.
    code, out = run(data_dir, '--urls', str(urls), library=library())
    assert code == 0
    assert 'Skipped, already imported: 1' in out
    assert 'Drafts created: 1' in out
    assert [r['source_url'] for r in jobs(data_dir)] == [
        'https://cakes.example/photo-recipe',
        'https://cakes.example/recipe',
    ]


def test_ctrl_c_while_the_step_photos_are_awaited_still_reports_the_item_captured(data_dir, monkeypatch):
    def interrupted(*args):
        raise KeyboardInterrupt  # it reaches the main thread, not the ones fetching (#310)

    monkeypatch.setattr(import_capture, '_suggest_step_photos', interrupted)
    with pytest.raises(batch_import.CaptureInterrupted) as stop:
        capture_with(data_dir, 'https://cakes.example/recipe')
    (row,) = jobs(data_dir)
    assert row['id'] == stop.value.job_id


def test_the_cli_and_the_server_fetch_page_photos_with_the_same_limits(data_dir, monkeypatch):
    # One shared fetcher for a page's photo, so the CLI's byte limit cannot drift from the server's.
    seen = []

    def recording(url, **kwargs):
        seen.append((url, kwargs))
        raise FetchError('recorded, not fetched')

    monkeypatch.setattr(fetcher, 'fetch_image', recording)
    photo_limits = {'limits': FetchLimits(max_bytes=photos.MAX_PHOTO_BYTES)}

    capture_with(data_dir, 'https://cakes.example/photo-recipe')  # the default fetch_image
    with pytest.raises(FetchError):
        create_app(data_dir=data_dir).state.fetch_image('https://cdn.cakes.example/other.jpg')

    assert seen == [
        ('https://cdn.cakes.example/drizzle.jpg', photo_limits),
        ('https://cdn.cakes.example/other.jpg', photo_limits),
    ]


# ---- the dry run, and refusals ----


def test_a_dry_run_lists_the_plan_and_imports_nothing(data_dir, cards, bookmarks):
    model = FakeExtractor()
    args = ('--folder', str(cards), '--bookmarks-folder', 'To try', '--bookmarks-file', str(bookmarks))

    code, out = run(data_dir, *args, '--extract', '--dry-run', library=library(model))

    assert jobs(data_dir) == []
    assert model.sent == []
    assert '(dry run: nothing is imported)' in out
    assert f'{cards / "honey-cake.pdf"}: would capture the file and have the model read it' in out
    assert 'https://cakes.example/blog: would fetch the page; the model reads it only if it holds no recipe data' in out
    assert 'Would import: ' in out
    assert 'Estimated model cost for ' in out
    assert code == 1  # the empty and the renamed file still fail as they are read


def test_a_missing_database_is_refused_and_none_is_created(tmp_path, cards):
    code, _ = run(tmp_path / 'typo', '--folder', str(cards), library=library())

    assert code == 1
    assert not (tmp_path / 'typo').exists()


def test_extract_with_no_model_configured_is_refused(data_dir, cards, capsys):
    code = batch_cli.main(['--folder', str(cards), '--extract', '--data-dir', str(data_dir)], out=io.StringIO())

    assert code == 1
    assert 'model extraction is off' in capsys.readouterr().err
    assert jobs(data_dir) == []


@pytest.mark.parametrize(('option', 'provider'), [('local', 'ollama'), ('claude', 'anthropic'), (None, None)])
def test_the_reader_asked_for_is_the_one_given_the_files(data_dir, cards, option, provider):
    asked = []

    def factory(conn, data_dir, settings, *, extract, reader):
        asked.append((extract, reader))
        return library(FakeExtractor(replies=[ok()] * 9))(conn, data_dir, settings, extract=extract, reader=reader)

    chosen = ['--reader', option] if option else []
    code, _ = run(data_dir, '--folder', str(cards), '--extract', *chosen, library=factory)
    assert code == 1  # two of the invented files cannot be read, whichever reader
    assert asked == [(True, provider)]


def test_the_library_reads_with_the_reader_asked_for_else_the_one_chosen_in_the_app(data_dir, monkeypatch):
    from recipeasy.config import Settings
    from recipeasy.repositories import settings as settings_repo

    monkeypatch.setenv('RECIPEASY_EXTRACT_PROVIDER', 'anthropic')
    conn = db.open_database(data_dir)
    settings_repo.set_readers(conn, {'reader': 'ollama', 'image_model': 'invented-eyes'})

    def provider(reader):
        made = batch_cli.DatabaseLibrary(conn, data_dir, Settings(), extract=True, reader=reader).extractor
        return made.provider, made.model

    try:
        assert provider(None) == ('ollama', 'invented-eyes')
        assert provider('anthropic') == ('anthropic', 'claude-opus-5-5')
    finally:
        conn.close()


def test_a_reader_without_extract_is_a_usage_error(data_dir, cards):
    with pytest.raises(SystemExit) as caught:
        batch_cli.main(['--folder', str(cards), '--reader', 'local', '--data-dir', str(data_dir)])
    assert caught.value.code == 2


def test_no_source_is_a_usage_error(data_dir):
    with pytest.raises(SystemExit) as caught:
        batch_cli.main(['--data-dir', str(data_dir)])
    assert caught.value.code == 2


def test_untrusted_text_reaches_the_terminal_without_control_characters(data_dir, tmp_path):
    urls = tmp_path / 'urls.txt'
    urls.write_text('https://cakes.example/\x1b[2Jrecipe\n', encoding='utf-8')

    _, out = run(data_dir, '--urls', str(urls), library=library())

    assert '\x1b' not in out
    assert 'https://cakes.example/\ufffd[2Jrecipe: not an http(s) address' in out
    assert jobs(data_dir) == []


def test_a_dry_run_prices_each_file_locally_and_sends_nothing(data_dir, cards):
    model = FakeExtractor()  # $1 in / $5 out per million tokens
    _, out = run(data_dir, '--folder', str(cards), '--extract', '--dry-run', library=library(model))

    # Likely cost a file: its locally estimated input at $1/M, and a typical 3 000-token reply at $5/M (0.015); then
    # the step inputs asked over the draft (#484), 1 500 tokens in and 1 500 out: 1 500 + 7 500 (0.009).
    files = [cards / 'honey-cake.pdf', cards / 'cakes' / 'sponge.png']
    sizes = [batch_import.estimate_input_tokens(path.read_bytes()) for path in files]
    expected = (sum(sizes) + 2 * 15_000 + 2 * 9_000) / 1_000_000
    assert f'Estimated model cost for 2 file(s): about ${expected:.2f} (rough)' in out
    assert 'no estimate' not in out
    assert model.sent == [] and model.counted == []


def test_the_monthly_cap_stops_the_run_cleanly_and_says_what_is_left(data_dir, cards, monkeypatch):
    # Each call reserves its worst case, $0.081 (1 000 x $1/M + 16 000 x $5/M), kept as the fake reports no usage.
    monkeypatch.setenv('RECIPEASY_MODEL_MONTHLY_CAP_USD', '0.1')
    model = FakeExtractor()

    code, out = run(data_dir, '--folder', str(cards), '--extract', library=library(model))

    assert len(model.sent) == 1
    assert 'RECIPEASY_MODEL_MONTHLY_CAP_USD' in out
    assert '1 item(s) left; run the same command again to resume.' in out
    assert 'Model spend this month: $0.08' in out
    assert code == 1


def test_a_file_over_the_per_import_cap_fails_alone_and_the_run_goes_on(data_dir, cards, monkeypatch):
    monkeypatch.setenv('RECIPEASY_MODEL_IMPORT_CAP_USD', '0.05')
    model = FakeExtractor()

    code, out = run(data_dir, '--folder', str(cards), '--extract', library=library(model))

    assert model.sent == []
    assert out.count('RECIPEASY_MODEL_IMPORT_CAP_USD') == 4  # both files: as each runs, and again in the summary
    assert [r['model_outcome'] for r in jobs(data_dir)] == [None, None]  # captured, left for a later run
    assert 'Stopped' not in out
    assert code == 1


def test_the_summary_gives_the_months_spend(data_dir, cards):
    model = FakeExtractor(
        replies=[ok(input_tokens=2000, output_tokens=1000), ok(input_tokens=2000, output_tokens=1000)]
    )

    _, out = run(data_dir, '--folder', str(cards), '--extract', library=library(model))

    # Each: 2 000 x $1/M + 1 000 x $5/M = $0.007; two files, $0.014.
    assert 'Model spend this month: $0.01' in out


def test_while_another_extraction_runs_the_run_waits_for_it_then_goes_on(data_dir, cards, monkeypatch):
    (cards / 'empty.pdf').unlink()
    (cards / 'renamed.jpg').unlink()
    (cards / 'cakes' / 'sponge.png').unlink()
    real = model_extraction.extract_job
    running = [model_extraction.ExtractionRunningError('another extraction is running')] * 2

    def extract_job(*args, **kwargs):
        if running:
            raise running.pop()
        return real(*args, **kwargs)

    monkeypatch.setattr(model_extraction, 'extract_job', extract_job)
    waits = []

    code, _ = run(data_dir, '--folder', str(cards), '--extract', library=library(FakeExtractor(), waits))

    assert code == 0
    assert waits == [10, 10]
    assert [r['model_outcome'] for r in jobs(data_dir)] == ['ok']
