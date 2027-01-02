"""Phone mode keeps the Mac awake while the reader reads, and lets it sleep soon after."""

import os
import re
import signal
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from read_with_me.app import create_app
from read_with_me.config import Config
from read_with_me.keep_awake import Caffeinate, KeepAwake
from read_with_me.phone_mode_log import writing_to
from read_with_me.provider import Done, TextDelta
from tests.chat_helpers import add_book, ask, new_chat
from tests.clients import NETWORK, mac_client, other_device, paired_phone
from tests.fake_provider import FakeProvider, Pause
from tests.fake_sleep import FakeClock, RecordingSleepBlocker


@pytest.fixture
def phone_config(config: Config) -> Config:
    return replace(config, phone=NETWORK)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def mac() -> RecordingSleepBlocker:
    return RecordingSleepBlocker()


@pytest.fixture
def keep_awake(clock: FakeClock, mac: RecordingSleepBlocker) -> KeepAwake:
    return KeepAwake(mac, clock=clock, check_every=0.001)


@pytest.fixture
def browser(
    phone_config: Config, provider: FakeProvider, keep_awake: KeepAwake
) -> Iterator[TestClient]:
    """The Mac's own browser, on the running app."""
    with mac_client(create_app(phone_config, provider=provider, keep_awake=keep_awake)) as client:
        yield client


@pytest.fixture
def app(browser: TestClient) -> FastAPI:
    assert isinstance(browser.app, FastAPI)
    return browser.app


@pytest.fixture
def phone(app: FastAPI, browser: TestClient, phone_config: Config) -> TestClient:
    phone = paired_phone(app, phone_config)
    # One event loop for every device, as on the real server.
    phone.portal = browser.portal
    return phone


def heartbeat(device: TestClient) -> dict[str, object]:
    response = device.post("/api/phone/heartbeat")
    assert response.status_code == 200
    body: dict[str, object] = response.json()
    return body


def test_the_mac_is_released_after_30_minutes_without_the_phone(
    app: FastAPI, clock: FakeClock, mac: RecordingSleepBlocker
) -> None:
    clock.advance(minutes=29)
    assert mac.holding
    clock.advance(minutes=1)
    assert not mac.holding


def test_a_phone_in_use_keeps_the_mac_awake(
    phone: TestClient, clock: FakeClock, mac: RecordingSleepBlocker
) -> None:
    clock.advance(minutes=20)
    heartbeat(phone)
    clock.advance(minutes=29)
    assert mac.holding
    clock.advance(minutes=1)
    assert not mac.holding


def test_coming_back_keeps_the_mac_awake_again(
    phone: TestClient, clock: FakeClock, mac: RecordingSleepBlocker
) -> None:
    clock.advance(minutes=45)
    assert not mac.holding
    heartbeat(phone)
    assert mac.holding
    clock.advance(minutes=30)
    assert not mac.holding


def test_the_macs_own_browser_does_not_count(
    browser: TestClient, clock: FakeClock, mac: RecordingSleepBlocker
) -> None:
    clock.advance(minutes=20)
    assert heartbeat(browser) == {"phone": False, "seconds_left": None, "awake_until": None}
    browser.get("/api/books")
    clock.advance(minutes=10)
    assert not mac.holding


def test_a_stranger_does_not_count(
    app: FastAPI, clock: FakeClock, mac: RecordingSleepBlocker
) -> None:
    clock.advance(minutes=20)
    assert other_device(app).post("/api/phone/heartbeat").status_code == 403
    clock.advance(minutes=10)
    assert not mac.holding


def test_the_mac_is_released_for_good_2_hours_after_the_start(
    phone: TestClient, clock: FakeClock, mac: RecordingSleepBlocker
) -> None:
    for _ in range(7):
        clock.advance(minutes=15)
        heartbeat(phone)
    clock.advance(minutes=14)
    assert mac.holding

    clock.advance(minutes=1)
    assert not mac.holding
    assert heartbeat(phone)["seconds_left"] == 0
    clock.advance(minutes=1)
    heartbeat(phone)
    assert not mac.holding


def test_a_clock_set_back_does_not_reopen_the_2_hours(
    phone: TestClient, clock: FakeClock, mac: RecordingSleepBlocker
) -> None:
    clock.advance(minutes=120)
    clock.advance(minutes=-60)
    assert heartbeat(phone)["seconds_left"] == 0
    assert not mac.holding


