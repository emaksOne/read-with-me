"""Books added before default bookmarks existed get theirs once, at app start."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, cast

from fastapi.testclient import TestClient

from read_with_me.app import create_app
from read_with_me.config import Config
from read_with_me.ingestion import TEXT_FILENAME, book_dir
from read_with_me.storage import Storage
from tests.clients import mac_client
from tests.fake_provider import FakeProvider
from tests.pdf_fixtures import contents_page


def seed_book(config: Config, pages: list[str], *, write_text: bool = True) -> int:
    """A book as an older version left it: a row (unchecked) and its book.txt."""
    storage = Storage(config.data_dir)
    book = storage.add_book(
        title="Old", filename="old.pdf", page_count=len(pages), has_text_layer=True
    )
    storage.close()
    if write_text:
        directory = book_dir(config.data_dir / "books", book.id)
        directory.mkdir(parents=True)
        marked = "".join(f"=== Page {n} ===\n{t}\n\n" for n, t in enumerate(pages, 1))
        (directory / TEXT_FILENAME).write_text(marked, "utf-8")
    return book.id


@contextmanager
def started(config: Config) -> Iterator[TestClient]:
    """The app after its start-up back-fill has finished."""
    with mac_client(create_app(config, provider=FakeProvider())) as client:
        assert cast(Any, client.app).state.toc_backfill_done.wait(10)
        yield client


def labels(client: TestClient, book_id: int) -> list[str]:
    response = client.get(f"/api/books/{book_id}/bookmarks")
    assert response.status_code == 200
    bookmarks: Any = response.json()
    return [b["label"] for b in bookmarks]


def test_an_existing_book_with_a_contents_page_gets_its_bookmark(config: Config) -> None:
    with_toc = seed_book(config, ["Title", contents_page(), "Text"])
    without = seed_book(config, ["Title", "Text", "More"])

    with started(config) as client:
        assert labels(client, with_toc) == ["table-content | page 2"]
        assert labels(client, without) == []


def test_the_backfilled_bookmark_is_a_protected_default(config: Config) -> None:
    book_id = seed_book(config, ["Title", contents_page()])

    with started(config) as client:
        [bookmark] = client.get(f"/api/books/{book_id}/bookmarks").json()
        assert bookmark["default"] is True
        assert client.delete(f"/api/bookmarks/{bookmark['id']}").status_code == 409


def test_the_backfill_runs_once_per_book(config: Config) -> None:
    with_toc = seed_book(config, ["Title", contents_page()])
    without = seed_book(config, ["Title", "Text"])
    with started(config) as client:
        [bookmark] = client.get(f"/api/books/{with_toc}/bookmarks").json()
        # The reader can never delete it, but the book row is what records the check:
        # a text file that later gains a contents page is not rescanned.
    path = book_dir(config.data_dir / "books", without) / TEXT_FILENAME
    path.write_text(f"=== Page 1 ===\n{contents_page()}\n\n", "utf-8")

    with started(config) as client:
        assert client.get(f"/api/books/{with_toc}/bookmarks").json() == [bookmark]
        assert labels(client, without) == []


def test_a_user_bookmark_on_the_contents_page_is_left_untouched(config: Config) -> None:
    book_id = seed_book(config, ["Title", contents_page()])
    storage = Storage(config.data_dir)
    storage.add_bookmark(book_id, page_number=2, name="my toc")
    storage.close()

    with started(config) as client:
        [bookmark] = client.get(f"/api/books/{book_id}/bookmarks").json()
        assert bookmark["label"] == "my toc | page 2"
        assert bookmark["default"] is False


def test_a_book_with_an_unreadable_text_file_is_skipped_and_retried(config: Config) -> None:
    broken = seed_book(config, ["Title", contents_page()], write_text=False)
    fine = seed_book(config, ["Title", contents_page()])

    with started(config) as client:
        assert labels(client, broken) == []
        assert labels(client, fine) == ["table-content | page 2"]

    directory = book_dir(config.data_dir / "books", broken)
    directory.mkdir(parents=True)
    (directory / TEXT_FILENAME).write_text(f"=== Page 1 ===\nx\n\n=== Page 2 ===\n{contents_page()}\n", "utf-8")
    with started(config) as client:
        assert labels(client, broken) == ["table-content | page 2"]
        assert labels(client, fine) == ["table-content | page 2"]


def test_starting_with_no_books_changes_nothing(config: Config) -> None:
    with started(config) as client:
        assert client.get("/api/books").json() == []

