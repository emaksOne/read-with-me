import struct
import zlib
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from read_with_me.config import Config
from read_with_me.provider import Done, ImagePart, SessionNotFound, SessionStarted, TextDelta
from tests.chat_helpers import add_book, ask, new_chat, user_text
from tests.fake_provider import FakeProvider
from tests.pdf_fixtures import image_only_pdf


def png(width: int = 2, height: int = 1, shade: int = 128) -> bytes:
    """A small, valid grey PNG."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    rows = b"".join(b"\x00" + bytes([shade]) * width for _ in range(height))
    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


def screenshot_files(config: Config, book_id: int) -> list[Path]:
    """The screenshot images kept in the book's directory."""
    return sorted((config.data_dir / "books" / str(book_id)).glob("screenshots/*"))


def upload(client: TestClient, chat_id: int, image: bytes, page: int = 1) -> Any:
    return client.post(
        f"/api/chats/{chat_id}/artifacts",
        files={"image": ("screenshot.png", image, "image/png")},
        data={"page": str(page)},
    )


def add_screenshot(client: TestClient, chat_id: int, image: bytes, page: int = 1) -> Any:
    response = upload(client, chat_id, image, page)
    assert response.status_code == 201, response.text
    return response.json()


def test_an_uploaded_screenshot_is_a_pending_artifact_whose_image_can_be_fetched(
    client: TestClient,
) -> None:
    chat = new_chat(client, add_book(client)["id"])
    image = png()

    created = add_screenshot(client, chat["id"], image, page=2)

    assert created["kind"] == "screenshot"
    assert created["page"] == 2
    assert created["text"] is None
    assert created["message_id"] is None
    listed = client.get(f"/api/chats/{chat['id']}/artifacts", params={"pending": "true"}).json()
    assert [(a["id"], a["kind"], a["page"]) for a in listed] == [(created["id"], "screenshot", 2)]
    fetched = client.get(f"/api/artifacts/{created['id']}/image")
    assert fetched.status_code == 200
    assert fetched.headers["content-type"] == "image/png"
    assert fetched.content == image


def test_a_screenshot_must_be_a_png_from_a_page_of_the_book(
    client: TestClient, config: Config
) -> None:
    book = add_book(client, pages=3)
    chat = new_chat(client, book["id"])

    not_png = upload(client, chat["id"], b"GIF89a not a png")
    beyond = upload(client, chat["id"], png(), page=4)
    no_page = client.post(
        f"/api/chats/{chat['id']}/artifacts", files={"image": ("s.png", png(), "image/png")}
    )
    no_chat = upload(client, 999, png())

    assert not_png.status_code == 422
    assert "PNG" in not_png.json()["detail"]
    assert beyond.status_code == 422
    assert "pages 1–3" in beyond.json()["detail"]
    assert no_page.status_code == 422
    assert no_chat.status_code == 404
    assert client.get(f"/api/chats/{chat['id']}/artifacts").json() == []
    assert screenshot_files(config, book["id"]) == []


def test_a_too_large_screenshot_is_refused(client: TestClient) -> None:
    chat = new_chat(client, add_book(client)["id"])
    huge = png() + b"\0" * (5 * 1024 * 1024)

    response = upload(client, chat["id"], huge)

    assert response.status_code == 422
    assert "too large" in response.json()["detail"]


def test_only_a_screenshot_has_an_image(client: TestClient) -> None:
    chat = new_chat(client, add_book(client)["id"])
    text = client.post(
        f"/api/chats/{chat['id']}/artifacts", json={"text": "A passage.", "page": 1}
    ).json()

    assert client.get(f"/api/artifacts/{text['id']}/image").status_code == 404
    assert client.get("/api/artifacts/999/image").status_code == 404


def test_the_provider_sees_screenshots_as_images_among_the_passages_before_the_question(
    client: TestClient, provider: FakeProvider
) -> None:
    chat = new_chat(client, add_book(client)["id"])
    figure, formula = png(shade=10), png(shade=200)
    add_screenshot(client, chat["id"], figure, page=2)
    client.post(f"/api/chats/{chat['id']}/artifacts", json={"text": "A passage.", "page": 1})
    add_screenshot(client, chat["id"], formula, page=3)

    ask(client, chat["id"], "What do these show?")

    content = provider.last_request.user_content
    images = [part for part in content if isinstance(part, ImagePart)]
    assert [(i.media_type, i.data) for i in images] == [
        ("image/png", figure),
        ("image/png", formula),
    ]
    order = [part.data if isinstance(part, ImagePart) else part.text for part in content]
    assert order.index(figure) < order.index(formula) < order.index("What do these show?")
    prompt = user_text(provider)
    assert "page 2" in prompt and "page 3" in prompt
    assert '<quote page="1">\nA passage.\n</quote>' in prompt

    ask(client, chat["id"], "And then?")

    assert not any(isinstance(part, ImagePart) for part in provider.last_request.user_content)