def test_the_phone_learns_when_the_mac_may_go_to_sleep(
    phone: TestClient, clock: FakeClock
) -> None:
    clock.advance(minutes=110)
    assert heartbeat(phone) == {
        "phone": True,
        "seconds_left": 600,
        "awake_until": "2027-01-15T10:00:00Z",
    }


@contextmanager
def long_reply(device: TestClient, provider: FakeProvider, url: str) -> Iterator[None]:
    """A reply in progress for as long as the test stays inside; then it is stopped."""
    provider.will_reply(TextDelta("Thinking"), Pause(60), Done())
    question = {"content": "Why?", "current_page": 1}
    asking = threading.Thread(target=lambda: device.post(url, json=question))
    asking.start()
    try:
        give_up = time.monotonic() + 5
        while not device.get("/api/status").json()["replying"]:
            assert time.monotonic() < give_up, "the reply never started"
        yield
    finally:
        device.post("/api/replies/stop")
        asking.join()


@pytest.mark.parametrize("kind", ["messages", "threads"])
def test_a_reply_in_progress_keeps_the_mac_awake_with_the_phone_locked(
    phone: TestClient, clock: FakeClock, mac: RecordingSleepBlocker, provider: FakeProvider,
    kind: str,
) -> None:
    chat = new_chat(phone, add_book(phone)["id"])
    with long_reply(phone, provider, f"/api/chats/{chat['id']}/{kind}"):
        clock.advance(minutes=50)
        assert mac.holding
    # The 30 minutes start when the reply ends.
    clock.advance(minutes=29)
    assert mac.holding
    clock.advance(minutes=1)
    assert not mac.holding


def test_a_reply_does_not_outlast_the_2_hours(
    phone: TestClient, clock: FakeClock, mac: RecordingSleepBlocker, provider: FakeProvider
) -> None:
    chat = new_chat(phone, add_book(phone)["id"])
    with long_reply(phone, provider, f"/api/chats/{chat['id']}/messages"):
        clock.advance(minutes=119)
        assert mac.holding
        clock.advance(minutes=1)
        assert not mac.holding


def test_a_normal_start_never_keeps_the_mac_awake(
    config: Config, provider: FakeProvider, keep_awake: KeepAwake, mac: RecordingSleepBlocker
) -> None:
    with mac_client(create_app(config, provider=provider, keep_awake=keep_awake)) as browser:
        assert heartbeat(browser)["phone"] is False
        chat = new_chat(browser, add_book(browser)["id"])
        with long_reply(browser, provider, f"/api/chats/{chat['id']}/messages"):
            time.sleep(0.05)
    assert not mac.ever_held


def test_quitting_releases_the_mac(
    phone_config: Config, provider: FakeProvider, keep_awake: KeepAwake, mac: RecordingSleepBlocker
) -> None:
    with mac_client(create_app(phone_config, provider=provider, keep_awake=keep_awake)):
        assert mac.holding
    assert not mac.holding


# --- The log


