"""Helpers for tests that need the bundled book in the library."""

import zipfile

from read_with_me.config import Config


def track_bytes(track: int) -> bytes:
    return b"ID3 track %d " % track * 50


def archive_entries(pdf: bytes) -> dict[str, bytes]:
    """A complete archive: the book and its 72 tracks."""
    return {"book.pdf": pdf} | {f"audio/{n:02}.mp3": track_bytes(n) for n in range(1, 73)}


def write_archive(config: Config, entries: dict[str, bytes]) -> None:
    config.data_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(config.data_dir / "portuguese-book.zip", "w") as archive:
        for name, data in entries.items():
            archive.writestr(name, data)


def write_book_archive(config: Config, pdf: bytes) -> None:
    write_archive(config, archive_entries(pdf))
