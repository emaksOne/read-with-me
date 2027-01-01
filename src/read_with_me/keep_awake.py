"""Keeps the Mac from idle sleep in phone mode, and lets it sleep soon after the reader does.

The Mac is held awake from the start of phone mode until whichever comes first:
INACTIVITY_LIMIT without activity (coming back holds it again), or HARD_LIMIT after the
start (final). Activity is a heartbeat from the phone, or a reply in progress.
"""

import asyncio
import logging
import os
import subprocess
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Protocol

INACTIVITY_LIMIT = 30 * 60
HARD_LIMIT = 2 * 60 * 60
# Short, because the limits are in wall-clock time and a timer may pause while the Mac sleeps.
CHECK_EVERY = 5.0

log = logging.getLogger(__name__)


class SleepBlocker(Protocol):
    """How the Mac is held awake. Both may be called again with nothing to change."""

    def hold(self) -> None: ...

    def release(self) -> None: ...


class Caffeinate:
    """Prevents idle sleep only: the display still turns off, and no setting is changed."""

    def __init__(self) -> None:
        self._process: subprocess.Popen[bytes] | None = None
        self._failed = False

    def hold(self) -> None:
        if self._process is not None and self._process.poll() is None:
            return
        try:
            # -w: caffeinate also ends when this process does, however that happens.
            self._process = subprocess.Popen(
                ["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                # Ctrl+C in the terminal is the app's to handle.
                start_new_session=True,
            )
            self._failed = False
        except OSError as error:
            if not self._failed:
                log.warning("The Mac can't be kept awake: %s", error)
            self._failed = True

    def release(self) -> None:
        if self._process is None:
            return
        self._process.kill()
        self._process.wait()
        self._process = None


class KeepAwake:
    """Used on the event loop only, once running() is entered."""

    def __init__(
        self,
        blocker: SleepBlocker,
        clock: Callable[[], float] = time.time,
        check_every: float = CHECK_EVERY,
    ) -> None:
        self._blocker = blocker
        self._clock = clock
        self._check_every = check_every
        self._reply_in_progress: Callable[[], bool] = lambda: False
        self._last_active = 0.0
        self.limit = 0.0
        # Latched, so nothing holds the Mac again even if its clock is set back.
        self._over = False

    @asynccontextmanager
    async def running(self, reply_in_progress: Callable[[], bool]) -> AsyncIterator[None]:
        """Phone mode, from its start to its end."""
        self._reply_in_progress = reply_in_progress
        self._last_active = self._clock()
        self.limit = self._last_active + HARD_LIMIT
        self._update(self._last_active)
        timer = asyncio.create_task(self._watch_the_clock())
        try:
            yield
        finally:
            timer.cancel()
            self._blocker.release()

    def phone_is_in_use(self) -> float:
        """Counts as activity now. Returns the seconds left until the hard limit."""
        now = self._last_active = self._clock()
        self._update(now)
        return 0.0 if self._over else self.limit - now

    async def _watch_the_clock(self) -> None:
        while True:
            await asyncio.sleep(self._check_every)
            self._update(self._clock())

    def _update(self, now: float) -> None:
        if self._reply_in_progress():
            self._last_active = now
        self._over = self._over or now >= self.limit
        if self._over or now - self._last_active >= INACTIVITY_LIMIT:
            self._blocker.release()
        else:
            self._blocker.hold()
