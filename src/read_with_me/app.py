"""FastAPI application factory: one process serving the API and the static frontend."""

import asyncio
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, nullcontext
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import RequestResponseEndpoint

from read_with_me.access_gate import AccessGate
from read_with_me.artifacts_api import router as artifacts_router
from read_with_me.bookmarks_api import router as bookmarks_router
from read_with_me.books_api import router as books_router
from read_with_me.chat_service import ChatService
from read_with_me.chats_api import router as chats_router
from read_with_me.claude_provider import ClaudeProvider
from read_with_me.config import Config
from read_with_me.highlights_api import router as highlights_router
from read_with_me.ingestion import backfill_table_of_contents
from read_with_me.keep_awake import Caffeinate, KeepAwake
from read_with_me.pairing import Pairing, PairingCode
from read_with_me.phone_api import router as phone_router
from read_with_me.provider import ChatProvider
from read_with_me.replies_api import router as replies_router
from read_with_me.storage import Storage
from read_with_me.text_mode.service import TextMode
from read_with_me.text_mode.worker import PageWorker
from read_with_me.text_mode_api import router as text_mode_router
from read_with_me.translate_api import router as translate_router

STATIC_DIR = Path(__file__).parent / "static"


async def end_open_requests(app: FastAPI) -> None:
    """Ends what a request may be waiting on for long, when the app is quitting: pages being
    converted, and the reply in progress, which is saved as stopped."""
    await asyncio.to_thread(app.state.text_mode.stop)
    await app.state.chat_service.stop()


def create_app(
    config: Config,
    provider: ChatProvider | None = None,
    keep_awake: KeepAwake | None = None,
    page_worker: PageWorker | None = None,
    pairing_code: PairingCode | None = None,
) -> FastAPI:
    """The app; provider defaults to Claude through the reader's subscription, keep_awake
    (used in phone mode only) to holding this Mac awake for real, page_worker to the process
    that converts pages for text mode. Without a pairing_code only the QR link pairs."""
    chat_provider = provider if provider is not None else ClaudeProvider()
    awake = (keep_awake or KeepAwake(Caffeinate())) if config.phone else None

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        storage = Storage(config.data_dir)
        app.state.storage = storage
        app.state.books_dir = config.data_dir / "books"
        app.state.default_model = config.default_model
        text_mode = TextMode(
            app.state.books_dir, config.data_dir / "text-mode", page_worker or PageWorker()
        )
        app.state.text_mode = text_mode
        chat_service = ChatService(
            storage,
            chat_provider,
            app.state.books_dir,
            web_search=config.web_search,
            on_reply_change=awake.reply_changed if awake else lambda in_progress: None,
        )
        app.state.chat_service = chat_service
        app.state.keep_awake = awake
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
            # Any chat's or thread's reply, also one the Mac's own browser asked for.
            def reply_in_progress() -> bool:
                return chat_service.replying_chat_id is not None

            async with awake.running(reply_in_progress) if awake else nullcontext():
                yield
        finally:
            await end_open_requests(app)
            await backfill_task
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

    # Added last, so it stands in front of everything above and every route below.
    app.add_middleware(
        AccessGate, pairing=Pairing(config.data_dir), phone=config.phone, code=pairing_code
    )

    app.include_router(books_router)
    app.include_router(chats_router)
    app.include_router(replies_router)
    app.include_router(artifacts_router)
    app.include_router(highlights_router)
    app.include_router(bookmarks_router)
    app.include_router(translate_router)
    app.include_router(phone_router)
    app.include_router(text_mode_router)
    # API routers are included above this line as features arrive; the static
    # mount comes last so it never shadows /api/*.
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
    return app
