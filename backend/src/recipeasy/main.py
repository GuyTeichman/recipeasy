import logging
import sqlite3
import sys
import threading
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI
from fastapi.openapi.docs import get_redoc_html, get_swagger_ui_html
from fastapi.responses import HTMLResponse, JSONResponse

from recipeasy import backup, db, fetcher, imports, instance_lock, logs, photos, web
from recipeasy.api import (
    auth,
    catalogue,
    derived_tags,
    ingredient_lines,
    offline_photos,
    quantity_text,
    recipe_photos,
    recipe_view,
    recipes,
    search,
    shopping_list,
    tags,
    units,
    variants,
)
from recipeasy.api import backup as backup_api
from recipeasy.api import export as export_api
from recipeasy.api import import_pages as import_pages_api
from recipeasy.api import import_variants as import_variants_api
from recipeasy.api import imports as imports_api
from recipeasy.api import model_usage as model_usage_api
from recipeasy.api import quantity_checks as quantity_checks_api
from recipeasy.api import readers as readers_api
from recipeasy.api import settings as settings_api
from recipeasy.api import tag_suggestions as tag_suggestions_api
from recipeasy.api import users as users_api
from recipeasy.api.body_limit import DefaultBodyLimit
from recipeasy.api.errors import install_error_handlers, reject_lone_surrogates
from recipeasy.api.host_check import HostCheck
from recipeasy.auth.ratelimit import SignInLimiter
from recipeasy.backup import BackupScheduler, BackupService
from recipeasy.config import Settings
from recipeasy.offsite import Offsite
from recipeasy.repositories import imports as imports_repo
from recipeasy.repositories import recipe_photos as photos_repo
from recipeasy.repositories import resolved, users
from recipeasy.services import export, model_budget, model_extraction, photo_suggestion, reading_jobs, tag_runs
from recipeasy.services.readers import Readers

log = logging.getLogger(__name__)


# How long a stop waits for each thing still going on, in turn (#360): the requests open (uvicorn), then a model's
# reading or a tag suggestion run (#584), which share the one wait as only one of them can hold the model, then a
# backup. Their sum stays under the service's TimeoutStopSec (scripts/recipeasy.service), so a normal stop is never cut
# short by a kill; a test holds them to it.
REQUESTS_STOP_S = 10
STOP_WAITS_S = (REQUESTS_STOP_S, reading_jobs.STOP_WAIT_S, backup.STOP_TIMEOUT_S)


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Run the nightly backup check while the server runs; only a served app starts it, never a bare create_app. On
    the way out, a model's reading or tag run still going on is given a little while, then marked interrupted (#360,
    #584). The run is told to stop first, so it starts no batch meanwhile; both share the one wait."""
    scheduler = app.state.backup_scheduler
    if scheduler is not None:
        scheduler.start()
    try:
        yield
    finally:
        until = time.monotonic() + reading_jobs.STOP_WAIT_S
        app.state.tag_runs.ask_to_stop()
        app.state.readings.stop()
        app.state.tag_runs.stop(timeout=max(0.0, until - time.monotonic()))
        if scheduler is not None:
            scheduler.stop()


