"""FastAPI application factory: one process serving the API and the static frontend."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from read_with_me.books_api import router as books_router
from read_with_me.chats_api import router as chats_router
from read_with_me.config import Config
from read_with_me.storage import Storage

STATIC_DIR = Path(__file__).parent / "static"


def create_app(config: Config) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        storage = Storage(config.data_dir)
        app.state.storage = storage
        app.state.books_dir = config.data_dir / "books"
        app.state.default_model = config.default_model
        try:
            yield
        finally:
            storage.close()

    app = FastAPI(title="Read With Me", lifespan=lifespan)
    app.include_router(books_router)
    app.include_router(chats_router)
    # API routers are included above this line as features arrive; the static
    # mount comes last so it never shadows /api/*.
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
    return app
