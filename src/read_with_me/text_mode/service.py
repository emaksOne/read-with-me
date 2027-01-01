"""Converted books: which page is converted next, and where the results are kept.

The results live outside the books' own directories, where the assistant's tools work:

    text-mode/<book id>/v<converter version>/<page>.json
                                            /<page>-<picture>.webp

A page's JSON is written last, so a page with JSON is complete. Whatever is missing, for
example after a restart, is converted when the book is opened again.
"""

import asyncio
import json
import logging
import os
import shutil
import threading
from collections import OrderedDict
from collections.abc import Iterator
from concurrent.futures import Future
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from read_with_me.ingestion import PDF_FILENAME, TEXT_FILENAME, book_dir
from read_with_me.storage import Book
from read_with_me.text_mode.converter import CONVERTER_VERSION, ConvertedPage
from read_with_me.text_mode.pictures import Purpose
from read_with_me.text_mode.worker import (
    BookFiles,
    PageWorker,
    UnreadablePageError,
    WorkerDiedError,
)

log = logging.getLogger(__name__)

# After this long without work the process ends, which frees its memory.
_IDLE_SECONDS = 60.0


class PageUnavailableError(Exception):
    """There is no text mode for this page: it can't be read, or the app is stopping."""


class BookDeletedError(Exception):
    pass


@dataclass(frozen=True)
class _Job:
    book_id: int
    page: int
    # Set for a picture, which is made from a converted page on request.
    picture: tuple[tuple[float, float, float, float], Purpose] | None = None


@dataclass
class _OpenBook:
    """A book whose pages are being converted in the background."""

    page_count: int
    focus: int  # the page asked for last
    pending: set[int] | None = None  # None until the disk has been looked at
    failed: set[int] = field(default_factory=set)  # not tried again until asked for

    def next_page(self) -> int | None:
        """The closest to the page being read, the following one first."""
        return min(
            (self.pending or set()) - self.failed,
            key=lambda page: (abs(page - self.focus), page < self.focus),
            default=None,
        )


