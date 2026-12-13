"""Screenshot artifacts: regions of a page the reader captured, kept as PNG files.

Each image lives in its book's directory, under screenshots/, so deleting the book
deletes them all. The artifact's record names the file; the file is written before
the record and removed after it, so a record never points at a missing file for long.
"""

import logging
import uuid
from collections.abc import Iterable
from pathlib import Path

from read_with_me.ingestion import book_dir
from read_with_me.storage import Artifact, ArtifactDeletion, ArtifactImage, Storage

SCREENSHOTS_DIRNAME = "screenshots"
PNG_MEDIA_TYPE = "image/png"
# Claude accepts images up to 5 MB.
MAX_SCREENSHOT_BYTES = 5 * 1024 * 1024
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

log = logging.getLogger(__name__)


class InvalidScreenshotError(ValueError):
    """Not an image the app can keep; the message is fit to show the reader."""


def screenshot_path(books_dir: Path, image: ArtifactImage) -> Path:
    return book_dir(books_dir, image.book_id) / SCREENSHOTS_DIRNAME / image.filename


def read_images(books_dir: Path, book_id: int, artifacts: Iterable[Artifact]) -> dict[int, bytes]:
    """The PNGs of the book's screenshot artifacts among these, by artifact id. One
    that cannot be read is left out."""
    images: dict[int, bytes] = {}
    for artifact in artifacts:
        if artifact.kind != "screenshot" or artifact.image_filename is None:
            continue
        path = screenshot_path(books_dir, ArtifactImage(book_id, artifact.image_filename))
        try:
            images[artifact.id] = path.read_bytes()
        except OSError as error:
            log.warning("Could not read screenshot %s: %s", path, error)
    return images


def add_screenshot(
    storage: Storage, books_dir: Path, chat_id: int, data: bytes, page_number: int
) -> Artifact | None:
    """Saves the PNG and adds it to the chat as a pending screenshot artifact.

    Returns the artifact, or None if there is no such chat. Raises
    InvalidScreenshotError if data is not a PNG or is too large, and
    PageOutOfRangeError if the book has no such page; nothing is kept then.
    """
    if not data.startswith(_PNG_SIGNATURE):
        raise InvalidScreenshotError("The screenshot is not a PNG image.")
    if len(data) > MAX_SCREENSHOT_BYTES:
        raise InvalidScreenshotError(
            "The screenshot is too large. Capture a smaller region, or zoom out first."
        )
    chat = storage.get_chat(chat_id)
    if chat is None:
        return None
    image = ArtifactImage(book_id=chat.book_id, filename=f"{uuid.uuid4().hex}.png")
    path = screenshot_path(books_dir, image)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    try:
        artifact = storage.add_screenshot_artifact(chat_id, image.filename, page_number)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    if artifact is None:  # the chat was deleted meanwhile
        path.unlink(missing_ok=True)
    return artifact


def delete_pending(storage: Storage, books_dir: Path, artifact_id: int) -> ArtifactDeletion:
    """Deletes a pending artifact, and its image if it is a screenshot."""
    image = storage.get_artifact_image(artifact_id)
    deletion = storage.delete_pending_artifact(artifact_id)
    if deletion is ArtifactDeletion.DELETED and image is not None:
        _remove(books_dir, image)
    return deletion


def delete_chat(storage: Storage, books_dir: Path, chat_id: int) -> bool:
    """Deletes the chat and its screenshots' images. Returns False if there was no such chat."""
    images = storage.list_chat_images(chat_id)
    if not storage.delete_chat(chat_id):
        return False
    for image in images:
        _remove(books_dir, image)
    return True


def _remove(books_dir: Path, image: ArtifactImage) -> None:
    # The record is already gone: a leftover file is harmless and goes with its book.
    try:
        screenshot_path(books_dir, image).unlink(missing_ok=True)
    except OSError as error:
        log.warning("Could not remove screenshot %s: %s", image.filename, error)
