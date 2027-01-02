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
from typing import Literal, Protocol

from read_with_me.phone_mode_log import duration, events, time_of_day

INACTIVITY_LIMIT = 30 * 60
HARD_LIMIT = 2 * 60 * 60
# Short, because the limits are in wall-clock time and a timer may pause while the Mac sleeps.
CHECK_EVERY = 5.0
# A check this late means that the Mac was probably asleep.
LATE_AFTER = 30.0
# Three heartbeats. Locking the phone sends nothing, so their absence is the only sign.
PHONE_QUIET_AFTER = 45.0

Activity = Literal["start", "phone", "reply"]
HoldReason = Literal["start", "phone_active", "reply", "clock_set_back"]
ReleaseReason = Literal["inactivity", "limit", "stop"]

log = logging.getLogger(__name__)


class SleepBlocker(Protocol):
    """How the Mac is held awake. hold and release may be called again with nothing to change."""

    @property
    def pid(self) -> int | None:
        """The process that holds the Mac awake, or None while nothing does."""

    def hold(self) -> None: ...

    def release(self) -> None: ...


class Caffeinate:
    """Prevents idle sleep only: the display still turns off, and no setting is changed."""

    def __init__(self, program: str = "/usr/bin/caffeinate") -> None:
        self._program = program
        self._process: subprocess.Popen[bytes] | None = None
        self._failed = False
        # It ended before a later hold() saw it running, so the next one may do the same.
        self._ends_at_once = False
        self._seen_running = False

    @property
    def pid(self) -> int | None:
        if self._process is None or self._ends_at_once:
            return None
        return self._process.pid

    def hold(self) -> None:
        self._forget_if_ended()
        if self._process is not None:
            self._seen_running = True
            self._ends_at_once = False
            return
        try:
            # -w: caffeinate also ends when this process does, however that happens.
            self._process = subprocess.Popen(
                [self._program, "-i", "-w", str(os.getpid())],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                # Ctrl+C in the terminal is the app's to handle.
                start_new_session=True,
            )
            self._failed = self._seen_running = False
        except OSError as error:
            if not self._failed:
                log.warning("The Mac can't be kept awake: %s", error)
                events.info("caffeinate can't start error=%s", error)
            self._failed = True

    def release(self) -> None:
        self._forget_if_ended()
        self._ends_at_once = False
        if self._process is None:
            return
        self._process.kill()
        self._process.wait()
        self._process = None

    def _forget_if_ended(self) -> None:
        if self._process is not None and (exit_code := self._process.poll()) is not None:
            if not self._ends_at_once:
                events.info("caffeinate ended by itself exit_code=%s", exit_code)
            self._ends_at_once = not self._seen_running
            self._process = None


class KeepAwake:
    """Used on the event loop only, once running() is entered. Logs each change of state."""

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
        # The rest is for the log only.
        self._last_active_source: Activity = "start"
        self._should_hold = False
        self._held_by: int | None = None
        self._last_heartbeat: float | None = None
        self._phone_active = False
        self._last_look = 0.0

    @asynccontextmanager
    async def running(self, reply_in_progress: Callable[[], bool]) -> AsyncIterator[None]:
        """Phone mode, from its start to its end."""
        self._reply_in_progress = reply_in_progress
        self._last_active = self._last_look = self._clock()
        self.limit = self._last_active + HARD_LIMIT
        events.info(
            "phone mode started pid=%d limit=%s inactivity=%s",
            os.getpid(),
            time_of_day(self.limit),
            duration(INACTIVITY_LIMIT),
        )
        self._update(self._last_active, "start")
        timer = asyncio.create_task(self._watch_the_clock())
        try:
            yield
        finally:
            timer.cancel()
            self._notice_silence(self._clock())
            self._let_go("stop")
        # Not reached when phone mode ends with an error.
        events.info("phone mode stopped normally")

    def phone_is_in_use(self) -> float:
        """Counts as activity now. Returns the seconds left until the hard limit."""
        now = self._clock()
        self._notice_silence(now)
        if now >= self.limit:
            # Lets go before this visit counts, so the log tells the activity before it.
            self._update(now, "phone_active")
        away = None if self._last_heartbeat is None else now - self._last_heartbeat
        self._last_active = self._last_heartbeat = now
        self._last_active_source = "phone"
        self._update(now, "phone_active")
        seconds_left = 0.0 if self._over else self.limit - now
        if not self._phone_active:
            self._phone_active = True
            events.info(
                "phone active away=%s hold=%s limit=%s",
                "not_seen_before" if away is None else duration(away),
                "no" if self._held_by is None else "yes",
                "passed" if self._over else duration(seconds_left),
            )
        return seconds_left

    def reply_changed(self, in_progress: bool) -> None:
        """For the log only: the checks find out by themselves whether a reply counts."""
        self._notice_silence(self._clock())
        events.info("reply started" if in_progress else "reply ended")

    async def _watch_the_clock(self) -> None:
        while True:
            await asyncio.sleep(self._check_every)
            now = self._clock()
            self._notice_silence(now)
            # Without a reply, only a clock that was set back makes a check hold the Mac again.
            self._update(now, "reply" if self._reply_in_progress() else "clock_set_back")

    def _notice_silence(self, now: float) -> None:
        """Logs that the Mac slept or the phone went quiet. Comes before anything else that
        happens now, whether a check or a request is the first to run after the sleep."""
        since_last_look = now - self._last_look
        if since_last_look > self._check_every + LATE_AFTER:
            events.info(
                "mac was probably asleep from=%s to=%s duration=%s",
                time_of_day(self._last_look),
                time_of_day(now),
                duration(since_last_look),
            )
        elif since_last_look < 0 and self._last_heartbeat is not None:
            # The clock was set back: keep the time since the heartbeat.
            self._last_heartbeat += since_last_look
        self._last_look = now
        if (
            self._phone_active
            and self._last_heartbeat is not None
            and now - self._last_heartbeat >= PHONE_QUIET_AFTER
        ):
            self._phone_active = False
            events.info("phone quiet last_heartbeat=%s", time_of_day(self._last_heartbeat))

    def _update(self, now: float, hold_reason: HoldReason) -> None:
        """Holds the Mac or lets it go; hold_reason is logged if a new hold starts."""
        if self._reply_in_progress():
            self._last_active = now
            self._last_active_source = "reply"
        self._over = self._over or now >= self.limit
        inactive_from = self._last_active + INACTIVITY_LIMIT
        if self._over or now >= inactive_from:
            # Both may have passed while the Mac slept: the first one counts.
            inactive = inactive_from <= now and inactive_from < self.limit
            self._let_go("inactivity" if inactive else "limit")
        else:
            self._hold(hold_reason)

    def _hold(self, reason: HoldReason) -> None:
        self._blocker.hold()
        pid = self._blocker.pid
        if pid is not None and pid != self._held_by:
            # Already meant to hold: the process had ended, or could not start before.
            logged_reason = "retry" if self._should_hold else reason
            events.info("hold started reason=%s caffeinate=%d", logged_reason, pid)
        self._held_by = pid
        self._should_hold = True

    def _let_go(self, reason: ReleaseReason) -> None:
        self._blocker.release()
        if self._held_by is not None:
            events.info(
                "hold ended reason=%s last_activity=%s source=%s",
                reason,
                time_of_day(self._last_active),
                self._last_active_source,
            )
        self._held_by = None
        self._should_hold = False