class TextMode:
    """Its one thread gives the worker one job at a time: first pictures the reader is
    waiting for, then pages, then the rest of the book opened last."""

    def __init__(self, books_dir: Path, results_dir: Path, worker: PageWorker) -> None:
        self._books_dir = books_dir
        self._results_dir = results_dir
        self._worker = worker
        self._changed = threading.Condition()  # guards everything below
        self._waiting: OrderedDict[_Job, Future[bytes]] = OrderedDict()
        self._running: _Job | None = None
        self._books: OrderedDict[int, _OpenBook] = OrderedDict()  # opened last comes last
        self._deleted: set[int] = set()
        self._stopping = False
        self._thread: threading.Thread | None = None
        # Held while files are written or removed, so that nothing is written after a delete.
        self._files = threading.Lock()

    # --- For the API

    async def page(self, book: Book, number: int) -> bytes:
        """The page's JSON, converted now if need be. Converts the rest of the book
        afterwards, from this page outwards. Raises PageUnavailableError, BookDeletedError."""
        self._open(book, number)
        try:
            return self._page_path(book.id, number).read_bytes()
        except FileNotFoundError:
            return await self._result(_Job(book.id, number))

    async def picture(
        self, book: Book, number: int, picture_id: int, purpose: Purpose | None
    ) -> bytes | None:
        """A picture of the page as WebP, or as PNG for the chat; None if there is no such
        picture. Without a purpose, it is the one to show between the text."""
        page = json.loads(await self.page(book, number))
        box = next((p["box"] for p in _pictures(page) if p["id"] == picture_id), None)
        if box is None:
            return None
        if purpose is not None:
            fractions = cast(tuple[float, float, float, float], tuple(box))
            return await self._result(_Job(book.id, number, (fractions, purpose)))
        try:
            return self._picture_path(book.id, number, picture_id).read_bytes()
        except FileNotFoundError:
            return None

    def forget(self, book_id: int) -> None:
        """Removes a deleted book's results and stops working on it."""
        with self._changed:
            self._deleted.add(book_id)  # for good: ids are never reused
            self._books.pop(book_id, None)
            for job in [job for job in self._waiting if job.book_id == book_id]:
                self._waiting.pop(job).set_exception(BookDeletedError())
            if self._running and self._running.book_id == book_id:
                self._worker.stop()
        with self._files:
            _remove_directory(self._results_dir / str(book_id))

    def stop(self) -> None:
        with self._changed:
            self._stopping = True
            while self._waiting:
                self._waiting.popitem()[1].set_exception(PageUnavailableError())
            self._changed.notify_all()
        self._worker.stop()
        while self._thread and self._thread.is_alive():
            self._thread.join(0.1)
            self._worker.stop()  # the last job may have been about to start it

    def _open(self, book: Book, number: int) -> None:
        with self._changed:
            if book.id in self._deleted:
                raise BookDeletedError
            opened = self._books.setdefault(book.id, _OpenBook(book.page_count, number))
            opened.focus = number
            self._books.move_to_end(book.id)
            self._wake()

    async def _result(self, job: _Job) -> bytes:
        with self._changed:
            if job.book_id in self._deleted:
                raise BookDeletedError
            if self._stopping:
                raise PageUnavailableError
            # A second device waits for the same conversion.
            future = self._waiting.setdefault(job, Future())
            self._wake()
        # Shielded: a reader who goes away doesn't cancel it for the others.
        return await asyncio.shield(asyncio.wrap_future(future))

    def _wake(self) -> None:
        if self._thread is None and not self._stopping:
            self._thread = threading.Thread(target=self._run, name="text-mode", daemon=True)
            self._thread.start()
        self._changed.notify_all()

    # --- The thread

    def _run(self) -> None:
        while (job := self._next_job()) is not None:
            result: bytes | None = None
            error: Exception = PageUnavailableError()
            try:
                result = self._do(job)
            except BookDeletedError as deleted:
                error = deleted
            except (WorkerDiedError, UnreadablePageError, OSError) as failure:
                if not self._stopping:
                    log.warning("No text mode for page %d of book %d: %s", job.page, job.book_id, failure)
            except Exception:
                log.exception("Text mode failed for page %d of book %d", job.page, job.book_id)
            with self._changed:
                self._running = None
                if (book := self._books.get(job.book_id)) and job.picture is None:
                    (book.failed.add if result is None else book.failed.discard)(job.page)
                    if result is not None and book.pending is not None:
                        book.pending.discard(job.page)
                future = self._waiting.pop(job, None)
            if future is None:
                continue
            if result is None:
                future.set_exception(error)
            else:
                future.set_result(result)

    def _next_job(self) -> _Job | None:
        """Waits for work; None once the app is stopping."""
        with self._changed:
            while not self._stopping:
                job = self._first_waiting() or self._first_in_background()
                if job:
                    self._running = job
                    return job
                if not self._changed.wait(_IDLE_SECONDS):
                    self._worker.stop()
            return None

    def _first_waiting(self) -> _Job | None:
        # It stays in the queue until it is done, for others who ask for the same.
        return next((job for job in self._waiting if job.picture), None) or next(
            iter(self._waiting), None
        )

    def _first_in_background(self) -> _Job | None:
        for book_id, book in reversed(self._books.items()):
            if book.pending is None:
                book.pending = self._missing_pages(book_id, book.page_count)
            page = book.next_page()
            if page is not None:
                return _Job(book_id, page)
        return None

    def _missing_pages(self, book_id: int, page_count: int) -> set[int]:
        with self._files:
            current = self._version_dir(book_id)
            if current.parent.is_dir():
                for path in current.parent.iterdir():
                    if path.is_dir() and path != current:  # from an older converter
                        _remove_directory(path)
            done = {path.stem for path in current.glob("*.json")}
        return {page for page in range(1, page_count + 1) if str(page) not in done}

    def _do(self, job: _Job) -> bytes:
        directory = book_dir(self._books_dir, job.book_id)
        files = BookFiles(directory / PDF_FILENAME, directory / TEXT_FILENAME)
        if job.picture:
            return self._worker.picture(files, job.page, *job.picture)
        try:
            # Asked for just before the background got to it.
            return self._page_path(job.book_id, job.page).read_bytes()
        except FileNotFoundError:
            pass
        try:
            converted = self._worker.convert(files, job.page)
        except WorkerDiedError:
            if self._stopping:
                raise
            if job.book_id in self._deleted:
                raise BookDeletedError from None
            log.warning("Converting page %d of book %d crashed", job.page, job.book_id)
            converted = self._worker.whole_page(files, job.page)
        self._save(job, converted)
        return converted.json

    # --- The files

    def _save(self, job: _Job, converted: ConvertedPage) -> None:
        with self._files:
            if job.book_id in self._deleted:
                raise BookDeletedError
            self._version_dir(job.book_id).mkdir(parents=True, exist_ok=True)
            for picture_id, picture in enumerate(converted.pictures):
                _write(self._picture_path(job.book_id, job.page, picture_id), picture)
            _write(self._page_path(job.book_id, job.page), converted.json)

    def _version_dir(self, book_id: int) -> Path:
        return self._results_dir / str(book_id) / f"v{CONVERTER_VERSION}"

    def _page_path(self, book_id: int, page: int) -> Path:
        return self._version_dir(book_id) / f"{page}.json"

    def _picture_path(self, book_id: int, page: int, picture_id: int) -> Path:
        return self._version_dir(book_id) / f"{page}-{picture_id}.webp"


def _pictures(content: Any) -> Iterator[dict[str, Any]]:
    """Every picture in a page's JSON, also those inside a line or a caption."""
    if isinstance(content, dict):
        if "picture" in content:
            yield content["picture"]
        for value in content.values():
            yield from _pictures(value)
    elif isinstance(content, list):
        for value in content:
            yield from _pictures(value)


def _write(path: Path, data: bytes) -> None:
    """Atomically: the file is complete or not there. The temporary name is always the
    same, so that one left by a crash is replaced when the page is converted again."""
    temporary = path.with_name(f"{path.name}.tmp")
    temporary.write_bytes(data)
    os.replace(temporary, path)


def _remove_directory(path: Path) -> None:
    try:
        shutil.rmtree(path)
    except FileNotFoundError:
        pass
    except OSError as error:
        log.warning("Could not remove %s: %s", path, error)
