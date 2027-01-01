"""The conversion in a process of its own.

It is slow, CPU-bound Python on top of a library that isn't thread-safe. Here it can't hold
up the app's replies, runs one page at a time, and takes nothing down if PDFium crashes.
"""

import logging
import os
import pickle
import signal
import subprocess
import sys
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, cast

from read_with_me.storage import Rect
from read_with_me.text_mode.converter import CONVERTER_VERSION, ConvertedPage, Converter
from read_with_me.text_mode.pictures import Purpose

log = logging.getLogger(__name__)

WORKER_COMMAND = (sys.executable, "-m", "read_with_me.text_mode.worker")
# After this long a page counts as hanging, while the reader waits for the others. Real ones
# took at most 0.3 s, and the first page of a book, which needs the whole book read, 3 s.
_PAGE_SECONDS = 5.0
_FIRST_PAGE_SECONDS = 15.0


@dataclass(frozen=True)
class BookFiles:
    pdf: Path
    text: Path


class WorkerDiedError(Exception):
    """The process ended, or was ended, before it answered."""


class UnreadablePageError(Exception):
    """PDFium can't open the book or load the page, not even to show a picture of it."""


class PageWorker:
    """Starts the process when it is first needed. Call it from one thread at a time; only
    stop() may come from another."""

    def __init__(
        self, command: Sequence[str] = WORKER_COMMAND, version: int = CONVERTER_VERSION
    ) -> None:
        """version is that of the converter the command runs."""
        self.version = version
        self._command = list(command)
        self._process: subprocess.Popen[bytes] | None = None
        self._has_read: BookFiles | None = None  # the book the process has converted pages of
        self._starting = threading.Lock()

    def convert(self, book: BookFiles, number: int) -> ConvertedPage:
        return cast(ConvertedPage, self._call("convert", book, number))

    def whole_page(self, book: BookFiles, number: int) -> ConvertedPage:
        """The page as one picture, without trying to read it."""
        return cast(ConvertedPage, self._call("whole_page", book, number))

    def picture(self, book: BookFiles, number: int, region: Rect, purpose: Purpose) -> bytes:
        return cast(bytes, self._call("picture", book, number, region, purpose))

    def stop(self) -> None:
        """Ends the process at once: it writes no files, so nothing is left half done.
        A call in progress raises WorkerDiedError. The next call starts a new process."""
        with self._starting:
            process, self._process = self._process, None
        if process is not None:
            process.kill()
            process.wait()

    def _call(self, method: str, book: BookFiles, *arguments: object) -> object:
        process = self._running_process()
        assert process.stdin and process.stdout
        if self._has_read != book:
            self._has_read = None  # the process keeps one book open
        first = method == "convert" and self._has_read is None
        timer = threading.Timer(_FIRST_PAGE_SECONDS if first else _PAGE_SECONDS, process.kill)
        timer.daemon = True
        timer.start()
        try:
            pickle.dump((method, book, arguments), process.stdin)
            process.stdin.flush()
            succeeded, result = pickle.load(process.stdout)
        except (EOFError, OSError, ValueError, pickle.UnpicklingError) as error:
            process.kill()
            process.wait()
            raise WorkerDiedError("the conversion process ended") from error
        finally:
            timer.cancel()
        if not succeeded:
            raise UnreadablePageError(result)
        if first:
            self._has_read = book
        return result

    def _running_process(self) -> subprocess.Popen[bytes]:
        with self._starting:
            if self._process is None or self._process.poll() is not None:
                self._has_read = None
                self._process = subprocess.Popen(
                    self._command, stdin=subprocess.PIPE, stdout=subprocess.PIPE
                )
            return self._process


def serve(open_book: Callable[[Path, Path], Converter] = Converter) -> None:
    """The process itself: answers requests until the app closes the pipe, which also
    happens when the app crashes."""
    # Ctrl-C reaches every process of the terminal; the app decides when this one ends.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    requests = sys.stdin.buffer
    responses = os.fdopen(os.dup(sys.stdout.fileno()), "wb")
    # Nothing printed by accident may get between the answers.
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    books = _OpenBook(open_book)
    while (request := _next_request(requests)) is not None:
        method, files, arguments = request
        try:
            answer = (True, getattr(books.get(files), method)(*arguments))
        except Exception as error:
            answer = (False, type(error).__name__)
        pickle.dump(answer, responses)
        responses.flush()


def _next_request(requests: BinaryIO) -> tuple[str, BookFiles, tuple[object, ...]] | None:
    try:
        return cast(tuple[str, BookFiles, tuple[object, ...]], pickle.load(requests))
    except EOFError:
        return None


class _OpenBook:
    """Keeps one book open: pages are mostly asked for book by book."""

    def __init__(self, open_book: Callable[[Path, Path], Converter]) -> None:
        self._open = open_book
        self._files: BookFiles | None = None
        self._converter: Converter | None = None

    def get(self, files: BookFiles) -> Converter:
        if self._converter is None or files != self._files:
            if self._converter is not None:
                self._converter.close()
                self._converter = None
            self._converter = self._open(files.pdf, files.text)
            self._files = files
        return self._converter


if __name__ == "__main__":
    serve()
