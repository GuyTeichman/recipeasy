from pathlib import Path

from fastapi import FastAPI

from recipeasy import db
from recipeasy.api import catalogue, recipe_view, recipes, units
from recipeasy.api.errors import install_error_handlers
from recipeasy.config import Settings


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
    db.open_database(data_dir).close()
    app.state.db_path = data_dir / db.DATABASE_FILENAME

    @app.get('/api/health')
    def health() -> dict[str, str]:
        return {'status': 'ok'}

    app.include_router(catalogue.router)
    app.include_router(recipes.router)
    app.include_router(recipe_view.router)
    app.include_router(units.router)
    install_error_handlers(app)

    return app


def run() -> None:
    import uvicorn

    settings = Settings()
    uvicorn.run(create_app(), host=settings.host, port=settings.port)
