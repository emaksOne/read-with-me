"""The log file of phone mode: when the Mac was held awake and why, and when it slept.

It outlives the terminal, so the morning after can be explained. Never write anything
private to it: no pairing secret or code, cookie, URL, IP address, book title or chat text.
"""

import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager
from logging.handlers import RotatingFileHandler
from pathlib import Path

MAX_BYTES = 1_000_000
OLD_FILES = 3

# One line per event. They go to the file only, and nowhere while no file is open.
events = logging.getLogger("read_with_me.phone_mode_events")
events.propagate = False
events.addHandler(logging.NullHandler())

log = logging.getLogger(__name__)


class _LogFile(RotatingFileHandler):
    """Warns once in the terminal if a line can't be written, and the app carries on."""

    _warned = False

    def handleError(self, record: logging.LogRecord) -> None:
        if not self._warned:
            self._warned = True
            log.warning("Some events are missing from %s: it can't be written", self.baseFilename)


@contextmanager
def writing_to(path: Path) -> Iterator[None]:
    """Adds the events to the file, or only warns if it can't be opened."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handler = _LogFile(path, maxBytes=MAX_BYTES, backupCount=OLD_FILES, encoding="utf-8")
    except OSError as error:
        log.warning("Phone mode runs without its log file %s: %s", path, error)
        yield
        return
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%Y-%m-%d %H:%M:%S %z"))
    events.addHandler(handler)
    events.setLevel(logging.INFO)
    try:
        yield
    finally:
        events.removeHandler(handler)
        try:
            handler.close()
        except OSError:
            pass  # A full disk: the warning was given when the line was written.


def time_of_day(timestamp: float) -> str:
    return time.strftime("%H:%M:%S", time.localtime(timestamp))


def duration(seconds: float) -> str:
    """Such as 7h58m, 16m40s, 30m or 5s."""
    minutes, rest = divmod(max(0, int(seconds)), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}h{minutes}m"
    if minutes:
        return f"{minutes}m{rest}s" if rest else f"{minutes}m"
    return f"{rest}s"