def create_app(
    data_dir: Path | None = None, *, settings: Settings | None = None, schedule_backups: bool = True
) -> FastAPI:
    """Build the app; creates the data dir and brings its database to the latest schema.

    `settings` are read from the environment when not given; `data_dir`, when given, wins over theirs. With a backup
    dir set, serving the app also runs the nightly backup (#48), unless `schedule_backups` is False; "Back up now"
    works either way.
    """
    if settings is None:
        settings = Settings()
    data_dir = Path(data_dir) if data_dir is not None else settings.data_dir
    data_dir.mkdir(parents=True, exist_ok=True)

    # Operation ids are the route function names (not FastAPI's `health_api_health_get`), so the generated web
    # client reads naturally: `listIngredients`, `useListIngredients`. Route function names must stay unique.
    # Every route refuses a JSON body holding a lone surrogate (#137): Pydantic lets one through in a string value.
    app = FastAPI(
        title='Recipeasy',
        generate_unique_id_function=lambda route: route.name,
        dependencies=[Depends(reject_lone_surrogates)],
        lifespan=_lifespan,
        openapi_url=None,  # FastAPI's own pages ask for no sign-in: _serve_api_pages adds them back behind it
    )
    app.add_middleware(DefaultBodyLimit)
    # Added last, so it comes first: before the body is read, and for the web app's files too. With a certificate of
    # its own the server speaks only HTTPS, where the browser has checked the name.
    if settings.tls_cert is None:
        app.add_middleware(HostCheck, allowed=(settings.host.lower(), *settings.allowed_hosts))
    app.state.data_dir = data_dir
    # Migrate before serving: a failed migration or a database from a newer version stops start-up
    # here instead of surfacing later as a confusing query error.
    conn = db.open_database(data_dir)
    try:
        # Files left by a crash mid-upload (written, never committed) or mid-replace (committed, old file
        # not yet deleted): nothing refers to them, so they would otherwise stay on disk for good.
        photos.sweep(data_dir, photos_repo.photo_paths(conn))
        imports.sweep(data_dir, imports_repo.original_paths(conn))
        # Exports written for a download that never finished.
        export.sweep(data_dir)
        # Resolved rows built by another version (or never, after the migration that added them) are rebuilt
        # before serving, so search never reads rows the current rules did not make.
        resolved.ensure_current(conn)
        # Sessions past their end are also deleted on each sign-in; this catches the ones nobody came back to.
        users.purge_expired(conn, now=datetime.now(UTC))
        # Model calls a crash left unsettled (#45): they count at their reservation, the safe side of the caps. First,
        # readings a stop or a crash left going on are marked interrupted (#360), for the cook to try again, and so are
        # tag suggestion runs (#584), whose suggestions so far are kept.
        model_extraction.settle_abandoned(conn, data_dir, interrupt=_interrupt_left_over)
    finally:
        conn.close()
    app.state.db_path = data_dir / db.DATABASE_FILENAME
    # Access control (#47). The clock is what tests move to expire sessions and rate-limit waits.
    app.state.clock = lambda: datetime.now(UTC)
    app.state.require_login = settings.require_login
    app.state.sign_in_limiter = SignInLimiter(lambda: app.state.clock())
    app.state.password_checks = threading.BoundedSemaphore(auth.MAX_PASSWORD_CHECKS)
    # The only way a URL is read; tests replace it with the real fetcher over a mock transport.
    app.state.fetch_page = fetcher.fetch_page
    # The photo a page names (#220), with the photo pipeline's byte limit (as the batch CLI fetches it); tests
    # replace it as they do fetch_page.
    app.state.fetch_image = photo_suggestion.fetch_page_photo
    # URL imports that may fetch at once; one past it is refused (429) rather than left waiting on a thread.
    app.state.url_imports = threading.BoundedSemaphore(imports_api.MAX_URL_IMPORTS)
    # Reads of a PDF's pages for its Original (#344): a few at once, one past them refused after a short wait.
    app.state.page_reads = threading.BoundedSemaphore(import_pages_api.MAX_PAGE_READS)
    # Model extraction (#45): the readers there are (#442), and the one extraction allowed at a time, whichever reads.
    app.state.readers = Readers(settings)
    app.state.extraction = model_extraction.ExtractionSlot()
    # Readings run as background jobs (#360), each holding that slot; tag suggestion runs too (#584), a batch at a time.
    app.state.readings = reading_jobs.ReadingJobs(app.state.db_path, data_dir, app.state.extraction)
    app.state.tag_runs = tag_runs.TagRuns(app.state.db_path, data_dir, app.state.extraction)
    # The cloud's cost caps (#45), read on every paid call; a local model has none.
    app.state.budget = model_budget.Budget.from_settings(settings)
    app.state.backup = BackupService(
        data_dir,
        settings.backup_dir,
        allow_same_device=settings.backup_allow_same_device,
        offsite=Offsite(settings.offsite_repo, settings.offsite_password_file),
    )
    app.state.backup_scheduler = (
        BackupScheduler(app.state.backup) if app.state.backup.configured and schedule_backups else None
    )

    # Public: the update scripts and service checks poll it, and it says nothing about the library.
    @app.get('/api/health', dependencies=[auth.Public])
    def health() -> dict[str, str]:
        return {'status': 'ok'}

    app.include_router(auth.router)
    app.include_router(users_api.router)
    app.include_router(catalogue.router)
    app.include_router(quantity_text.router)
    app.include_router(ingredient_lines.router)
    app.include_router(tags.router)
    app.include_router(recipes.router)
    app.include_router(recipe_photos.router)
    app.include_router(offline_photos.router)
    app.include_router(recipe_view.router)
    app.include_router(units.router)
    app.include_router(quantity_checks_api.router)
    app.include_router(variants.router)
    app.include_router(variants.every_router)
    app.include_router(shopping_list.router)
    app.include_router(shopping_list.combined_router)
    app.include_router(derived_tags.router)
    app.include_router(search.router)
    app.include_router(settings_api.router)
    app.include_router(imports_api.router)
    app.include_router(import_variants_api.router)
    app.include_router(import_pages_api.router)
    app.include_router(model_usage_api.router)
    app.include_router(readers_api.router)
    app.include_router(tag_suggestions_api.router)
    app.include_router(backup_api.router)
    app.include_router(export_api.router)
    _serve_api_pages(app)
    install_error_handlers(app)
    auth.install(app)
    # The web app answers only where no route matched, and never under /api (recipeasy.web).
    if settings.web_dir is not None and (settings.web_dir / 'index.html').is_file():
        web.install(app, settings.web_dir)

    return app


