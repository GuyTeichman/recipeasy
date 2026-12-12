from pathlib import Path

from fastapi import FastAPI

from recipeasy.config import Settings


def create_app(data_dir: Path | None = None) -> FastAPI:
    settings = Settings()
    data_dir = Path(data_dir) if data_dir is not None else settings.data_dir
    data_dir.mkdir(parents=True, exist_ok=True)

    app = FastAPI(title='Recipeasy')
    app.state.data_dir = data_dir

    @app.get('/api/health')
    def health() -> dict[str, str]:
        return {'status': 'ok'}

    return app


def run() -> None:
    import uvicorn

    settings = Settings()
    uvicorn.run(create_app(), host=settings.host, port=settings.port)
