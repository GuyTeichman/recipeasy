from pathlib import Path

from fastapi import FastAPI

from recipeasy import db, photos
from recipeasy.api import catalogue, derived_tags, recipe_view, recipes, search, units, variants
from recipeasy.api import settings as settings_api
from recipeasy.api.errors import install_error_handlers
from recipeasy.config import Settings
from recipeasy.repositories import recipes as recipes_repo
from recipeasy.repositories import resolved


def create_app(data_dir: Path | None = None) -> FastAPI:
    """Build the app; creates the data dir and brings its database to the latest schema."""
    settings = Settings()
    data_dir = Path(data_dir) if data_dir is not None else settings.data_dir
    data_dir.mkdir(parents=True, exist_ok=True)

    # Operation ids are the route function names (not FastAPI's `health_api_health_get`), so the generated web
    # client reads naturally: `listIngredients`, `useListIngredients`. Route function names must stay unique.
    app = FastAPI(title='Recipeasy', generate_unique_id_function=lambda route: route.name)
    app.state.data_dir = data_dir
    # Migrate before serving: a failed migration or a database from a newer version stops start-up
    # here instead of surfacing later as a confusing query error.
    conn = db.open_database(data_dir)
    try:
        # Files left by a crash mid-upload (written, never committed) or mid-replace (committed, old file
        # not yet deleted): nothing refers to them, so they would otherwise stay on disk for good.
        photos.sweep(data_dir, recipes_repo.photo_paths(conn))
        # Resolved rows built by another version (or never, after the migration that added them) are rebuilt
        # before serving, so search never reads rows the current rules did not make.
        resolved.ensure_current(conn)
    finally:
        conn.close()
    app.state.db_path = data_dir / db.DATABASE_FILENAME

    @app.get('/api/health')
    def health() -> dict[str, str]:
        return {'status': 'ok'}

    app.include_router(catalogue.router)
    app.include_router(recipes.router)
    app.include_router(recipe_view.router)
    app.include_router(units.router)
    app.include_router(variants.router)
    app.include_router(derived_tags.router)
    app.include_router(search.router)
    app.include_router(settings_api.router)
    install_error_handlers(app)

    return app


def run() -> None:
    import uvicorn

    settings = Settings()
    uvicorn.run(create_app(), host=settings.host, port=settings.port)
