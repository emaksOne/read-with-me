"""The secret a phone proves it was paired with, kept in the data directory."""

import os
import secrets
from pathlib import Path

SECRET_FILENAME = "phone_secret"


class Pairing:
    """Read from disk on every check, so a reset made by another process counts at once."""

    def __init__(self, data_dir: Path) -> None:
        self._path = data_dir / SECRET_FILENAME

    def secret(self) -> str:
        """The current secret; the first call creates it."""
        current = self._read()
        if current is None:
            return self.reset()
        self._path.chmod(0o600)
        return current

    def reset(self) -> str:
        """Makes a new secret, which disconnects every paired device."""
        secret = secrets.token_urlsafe(16)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        # Private from the moment it exists, and never half-written: written aside, then moved.
        draft = self._path.with_name(f"{SECRET_FILENAME}.{secrets.token_hex(4)}")
        descriptor = os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w") as file:
            file.write(secret)
        os.replace(draft, self._path)
        return secret

    def accepts(self, candidate: str) -> bool:
        current = self._read()
        # Bytes, because compare_digest refuses text outside ASCII.
        return current is not None and secrets.compare_digest(
            candidate.encode("utf-8", "replace"), current.encode()
        )

    def _read(self) -> str | None:
        """None when there is no usable secret, so that nothing can match it."""
        try:
            return self._path.read_text(encoding="utf-8").strip() or None
        except (FileNotFoundError, UnicodeDecodeError):
            return None
