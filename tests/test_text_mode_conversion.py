"""When text mode converts pages: in which order, how often, and what is left behind."""

import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from read_with_me.app import create_app
from read_with_me.config import Config
from read_with_me.text_mode.converter import CONVERTER_VERSION
from read_with_me.text_mode.worker import PageWorker
from tests import scripted_page_worker
from tests.clients import mac_client
from tests.fake_provider import FakeProvider
from tests.test_text_mode import (
    PROSE,
    get_page,
    outline,
    page_url,
    picture,
    prose_page,
    upload,
)


def wait_until(condition: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 10
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.005)


class Script:
    """Controls the conversion process and sees which pages it starts."""

    def __init__(self, directory: Path) -> None:
        for name in ("crash", "hang"):
            (directory / name).mkdir(parents=True)
        self._directory = directory

    def worker(self, version: int) -> PageWorker:
        script = str(scripted_page_worker.__file__)
        command = [sys.executable, script, str(self._directory), str(version)]
        return PageWorker(command, version)

    @property
    def started(self) -> list[int]:
        log = self._directory / "log"
        return [int(line) for line in log.read_text().split()] if log.exists() else []

    def hold(self) -> None:
        (self._directory / "hold").touch()

    def release(self) -> None:
        (self._directory / "hold").unlink()

    def crash_on(self, page: int) -> None:
        (self._directory / "crash" / str(page)).touch()

    def hang_on(self, page: int) -> None:
        (self._directory / "hang" / str(page)).touch()

    def stop_hanging_on(self, page: int) -> None:
        (self._directory / "hang" / str(page)).unlink()


@pytest.fixture
def script(tmp_path: Path) -> Script:
    return Script(tmp_path / "script")


@contextmanager
def started(
    config: Config, script: Script, version: int = CONVERTER_VERSION
) -> Iterator[TestClient]:
    app = create_app(config, provider=FakeProvider(), page_worker=script.worker(version))
    with mac_client(app) as client:
        yield client


@contextmanager
def in_background(request: Callable[[], Any]) -> Iterator[list[Any]]:
    """Runs the request meanwhile; its result is there after the block."""
    results: list[Any] = []
    thread = threading.Thread(target=lambda: results.append(request()))
    thread.start()
    yield results
    thread.join(10)
    assert results


def book_of(client: TestClient, pages: int) -> int:
    return upload(client, [prose_page([*PROSE, f"Page {n}."]) for n in range(1, pages + 1)])


def results_of(config: Config, book_id: int) -> Path:
    return config.data_dir / "text-mode" / str(book_id)


def test_the_page_being_read_comes_first_then_its_neighbours(
    config: Config, script: Script
) -> None:
    with started(config, script) as client:
        book_id = book_of(client, 6)
        get_page(client, book_id, 4)
        wait_until(lambda: len(script.started) == 6)

        assert script.started == [4, 5, 3, 6, 2, 1]


def test_a_requested_page_goes_before_the_rest_of_the_book(
    config: Config, script: Script
) -> None:
    with started(config, script) as client:
        book_id = book_of(client, 30)
        script.hold()
        with in_background(lambda: get_page(client, book_id, 1)):
            wait_until(lambda: script.started == [1])
            with in_background(lambda: get_page(client, book_id, 30)) as results:
                time.sleep(0.1)  # the request is on its way
                script.release()

        assert results[0]["page"] == 30
        assert script.started[:2] == [1, 30]


def test_the_app_answers_while_a_page_is_converted(config: Config, script: Script) -> None:
    with started(config, script) as client:
        book_id = book_of(client, 2)
        script.hold()
        with in_background(lambda: get_page(client, book_id, 1)) as results:
            wait_until(lambda: script.started == [1])
            assert client.get("/api/books").status_code == 200
            assert not results
            script.release()


def test_a_page_is_converted_once_for_two_devices(config: Config, script: Script) -> None:
    with started(config, script) as client:
        book_id = book_of(client, 3)
        script.hold()
        with in_background(lambda: get_page(client, book_id, 2)) as first:
            with in_background(lambda: get_page(client, book_id, 2)) as second:
                wait_until(lambda: script.started == [2])
                time.sleep(0.05)
                script.release()
        for page in (1, 3):
            get_page(client, book_id, page)

        assert first == second
        assert sorted(script.started) == [1, 2, 3]


