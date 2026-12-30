"""FastAPI application factory: one process serving the API and the static frontend."""

import asyncio
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import RequestResponseEndpoint

from read_with_me.artifacts_api import router as artifacts_router
from read_with_me.bookmarks_api import router as bookmarks_router
from read_with_me.books_api import router as books_router
from read_with_me.bundled_book import ARCHIVE_FILENAME, set_up_bundled_book
from read_with_me.chat_service import ChatService
from read_with_me.chats_api import router as chats_router
from read_with_me.claude_provider import ClaudeProvider
from read_with_me.config import Config
from read_with_me.highlights_api import router as highlights_router
from read_with_me.ingestion import backfill_table_of_contents, book_dir
from read_with_me.line_finder import LineFinder, find_lines_with_vision
from read_with_me.page_processing import BundledBook
from read_with_me.processed_pages_api import router as processed_pages_router
from read_with_me.provider import ChatProvider
from read_with_me.replies_api import router as replies_router
from read_with_me.storage import Storage
from read_with_me.translate_api import router as translate_router

STATIC_DIR = Path(__file__).parent / "static"


def create_app(
    config: Config,
    provider: ChatProvider | None = None,
    find_lines: LineFinder = find_lines_with_vision,
) -> FastAPI:
    """The app; provider defaults to Claude through the reader's subscription, and lines of
    text on a page image are found by macOS."""
    chat_provider = provider if provider is not None else ClaudeProvider()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        storage = Storage(config.data_dir)
        app.state.storage = storage
        app.state.books_dir = config.data_dir / "books"
        bundled_id = set_up_bundled_book(
            storage, app.state.books_dir, config.data_dir / ARCHIVE_FILENAME
        )
        bundled: BundledBook | None = None
        if bundled_id is not None:
            bundled = BundledBook(
                bundled_id,
                book_dir(app.state.books_dir, bundled_id),
                chat_provider,
                config.default_model,
                find_lines,
            )
            bundled.pages.update_book_text()
        app.state.bundled_book = bundled
        app.state.default_model = config.default_model
        chat_service = ChatService(
            storage, chat_provider, app.state.books_dir, web_search=config.web_search
        )
        app.state.chat_service = chat_service
        # Books added before default bookmarks existed get theirs, off the start-up path.
        backfill_done = threading.Event()
        app.state.toc_backfill_done = backfill_done

        def backfill() -> None:
            try:
                backfill_table_of_contents(storage, app.state.books_dir)
            finally:
                backfill_done.set()

        backfill_task = asyncio.create_task(asyncio.to_thread(backfill))
        try:
            yield
        finally:
            await backfill_task
            # A reply still running at shutdown is saved as stopped before storage closes.
            await chat_service.stop()
            storage.close()

    app = FastAPI(title="Read With Me", lifespan=lifespan)

    @app.middleware("http")
    async def revalidate_frontend(
        request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        # Frontend files are always revalidated, so edits show up on a plain reload.
        response = await call_next(request)
        if not request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-cache"
        return response

    app.include_router(books_router)
    app.include_router(chats_router)
    app.include_router(replies_router)
    app.include_router(artifacts_router)
    app.include_router(highlights_router)
    app.include_router(bookmarks_router)
    app.include_router(translate_router)
    app.include_router(processed_pages_router)
    # API routers are included above this line as features arrive; the static
    # mount comes last so it never shadows /api/*.
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
    return app