def _interrupt_left_over(conn: sqlite3.Connection) -> None:
    """At start-up: the readings and the tag runs a stop or a crash left going on, marked interrupted."""
    reading_jobs.interrupt_left_over(conn)
    tag_runs.interrupt_left_over(conn)


def _serve_api_pages(app: FastAPI) -> None:
    """The API's schema and FastAPI's two pages that show it, for whoever may read the library."""

    @app.get('/openapi.json', dependencies=[auth.Reader], include_in_schema=False)
    def openapi_schema() -> JSONResponse:
        return JSONResponse(app.openapi())

    @app.get('/docs', dependencies=[auth.Reader], include_in_schema=False)
    def swagger_page() -> HTMLResponse:
        return get_swagger_ui_html(openapi_url='/openapi.json', title=app.title)

    @app.get('/redoc', dependencies=[auth.Reader], include_in_schema=False)
    def redoc_page() -> HTMLResponse:
        return get_redoc_html(openapi_url='/openapi.json', title=app.title)


# Proxy headers (X-Forwarded-Proto) are believed only from this machine: tailscale serve, or Caddy, on the host. A
# client on the network cannot claim it came in over HTTPS. Set here, so FORWARDED_ALLOW_IPS cannot widen it.
TRUSTED_PROXIES = '127.0.0.1,::1'


def server_options(settings: Settings) -> dict[str, Any]:
    """uvicorn's options: where to listen, whose proxy headers to trust, and TLS when a certificate is set."""
    options: dict[str, Any] = {
        'host': settings.host,
        'port': settings.port,
        'proxy_headers': True,
        'forwarded_allow_ips': TRUSTED_PROXIES,
        # Past it, requests still open are dropped, so the stop goes on to the reading and the backup (STOP_WAITS_S).
        'timeout_graceful_shutdown': REQUESTS_STOP_S,
    }
    if settings.tls_cert is not None and settings.tls_key is not None:
        options['ssl_certfile'] = str(settings.tls_cert)
        options['ssl_keyfile'] = str(settings.tls_key)
    return options


def login_mode(settings: Settings) -> str | None:
    """Say at start-up whether sign-in is needed; None when the server must not start (no account, login required)."""
    conn = db.open_database(settings.data_dir)
    try:
        accounts = len(users.list_users(conn))
    finally:
        conn.close()
    if accounts:
        return f'Sign-in required: {accounts} account(s).'
    if settings.require_login:
        return None
    return 'No accounts: anyone who can reach this server can use it (create one with `recipeasy-user add --owner`).'


def run() -> None:
    """Serve the app: `recipeasy`, and `python -m recipeasy`."""
    settings = Settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    with logs.logging_to(settings.data_dir):
        try:
            # Held while it serves, from before the database is opened (#368): a second server on the same data dir
            # would run its own backups and start-up sweeps over this one's files.
            with instance_lock.hold(settings.data_dir):
                _serve(settings)
        except instance_lock.DataDirInUse as exc:
            log.error('Recipeasy did not start: another Recipeasy is running on %s.', exc.data_dir)
            sys.exit(1)
        except Exception:
            # Re-raised for the console and the exit code; under the Windows task only the log file is ever seen.
            log.exception('Recipeasy could not start')
            raise


def _serve(settings: Settings) -> None:
    import uvicorn

    mode = login_mode(settings)
    if mode is None:
        log.error('RECIPEASY_REQUIRE_LOGIN is set but no account exists: create one with `recipeasy-user add --owner`.')
        sys.exit(1)
    log.warning(mode)
    if settings.web_dir is not None and not (settings.web_dir / 'index.html').is_file():
        # Expected while developing (Vite serves the web app); on the home host it means a missing release download.
        log.warning('No web app at %s; serving the API only (docs/deploy.md).', settings.web_dir)
    # No log config of uvicorn's own, which would send its lines to the console only: `logs` takes them.
    uvicorn.run(create_app(settings=settings), log_config=None, **server_options(settings))