def test_deleting_a_book_deletes_its_screenshot_images(
    client: TestClient, config: Config
) -> None:
    doomed = add_book(client, title="Doomed")
    chat = new_chat(client, doomed["id"])
    sent = add_screenshot(client, chat["id"], png(), page=1)
    ask(client, chat["id"], "Explain")
    add_screenshot(client, chat["id"], png(), page=2)
    kept = add_book(client, title="Kept")
    kept_shot = add_screenshot(client, new_chat(client, kept["id"])["id"], png())
    assert len(screenshot_files(config, doomed["id"])) == 2

    assert client.delete(f"/api/books/{doomed['id']}").status_code == 204

    assert screenshot_files(config, doomed["id"]) == []
    assert client.get(f"/api/artifacts/{sent['id']}/image").status_code == 404
    assert len(screenshot_files(config, kept["id"])) == 1
    assert client.get(f"/api/artifacts/{kept_shot['id']}/image").status_code == 200


def test_removing_a_pending_screenshot_or_its_chat_deletes_the_image(
    client: TestClient, config: Config
) -> None:
    book = add_book(client)
    chat = new_chat(client, book["id"])
    removed = add_screenshot(client, chat["id"], png())
    add_screenshot(client, chat["id"], png())
    other_chat = new_chat(client, book["id"])
    add_screenshot(client, other_chat["id"], png())

    assert client.delete(f"/api/artifacts/{removed['id']}").status_code == 204
    assert len(screenshot_files(config, book["id"])) == 2

    assert client.delete(f"/api/chats/{chat['id']}").status_code == 204
    assert len(screenshot_files(config, book["id"])) == 1


def test_a_sent_screenshot_stays_with_its_message(client: TestClient, config: Config) -> None:
    book = add_book(client)
    chat = new_chat(client, book["id"])
    shot = add_screenshot(client, chat["id"], png(), page=2)

    ask(client, chat["id"], "")

    assert client.delete(f"/api/artifacts/{shot['id']}").status_code == 409
    assert len(screenshot_files(config, book["id"])) == 1
    user, _reply = client.get(f"/api/chats/{chat['id']}/messages").json()
    assert [(a["id"], a["kind"], a["page"]) for a in user["artifacts"]] == [
        (shot["id"], "screenshot", 2)
    ]
    chats = client.get(f"/api/books/{book['id']}/chats").json()
    assert chats[0]["title"] == "Screenshot of p. 2"


def test_screenshots_work_on_a_book_without_a_text_layer(
    client: TestClient, provider: FakeProvider
) -> None:
    scanned = client.post(
        "/api/books", files={"file": ("scan.pdf", image_only_pdf(2), "application/pdf")}
    ).json()
    assert scanned["has_text_layer"] is False
    chat = new_chat(client, scanned["id"])
    image = png()

    add_screenshot(client, chat["id"], image, page=2)
    ask(client, chat["id"], "What is in this figure?", current_page=2, current_page_text="")

    assert ImagePart("image/png", image) in provider.last_request.user_content


def test_a_recovery_transcript_mentions_earlier_screenshots_and_resends_the_new_ones(
    client: TestClient, provider: FakeProvider
) -> None:
    chat = new_chat(client, add_book(client)["id"])
    add_screenshot(client, chat["id"], png(shade=1), page=2)
    provider.will_reply(SessionStarted("session-1"), TextDelta("A chart."), Done())
    ask(client, chat["id"], "What is this?")
    new = png(shade=2)
    add_screenshot(client, chat["id"], new, page=3)
    provider.will_reply(SessionNotFound())

    ask(client, chat["id"], "And this?")

    retry = provider.last_request
    assert retry.resume_session_id is None
    assert "screenshot of p. 2" in user_text(provider)
    assert "Quoting" not in user_text(provider)
    assert [p.data for p in retry.user_content if isinstance(p, ImagePart)] == [new]
