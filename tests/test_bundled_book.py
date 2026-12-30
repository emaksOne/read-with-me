"""The Portuguese book: unpacked from the archive in the data directory at app start."""

import logging
import shutil
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from read_with_me.app import create_app
from read_with_me.bundled_book import MARKER_FILENAME
from read_with_me.config import Config
from read_with_me.storage import Storage
from tests.fake_provider import FakeProvider
from tests.pdf_fixtures import image_only_pdf

BOOK = image_only_pdf(page_count=3)
OTHER_BOOK = BOOK.replace(b"0 0 612 792", b"0 0 612 791")


def track_bytes(track: int) -> bytes:
    return b"ID3 track %d " % track * 50


def archive_entries() -> dict[str, bytes]:
    """A complete archive: the book and its 72 tracks."""
    return {"book.pdf": BOOK} | {f"audio/{n:02}.mp3": track_bytes(n) for n in range(1, 73)}


def write_archive(config: Config, entries: dict[str, bytes]) -> None:
    config.data_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(config.data_dir / "portuguese-book.zip", "w") as archive:
        for name, data in entries.items():
            archive.writestr(name, data)


@contextmanager
def started(config: Config) -> Iterator[TestClient]:
    with TestClient(create_app(config, provider=FakeProvider())) as client:
        yield client


def upload(client: TestClient, content: bytes, filename: str) -> Any:
    return client.post("/api/books", files={"file": (filename, content)}).json()


def stored_pdf(config: Config, book_id: int) -> Path:
    return config.data_dir / "books" / str(book_id) / "book.pdf"


def test_first_start_adds_the_book(config: Config) -> None:
    write_archive(config, archive_entries())

    with started(config) as client:
        [book] = client.get("/api/books").json()

        assert book["title"] == "Português em Foco 1"
        assert book["page_count"] == 3
        assert book["bundled"] is True
        assert client.get(f"/api/books/{book['id']}").json()["bundled"] is True
        assert client.get(f"/api/books/{book['id']}/file").content == BOOK


def test_without_the_archive_the_app_starts_without_the_book(
    config: Config, caplog: pytest.LogCaptureFixture
) -> None:
    with started(config) as client:
        assert client.get("/api/books").json() == []

    assert [r for r in caplog.records if r.levelno >= logging.WARNING] == []


def test_an_incomplete_archive_is_logged_and_adds_nothing(
    config: Config, caplog: pytest.LogCaptureFixture
) -> None:
    entries = archive_entries()
    del entries["audio/41.mp3"]
    write_archive(config, entries)

    with started(config) as client:
        assert client.get("/api/books").json() == []

    assert "portuguese-book.zip" in caplog.text
    assert "audio/41.mp3" in caplog.text


