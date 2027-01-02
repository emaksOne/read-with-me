"""Test-only stand-ins for the clock and for macOS's sleep prevention."""

import time


class FakeClock:
    """A wall clock the test moves by hand."""

    def __init__(self) -> None:
        self._now = 1_800_000_000.0
        self._reads = 0

    def __call__(self) -> float:
        self._reads += 1
        return self._now

    def jump(self, *, minutes: float) -> None:
        """Moves the clock without waiting for the app to notice."""
        self._now += minutes * 60

    def advance(self, *, minutes: float) -> None:
        """Moves the clock and returns once the app has noticed by itself, with no request."""
        self.jump(minutes=minutes)
        # The app acts on each reading before it takes the next, so after two of them it
        # has acted on the new time at least once.
        enough = self._reads + 2
        give_up = time.monotonic() + 5
        while self._reads < enough:
            assert time.monotonic() < give_up, "the app never looks at the clock by itself"
            time.sleep(0.001)


class RecordingSleepBlocker:
    """Knows whether the Mac would be kept awake now, and whether it ever was."""

    def __init__(self) -> None:
        self.holding = False
        self.ever_held = False

    @property
    def pid(self) -> int | None:
        return 4321 if self.holding else None

    def hold(self) -> None:
        self.holding = self.ever_held = True

    def release(self) -> None:
        self.holding = False
