from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from read_with_me.app import create_app
from read_with_me.config import Config
from tests.clients import mac_client
from tests.pdf_fixtures import image_only_pdf, text_pdf

PAGES = [
    "Chapter one introduces gradient descent.",
    "Chapter two covers backpropagation in depth.",
    "Chapter three is about convolutional networks.",
]


def upload(
    client: TestClient, content: bytes, filename: str = "book.pdf", media_type: str = "application/pdf"
) -> Any:
    return client.post("/api/books", files={"file": (filename, content, media_type)})


def test_uploaded_pdf_appears_in_library_with_metadata_title_and_page_count(
    client: TestClient,
) -> None:
    response = upload(client, text_pdf(PAGES, title="Deep Learning"))

    assert response.status_code == 201
    book = response.json()
    assert book["title"] == "Deep Learning"
    assert book["page_count"] == 3
    assert book["has_text_layer"] is True
    listed = client.get("/api/books").json()
    assert [b["id"] for b in listed] == [book["id"]]
    assert listed[0]["title"] == "Deep Learning"


def test_title_falls_back_to_file_name_without_metadata_title(client: TestClient) -> None:
    book = upload(client, text_pdf(PAGES), filename="Pattern Recognition.pdf").json()

    assert book["title"] == "Pattern Recognition"


def test_uploaded_pdf_is_copied_into_the_library(client: TestClient, tmp_path: Path) -> None:
    original = tmp_path / "original.pdf"
    original.write_bytes(text_pdf(PAGES, title="Copied"))
    with original.open("rb") as handle:
        book = client.post("/api/books", files={"file": ("original.pdf", handle)}).json()
    content = original.read_bytes()
    original.unlink()

    response = client.get(f"/api/books/{book['id']}/file")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.content == content
    assert client.get(f"/api/books/{book['id']}").json()["title"] == "Copied"


def book_text(config: Config, book_id: int) -> str:
    """The extracted text the assistant greps, inside the book's own directory."""
    return (config.data_dir / "books" / str(book_id) / "book.txt").read_text("utf-8")


def test_extracted_text_has_a_marker_per_page(client: TestClient, config: Config) -> None:
    book = upload(client, text_pdf(PAGES)).json()

    text = book_text(config, book["id"])

    assert text.index("=== Page 1 ===") < text.index("introduces gradient descent")
    assert text.index("=== Page 2 ===") < text.index("covers backpropagation")
    assert text.index("=== Page 3 ===") < text.index("convolutional networks")
    assert "=== Page 4 ===" not in text


def test_image_only_pdf_is_flagged_as_having_no_text_layer(
    client: TestClient, config: Config
) -> None:
    response = upload(client, image_only_pdf(page_count=2), filename="scan.pdf")

    assert response.status_code == 201
    book = response.json()
    assert book["has_text_layer"] is False
    assert book["page_count"] == 2
    assert client.get(f"/api/books/{book['id']}").json()["has_text_layer"] is False
    assert "=== Page 2 ===" in book_text(config, book["id"])


def test_non_pdf_upload_is_rejected_with_a_clear_message(client: TestClient) -> None:
    response = upload(client, b"just some notes", filename="notes.txt", media_type="text/plain")

    assert response.status_code == 400
    assert response.json()["detail"] == "“notes.txt” is not a PDF. Only PDF files can be added."
    assert client.get("/api/books").json() == []


def test_damaged_file_named_pdf_is_rejected(client: TestClient, config: Config) -> None:
    response = upload(client, b"%PDF-1.4\nthis is not really a pdf", filename="broken.pdf")

    assert response.status_code == 400
    assert "broken.pdf" in response.json()["detail"]
    assert client.get("/api/books").json() == []
    assert not any((config.data_dir / "books").glob("*"))


def test_unknown_book_is_not_found(client: TestClient) -> None:
    assert client.get("/api/books/999").status_code == 404
    assert client.get("/api/books/999/file").status_code == 404
    assert client.patch("/api/books/999", json={"last_page": 1}).status_code == 404
    assert client.delete("/api/books/999").status_code == 404


def test_realistic_book_from_samples_is_ingested(client: TestClient, config: Config) -> None:
    sample = Path(__file__).parents[1] / "samples" / "01_introduction_and_overview.pdf"

    book = upload(client, sample.read_bytes(), filename=sample.name).json()

    assert book["title"] == "Introduction and Overview"
    assert book["page_count"] == 29
    assert book["has_text_layer"] is True
    text = book_text(config, book["id"])
    assert text.count("=== Page ") == 29
    page_one = text.split("=== Page 2 ===")[0]
    assert "We have written this book because we want to help machine learning" in page_one


def test_library_lists_every_book_by_title(client: TestClient) -> None:
    upload(client, text_pdf(PAGES, title="Zebra Patterns"))
    upload(client, text_pdf(PAGES, title="algorithms"))
    upload(client, text_pdf(PAGES, title="Machine Learning"))

    titles = [book["title"] for book in client.get("/api/books").json()]

    assert titles == ["algorithms", "Machine Learning", "Zebra Patterns"]


def test_last_page_is_saved_and_survives_a_restart(client: TestClient, config: Config) -> None:
    book = upload(client, text_pdf(PAGES)).json()
    assert book["last_page"] == 1

    response = client.patch(f"/api/books/{book['id']}", json={"last_page": 3})

    assert response.status_code == 200
    assert response.json()["last_page"] == 3
    with mac_client(create_app(config)) as restarted:
        assert restarted.get(f"/api/books/{book['id']}").json()["last_page"] == 3


def test_last_page_outside_the_book_is_rejected(client: TestClient) -> None:
    book = upload(client, text_pdf(PAGES)).json()
    client.patch(f"/api/books/{book['id']}", json={"last_page": 2})

    for page in (0, 4, "two", None):
        response = client.patch(f"/api/books/{book['id']}", json={"last_page": page})
        assert response.status_code == 422, page

    assert client.get(f"/api/books/{book['id']}").json()["last_page"] == 2


def test_a_device_that_missed_a_page_change_does_not_overwrite_it(client: TestClient) -> None:
    book = upload(client, text_pdf(PAGES)).json()
    url = f"/api/books/{book['id']}"
    client.patch(url, json={"last_page": 3, "expected_last_page": 1})

    stale = client.patch(url, json={"last_page": 2, "expected_last_page": 1})

    assert stale.status_code == 409
    assert client.get(url).json()["last_page"] == 3
    # The same page again, as when the answer to the first request was lost.
    assert client.patch(url, json={"last_page": 3, "expected_last_page": 1}).status_code == 200
    assert client.patch(url, json={"last_page": 2, "expected_last_page": 3}).status_code == 200
    assert client.get(url).json()["last_page"] == 2


def test_deleted_book_is_gone_from_the_library_and_from_disk(
    client: TestClient, config: Config
) -> None:
    kept = upload(client, text_pdf(PAGES, title="Kept")).json()
    doomed = upload(client, text_pdf(PAGES, title="Doomed")).json()
    doomed_dir = config.data_dir / "books" / str(doomed["id"])
    assert doomed_dir.is_dir()

    response = client.delete(f"/api/books/{doomed['id']}")

    assert response.status_code == 204
    assert [b["id"] for b in client.get("/api/books").json()] == [kept["id"]]
    assert client.get(f"/api/books/{doomed['id']}").status_code == 404
    assert client.get(f"/api/books/{doomed['id']}/file").status_code == 404
    assert not doomed_dir.exists()
    assert (config.data_dir / "books" / str(kept["id"]) / "book.pdf").is_file()