@pytest.mark.parametrize("damage", ["not a zip", "cut short", "bad track", "bad pdf"])
def test_a_damaged_archive_is_logged_and_adds_nothing(
    config: Config, caplog: pytest.LogCaptureFixture, damage: str
) -> None:
    write_archive(config, archive_entries() | ({"book.pdf": b"junk"} if damage == "bad pdf" else {}))
    path = config.data_dir / "portuguese-book.zip"
    content = path.read_bytes()
    if damage == "not a zip":
        path.write_bytes(b"junk")
    elif damage == "cut short":
        path.write_bytes(content[: len(content) // 2])
    elif damage == "bad track":
        path.write_bytes(content.replace(track_bytes(30), track_bytes(30).upper()))

    with started(config) as client:
        assert client.get("/api/books").json() == []

    assert "portuguese-book.zip" in caplog.text


def test_only_the_expected_entries_are_unpacked(config: Config) -> None:
    extra = {
        "__MACOSX/._book.pdf": b"x",
        "audio/._01.mp3": b"x",
        "audio/73.mp3": b"x",
        "../escaped.txt": b"x",
    }
    write_archive(config, extra | archive_entries())

    with started(config) as client:
        assert len(client.get("/api/books").json()) == 1

    files = {path.name for path in config.data_dir.parent.rglob("*") if path.is_file()}
    assert "01.mp3" in files
    assert not files & {"._book.pdf", "._01.mp3", "73.mp3", "escaped.txt"}


def test_the_second_start_adds_nothing_and_does_not_read_the_pdf_again(config: Config) -> None:
    write_archive(config, archive_entries())
    with started(config) as client:
        [book] = client.get("/api/books").json()
    # Reading the PDF again would show that it no longer matches the archive.
    stored_pdf(config, book["id"]).write_bytes(b"changed")

    with started(config) as client:
        assert client.get("/api/books").json() == [book]


@pytest.mark.parametrize("archive", [None, b"junk"])
def test_once_set_up_the_book_does_not_need_the_archive(
    config: Config, caplog: pytest.LogCaptureFixture, archive: bytes | None
) -> None:
    write_archive(config, archive_entries())
    with started(config) as client:
        [book] = client.get("/api/books").json()
    path = config.data_dir / "portuguese-book.zip"
    path.unlink()
    if archive is not None:
        path.write_bytes(archive)

    with started(config) as client:
        assert client.get("/api/books").json() == [book]
        assert client.get(f"/api/books/{book['id']}/file").content == BOOK

    assert "portuguese-book.zip" not in caplog.text


def test_an_identical_copy_is_adopted_with_its_chats_bookmarks_and_position(
    config: Config,
) -> None:
    with started(config) as client:
        mine = upload(client, BOOK, "my scan.pdf")
        # Same size, other content: must not be taken for the book.
        other = upload(client, OTHER_BOOK, "other.pdf")
        client.patch(f"/api/books/{mine['id']}", json={"last_page": 2})
        chat = client.post(f"/api/books/{mine['id']}/chats", json={}).json()
        client.post(f"/api/books/{mine['id']}/bookmarks", json={"page": 3, "name": "verbs"})
        before = client.get(f"/api/books/{mine['id']}").json()
        bookmarks = client.get(f"/api/books/{mine['id']}/bookmarks").json()
        assert [bookmark["label"] for bookmark in bookmarks] == ["verbs | page 3"]
        assert before["bundled"] is False
    write_archive(config, archive_entries())

    with started(config) as client:
        books = {book["id"]: book for book in client.get("/api/books").json()}
        assert books == {mine["id"]: before | {"bundled": True}, other["id"]: other}
        assert client.get(f"/api/books/{mine['id']}/bookmarks").json() == bookmarks
        assert [c["id"] for c in client.get(f"/api/books/{mine['id']}/chats").json()] == [chat["id"]]


def test_a_book_deleted_outside_this_version_is_added_again(config: Config) -> None:
    write_archive(config, archive_entries())
    with started(config) as client:
        [book] = client.get("/api/books").json()
    storage = Storage(config.data_dir)
    storage.delete_book(book["id"])
    storage.close()
    shutil.rmtree(stored_pdf(config, book["id"]).parent)

    with started(config) as client:
        [added] = client.get("/api/books").json()
        assert added["bundled"] is True
        assert client.get(f"/api/books/{added['id']}/file").content == BOOK


@pytest.mark.parametrize("missing", ["audio/40.mp3", "book.pdf", ""])
def test_an_interrupted_first_start_is_repaired(config: Config, missing: str) -> None:
    """The app was killed before it wrote one of the files, or ("") the book's directory."""
    write_archive(config, archive_entries())
    with started(config) as client:
        [book] = client.get("/api/books").json()
    directory = stored_pdf(config, book["id"]).parent
    (directory / MARKER_FILENAME).unlink()
    if missing:
        (directory / missing).unlink()
    else:
        shutil.rmtree(directory)

    with started(config) as client:
        assert client.get("/api/books").json() == [book]
        assert client.get(f"/api/books/{book['id']}/file").content == BOOK

    assert "=== Page 3 ===" in (directory / "book.txt").read_text("utf-8")
    assert (directory / "audio" / "40.mp3").read_bytes() == track_bytes(40)


def test_the_bundled_book_cannot_be_deleted_but_others_can(config: Config) -> None:
    write_archive(config, archive_entries())
    with started(config) as client:
        [book] = client.get("/api/books").json()
        other = upload(client, OTHER_BOOK, "other.pdf")
        assert other["bundled"] is False

        response = client.delete(f"/api/books/{book['id']}")

        assert response.status_code == 409
        assert response.json()["detail"] == (
            "“Português em Foco 1” comes with the app and cannot be deleted."
        )
        assert client.delete(f"/api/books/{other['id']}").status_code == 204
        assert client.get("/api/books").json() == [book]
        assert client.get(f"/api/books/{book['id']}/file").content == BOOK


def test_audio_tracks_are_served_whole_and_in_ranges(config: Config) -> None:
    write_archive(config, archive_entries())
    with started(config) as client:
        [book] = client.get("/api/books").json()

        whole = client.get(f"/api/books/{book['id']}/audio/7")
        part = client.get(f"/api/books/{book['id']}/audio/72", headers={"Range": "bytes=4-11"})

        assert whole.status_code == 200
        assert whole.headers["content-type"] == "audio/mpeg"
        assert whole.content == track_bytes(7)
        assert part.status_code == 206
        assert part.headers["content-type"] == "audio/mpeg"
        assert part.content == b"track 72"


def test_unknown_tracks_and_other_books_have_no_audio(config: Config) -> None:
    write_archive(config, archive_entries())
    with started(config) as client:
        [book] = client.get("/api/books").json()
        other = upload(client, OTHER_BOOK, "other.pdf")

        for track in (0, 73, -1):
            assert client.get(f"/api/books/{book['id']}/audio/{track}").status_code == 404, track
        assert client.get(f"/api/books/{other['id']}/audio/7").status_code == 404
        assert client.get("/api/books/999/audio/7").status_code == 404
