import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI

from recipeasy import db, fetcher, imports, photos
from recipeasy.api import backup as backup_api
from recipeasy.api import catalogue, derived_tags, recipe_view, recipes, search, shopping_list, units, variants
from recipeasy.api import export as export_api
from recipeasy.api import imports as imports_api
from recipeasy.api import settings as settings_api
from recipeasy.api.errors import install_error_handlers, reject_lone_surrogates
from recipeasy.backup import BackupScheduler, BackupService
from recipeasy.config import Settings
from recipeasy.offsite import Offsite
from recipeasy.repositories import imports as imports_repo
from recipeasy.repositories import recipes as recipes_repo
from recipeasy.repositories import resolved
from recipeasy.services import export


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Run the nightly backup check while the server runs; only a served app starts it, never a bare create_app."""
    scheduler = app.state.backup_scheduler
    if scheduler is not None:
        scheduler.start()
    try:
        yield
    finally:
        if scheduler is not None:
            scheduler.stop()


def create_app(data_dir: Path | None = None, *, schedule_backups: bool = True) -> FastAPI:
    """Build the app; creates the data dir and brings its database to the latest schema.

    With RECIPEASY_BACKUP_DIR set, serving the app also runs the nightly backup (#48), unless `schedule_backups`
    is False; "Back up now" works either way.
    """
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
    )
    app.state.data_dir = data_dir
    # Migrate before serving: a failed migration or a database from a newer version stops start-up
    # here instead of surfacing later as a confusing query error.
    conn = db.open_database(data_dir)
    try:
        # Files left by a crash mid-upload (written, never committed) or mid-replace (committed, old file
        # not yet deleted): nothing refers to them, so they would otherwise stay on disk for good.
        photos.sweep(data_dir, recipes_repo.photo_paths(conn))
        imports.sweep(data_dir, imports_repo.original_paths(conn))
        # Exports written for a download that never finished.
        export.sweep(data_dir)
        # Resolved rows built by another version (or never, after the migration that added them) are rebuilt
        # before serving, so search never reads rows the current rules did not make.
        resolved.ensure_current(conn)
    finally:
        conn.close()
    app.state.db_path = data_dir / db.DATABASE_FILENAME
    # The only way a URL is read; tests replace it with the real fetcher over a mock transport.
    app.state.fetch_page = fetcher.fetch_page
    # URL imports that may fetch at once; one past it is refused (429) rather than left waiting on a thread.
    app.state.url_imports = threading.BoundedSemaphore(imports_api.MAX_URL_IMPORTS)
    app.state.backup = BackupService(
        data_dir,
        settings.backup_dir,
        allow_same_device=settings.backup_allow_same_device,
        offsite=Offsite(settings.offsite_repo, settings.offsite_password_file),
    )
    app.state.backup_scheduler = (
        BackupScheduler(app.state.backup) if app.state.backup.configured and schedule_backups else None
    )

    @app.get('/api/health')
    def health() -> dict[str, str]:
        return {'status': 'ok'}

    app.include_router(catalogue.router)
    app.include_router(recipes.router)
    app.include_router(recipe_view.router)
    app.include_router(units.router)
    app.include_router(variants.router)
    app.include_router(shopping_list.router)
    app.include_router(shopping_list.combined_router)
    app.include_router(derived_tags.router)
    app.include_router(search.router)
    app.include_router(settings_api.router)
    app.include_router(imports_api.router)
    app.include_router(backup_api.router)
    app.include_router(export_api.router)
    install_error_handlers(app)

    return app


def run() -> None:
    import uvicorn

    settings = Settings()
    uvicorn.run(create_app(), host=settings.host, port=settings.port)