def test_the_result_is_reused_after_a_restart(config: Config, script: Script) -> None:
    with started(config, script) as client:
        book_id = book_of(client, 2)
        pages = [get_page(client, book_id, page) for page in (1, 2)]

    with started(config, script) as client:
        assert [get_page(client, book_id, page) for page in (1, 2)] == pages
    assert sorted(script.started) == [1, 2]


def test_an_interrupted_conversion_goes_on_when_the_book_is_opened_again(
    config: Config, script: Script
) -> None:
    script.hang_on(2)
    with started(config, script) as client:
        book_id = book_of(client, 4)
        get_page(client, book_id, 1)
        wait_until(lambda: script.started == [1, 2])
        stopping = time.monotonic()
    assert time.monotonic() - stopping < 3
    script.stop_hanging_on(2)

    with started(config, script) as client:
        assert [get_page(client, book_id, page)["page"] for page in (1, 2, 3, 4)] == [1, 2, 3, 4]
    assert sorted(script.started) == [1, 2, 2, 3, 4]


def test_a_newer_converter_replaces_the_old_results(
    config: Config, script: Script
) -> None:
    with started(config, script, version=7) as client:
        book_id = book_of(client, 2)
        assert [get_page(client, book_id, page)["version"] for page in (1, 2)] == [7, 7]

    with started(config, script, version=8) as client:
        page = get_page(client, book_id, 1)
        wait_until(lambda: script.started == [1, 2, 1, 2])

    assert page["version"] == 8
    # The old results are gone: they would be used here.
    with started(config, script, version=7) as client:
        get_page(client, book_id, 2)
        assert script.started.count(2) == 3


def test_a_page_that_crashes_the_converter_is_shown_as_a_picture(
    config: Config, script: Script
) -> None:
    script.crash_on(2)
    with started(config, script) as client:
        book_id = book_of(client, 3)
        [block] = get_page(client, book_id, 2)["blocks"]

        assert (block["type"], block["kind"]) == ("picture", "page")
        assert picture(client, f"{page_url(book_id, 2)}/pictures/0").width > 1000
        [(kind, _)] = outline(get_page(client, book_id, 3)["blocks"])
        assert kind == "paragraph"


def test_a_page_that_never_finishes_holds_the_others_up_for_seconds_only(
    config: Config, script: Script
) -> None:
    script.hang_on(2)
    with started(config, script) as client:
        book_id = book_of(client, 4)
        get_page(client, book_id, 1)
        wait_until(lambda: script.started == [1, 2])
        asked = time.monotonic()

        assert get_page(client, book_id, 4)["page"] == 4

        assert time.monotonic() - asked < 10
        [block] = get_page(client, book_id, 2)["blocks"]
        assert (block["type"], block["kind"]) == ("picture", "page")


def test_the_assistant_does_not_see_the_results(config: Config, script: Script) -> None:
    with started(config, script) as client:
        book_id = book_of(client, 1)
        directory = config.data_dir / "books" / str(book_id)
        before = sorted(directory.rglob("*"))
        get_page(client, book_id, 1)

        assert sorted(directory.rglob("*")) == before


def test_the_results_are_deleted_with_the_book(config: Config, script: Script) -> None:
    with started(config, script) as client:
        book_id = book_of(client, 2)
        get_page(client, book_id, 1)
        assert results_of(config, book_id).exists()

        assert client.delete(f"/api/books/{book_id}").status_code == 204

        assert not results_of(config, book_id).exists()
        assert client.get(page_url(book_id, 1)).status_code == 404


def test_deleting_a_book_during_its_conversion_leaves_nothing_behind(
    config: Config, script: Script
) -> None:
    with started(config, script) as client:
        book_id = book_of(client, 5)
        other = book_of(client, 1)
        script.hold()
        with in_background(lambda: client.get(page_url(book_id, 1))) as responses:
            wait_until(lambda: script.started == [1])
            assert client.delete(f"/api/books/{book_id}").status_code == 204
        script.release()

        assert responses[0].status_code == 404
        # The converter goes on with other books.
        assert get_page(client, other, 1)["page"] == 1
        assert not results_of(config, book_id).exists()


def test_a_book_that_cannot_be_opened_has_only_original_pages(
    config: Config, script: Script
) -> None:
    with started(config, script) as client:
        book_id = book_of(client, 2)
        (config.data_dir / "books" / str(book_id) / "book.pdf").write_bytes(b"damaged")

        assert client.get(page_url(book_id, 1)).status_code == 503
        assert client.get("/api/books").status_code == 200