class LogFile:
    def __init__(self, path: Path) -> None:
        self.path = path

    @property
    def events(self) -> list[str]:
        """Every line so far, without its date and time."""
        lines = self.path.read_text().splitlines()
        stamp = re.compile(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d [+-]\d{4} (.+)")
        matches = [stamp.fullmatch(line) for line in lines]
        assert all(matches), lines
        return [match[1] for match in matches if match]


@pytest.fixture
def phone_log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[LogFile]:
    """The log file, in UTC; the fake clock starts at 08:00:00. Ask for it before the app."""
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    log = LogFile(tmp_path / "logs" / "phone-mode.log")
    with writing_to(log.path):
        yield log
    monkeypatch.undo()
    time.tzset()


STARTED = [
    f"phone mode started pid={os.getpid()} limit=10:00:00 inactivity=30m",
    "hold started reason=start caffeinate=4321",
]


def test_the_log_tells_a_normal_start_and_stop(
    phone_log: LogFile, phone_config: Config, provider: FakeProvider, keep_awake: KeepAwake
) -> None:
    with mac_client(create_app(phone_config, provider=provider, keep_awake=keep_awake)):
        assert phone_log.events == STARTED
    assert phone_log.events == [
        *STARTED,
        "hold ended reason=stop last_activity=08:00:00 source=start",
        "phone mode stopped normally",
    ]


def test_the_log_tells_why_the_mac_was_let_go_and_when_the_phone_came_back(
    phone_log: LogFile, phone: TestClient, clock: FakeClock
) -> None:
    heartbeat(phone)
    clock.advance(minutes=0.5)
    heartbeat(phone)
    clock.advance(minutes=0.5)
    clock.advance(minutes=0.25)
    for _ in range(60):
        clock.advance(minutes=0.5)
    heartbeat(phone)
    assert phone_log.events == [
        *STARTED,
        "phone active away=not_seen_before hold=yes limit=2h0m",
        "phone quiet last_heartbeat=08:00:30",
        "hold ended reason=inactivity last_activity=08:00:30 source=phone",
        "hold started reason=phone_active caffeinate=4321",
        "phone active away=30m45s hold=yes limit=1h28m",
    ]


def test_the_log_tells_that_the_2_hours_ended_the_hold(
    phone_log: LogFile, phone: TestClient, clock: FakeClock
) -> None:
    for _ in range(480):
        heartbeat(phone)
        clock.advance(minutes=0.25)
    assert phone_log.events[3:] == ["hold ended reason=limit last_activity=09:59:45 source=phone"]
    clock.advance(minutes=0.5)
    clock.advance(minutes=0.5)
    heartbeat(phone)
    assert phone_log.events[4:] == [
        "phone quiet last_heartbeat=09:59:45",
        "phone active away=1m15s hold=no limit=passed",
    ]


def test_steady_reading_adds_no_lines(
    phone_log: LogFile, phone: TestClient, clock: FakeClock
) -> None:
    heartbeat(phone)
    before = phone_log.events
    for _ in range(240):
        clock.advance(minutes=0.25)
        heartbeat(phone)
    assert phone_log.events == before


def test_a_late_check_is_logged_as_sleep(
    phone_log: LogFile, phone: TestClient, clock: FakeClock
) -> None:
    clock.advance(minutes=100)
    assert phone_log.events[2:] == [
        "mac was probably asleep from=08:00:00 to=09:40:00 duration=1h40m",
        "hold ended reason=inactivity last_activity=08:00:00 source=start",
    ]


def test_sleep_is_logged_once_and_first_when_the_phone_comes_before_the_check(
    phone_log: LogFile,
    phone_config: Config,
    provider: FakeProvider,
    clock: FakeClock,
    mac: RecordingSleepBlocker,
) -> None:
    # Checks so rarely that only the phone can notice.
    keep_awake = KeepAwake(mac, clock=clock, check_every=60)
    app = create_app(phone_config, provider=provider, keep_awake=keep_awake)
    with mac_client(app) as browser:
        phone = paired_phone(app, phone_config)
        phone.portal = browser.portal
        heartbeat(phone)
        clock.jump(minutes=10)
        heartbeat(phone)
        heartbeat(phone)
        assert phone_log.events[3:] == [
            "mac was probably asleep from=08:00:00 to=08:10:00 duration=10m",
            "phone quiet last_heartbeat=08:00:00",
            "phone active away=10m hold=yes limit=1h50m",
        ]


def test_a_short_reply_is_logged_without_its_text(
    phone_log: LogFile,
    phone_config: Config,
    provider: FakeProvider,
    clock: FakeClock,
    mac: RecordingSleepBlocker,
) -> None:
    # Too short for a check to see it.
    keep_awake = KeepAwake(mac, clock=clock, check_every=60)
    app = create_app(phone_config, provider=provider, keep_awake=keep_awake)
    with mac_client(app) as browser:
        chat = new_chat(browser, add_book(browser)["id"])
        ask(browser, chat["id"])
        assert phone_log.events[2:] == ["reply started", "reply ended"]


def test_the_log_tells_that_a_reply_held_the_mac(
    phone_log: LogFile, phone: TestClient, clock: FakeClock, provider: FakeProvider
) -> None:
    chat = new_chat(phone, add_book(phone)["id"])
    clock.advance(minutes=30)
    with long_reply(phone, provider, f"/api/chats/{chat['id']}/messages"):
        clock.advance(minutes=0.5)
    clock.advance(minutes=30)
    assert phone_log.events[4:] == [
        "reply started",
        "hold started reason=reply caffeinate=4321",
        "reply ended",
        "mac was probably asleep from=08:30:30 to=09:00:30 duration=30m",
        "hold ended reason=inactivity last_activity=08:30:30 source=reply",
    ]


def test_a_return_long_after_the_limits_tells_what_ended_the_hold(
    phone_log: LogFile,
    phone_config: Config,
    provider: FakeProvider,
    clock: FakeClock,
    mac: RecordingSleepBlocker,
) -> None:
    keep_awake = KeepAwake(mac, clock=clock, check_every=60)
    app = create_app(phone_config, provider=provider, keep_awake=keep_awake)
    with mac_client(app) as browser:
        phone = paired_phone(app, phone_config)
        phone.portal = browser.portal
        heartbeat(phone)
        clock.jump(minutes=9 * 60)  # the lid was closed while the Mac was held awake
        assert heartbeat(phone)["seconds_left"] == 0
        assert phone_log.events[3:] == [
            "mac was probably asleep from=08:00:00 to=17:00:00 duration=9h0m",
            "phone quiet last_heartbeat=08:00:00",
            "hold ended reason=inactivity last_activity=08:00:00 source=phone",
            "phone active away=9h0m hold=no limit=passed",
        ]


def test_sleep_just_before_quitting_is_logged(
    phone_log: LogFile,
    phone_config: Config,
    provider: FakeProvider,
    clock: FakeClock,
    mac: RecordingSleepBlocker,
) -> None:
    keep_awake = KeepAwake(mac, clock=clock, check_every=60)
    with mac_client(create_app(phone_config, provider=provider, keep_awake=keep_awake)):
        clock.jump(minutes=10)
    assert phone_log.events[2:] == [
        "mac was probably asleep from=08:00:00 to=08:10:00 duration=10m",
        "hold ended reason=stop last_activity=08:00:00 source=start",
        "phone mode stopped normally",
    ]


def test_a_clock_set_back_does_not_hide_that_the_phone_went_quiet(
    phone_log: LogFile, phone: TestClient, clock: FakeClock
) -> None:
    heartbeat(phone)
    clock.advance(minutes=-60)
    clock.advance(minutes=0.5)
    clock.advance(minutes=0.5)
    assert phone_log.events[3:] == ["phone quiet last_heartbeat=07:00:00"]


def test_caffeinate_that_ends_at_once_every_time_does_not_fill_the_log(
    phone_log: LogFile, phone_config: Config, provider: FakeProvider, clock: FakeClock
) -> None:
    keep_awake = KeepAwake(Caffeinate("/usr/bin/false"), clock=clock, check_every=0.2)
    with mac_client(create_app(phone_config, provider=provider, keep_awake=keep_awake)):
        time.sleep(1.1)
        [_, started, ended] = phone_log.events
    assert started.startswith("hold started reason=start")
    assert ended == "caffeinate ended by itself exit_code=1"


def caffeinate_pid(events: list[str]) -> int:
    return int(events[-1].rpartition("caffeinate=")[2])


def test_caffeinate_that_ends_by_itself_is_logged_and_started_again(
    phone_log: LogFile, phone_config: Config, provider: FakeProvider, clock: FakeClock
) -> None:
    keep_awake = KeepAwake(Caffeinate(), clock=clock, check_every=0.001)
    with mac_client(create_app(phone_config, provider=provider, keep_awake=keep_awake)):
        first = caffeinate_pid(phone_log.events)
        os.kill(first, signal.SIGTERM)
        give_up = time.monotonic() + 5
        while len(phone_log.events) < 4:
            assert time.monotonic() < give_up, "nobody noticed"
            time.sleep(0.01)
        second = caffeinate_pid(phone_log.events)
        assert second != first
        assert phone_log.events[2:] == [
            "caffeinate ended by itself exit_code=-15",
            f"hold started reason=retry caffeinate={second}",
        ]


def test_caffeinate_that_cant_start_is_logged_once(
    phone_log: LogFile, phone_config: Config, provider: FakeProvider, clock: FakeClock
) -> None:
    keep_awake = KeepAwake(Caffeinate("/no/such/program"), clock=clock, check_every=0.001)
    with mac_client(create_app(phone_config, provider=provider, keep_awake=keep_awake)):
        clock.advance(minutes=0.25)
    [_, problem, stopped] = phone_log.events
    assert problem.startswith("caffeinate can't start error=")
    assert "No such file" in problem
    assert stopped == "phone mode stopped normally"
