"""Phone mode keeps the Mac awake while the reader reads, and lets it sleep soon after."""

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from read_with_me.app import create_app
from read_with_me.config import Config
from read_with_me.keep_awake import KeepAwake
from read_with_me.provider import Done, TextDelta
from tests.chat_helpers import add_book, new_chat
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
