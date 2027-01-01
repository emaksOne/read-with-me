"""The secret a phone proves it was paired with, kept in the data directory, and the short
code that can be typed to get it."""

import os
import re
import secrets
import threading
from pathlib import Path

SECRET_FILENAME = "phone_secret"

# Chosen together. All devices share the attempts, so somebody on the Wi-Fi who uses every one
# finds the code with a chance of 5 in 1,000,000 (1 in 200,000) per start of phone mode, however
# fast they guess. Done every evening for a year, that is about 1 in 550. Each such evening the
# reader sees "Too many wrong codes" on the pairing page.
CODE_DIGITS = 6
CODE_ATTEMPTS = 5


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


class PairingCode:
    """A random code for one start of phone mode, kept in memory only, so it ends with the
    process. It stands for the secret but says nothing about it."""

    def __init__(self, pairing: Pairing) -> None:
        self._pairing = pairing
        self._secret = pairing.secret()
        self._digits = f"{secrets.randbelow(10**CODE_DIGITS):0{CODE_DIGITS}}"
        self._lock = threading.Lock()
        self.attempts_left = CODE_ATTEMPTS

    @property
    def text(self) -> str:
        """The code as the reader sees it, in two halves."""
        half = CODE_DIGITS // 2
        return f"{self._digits[:half]} {self._digits[half:]}"

    @property
    def outdated(self) -> bool:
        """Whether the pairing was reset since this code was made."""
        return not self._pairing.accepts(self._secret)

    def exchange(self, typed: str) -> str | None:
        """The secret for the right code. A wrong one uses up an attempt; something that
        can't be a code doesn't. Guesses sent at once are checked one by one."""
        digits = re.sub(r"\s", "", typed)
        if not re.fullmatch(f"[0-9]{{{CODE_DIGITS}}}", digits):
            return None
        with self._lock:
            if self.attempts_left == 0 or self.outdated:
                return None
            if not secrets.compare_digest(digits, self._digits):
                self.attempts_left -= 1
                return None
            return self._secret
