"""Application configuration, read from READ_WITH_ME_* environment variables.

Building a Config validates it: anything unsafe or malformed raises StartupError.
"""

import ipaddress
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast, get_args

from read_with_me.phone_network import PhoneNetwork

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ENV_PREFIX = "READ_WITH_ME_"

Model = Literal["sonnet", "opus", "haiku"]
MODELS: tuple[str, ...] = get_args(Model)

_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off"}


class StartupError(Exception):
    """The app must not start; the message tells the user why and how to fix it."""


@dataclass(frozen=True)
class Config:
    data_dir: Path = PROJECT_ROOT / "data"
    host: str = "127.0.0.1"
    port: int = 8000
    default_model: Model = "sonnet"
    web_search: bool = True
    allow_api_key: bool = False
    # Whether ANTHROPIC_API_KEY was present in the environment the config was read from.
    api_key_present: bool = False
    # Set in phone mode only, which --phone alone turns on: where paired phones find this Mac.
    phone: PhoneNetwork | None = None

    def __post_init__(self) -> None:
        if not _is_ipv4_loopback(self.host):
            raise StartupError(
                f"Refusing to listen on {self.host!r}: Read With Me only listens on "
                "localhost, so no one else on your network can use your Claude "
                f"subscription or see your books. Set {ENV_PREFIX}HOST to 127.0.0.1."
            )
        if self.api_key_present and not self.allow_api_key:
            raise StartupError(
                "ANTHROPIC_API_KEY is set in your environment.\n"
                "\n"
                "Claude uses an API key before your subscription login, so every answer "
                "would be billed as API tokens instead of using your Claude subscription. "
                "Read With Me refuses to start so that never happens by accident.\n"
                "\n"
                "To fix it, run:  unset ANTHROPIC_API_KEY\n"
                f"If you do want API billing, set {ENV_PREFIX}ALLOW_API_KEY=true."
            )

    @property
    def bind_address(self) -> str:
        """What the server listens on: every network in phone mode, otherwise this Mac only."""
        return "0.0.0.0" if self.phone else self.host

    @classmethod
    def from_env(cls, environ: Mapping[str, str]) -> "Config":
        defaults = cls()

        def env_value(name: str) -> str | None:
            """The trimmed READ_WITH_ME_<name> value, or None when unset or blank."""
            value = environ.get(ENV_PREFIX + name, "").strip()
            return value or None

        def env_bool(name: str, default: bool) -> bool:
            value = env_value(name)
            if value is None:
                return default
            if value.lower() in _TRUE:
                return True
            if value.lower() in _FALSE:
                return False
            raise StartupError(f"{ENV_PREFIX}{name} must be true or false, got {value!r}.")

        port_text = env_value("PORT")
        try:
            port = int(port_text) if port_text else defaults.port
        except ValueError:
            raise StartupError(f"{ENV_PREFIX}PORT must be a number, got {port_text!r}.") from None

        model = env_value("DEFAULT_MODEL") or defaults.default_model
        if model not in MODELS:
            raise StartupError(
                f"{ENV_PREFIX}DEFAULT_MODEL must be one of {', '.join(MODELS)}, got {model!r}."
            )

        data_dir = env_value("DATA_DIR")
        return cls(
            data_dir=Path(data_dir).expanduser() if data_dir else defaults.data_dir,
            host=env_value("HOST") or defaults.host,
            port=port,
            default_model=cast(Model, model),
            web_search=env_bool("WEB_SEARCH", defaults.web_search),
            allow_api_key=env_bool("ALLOW_API_KEY", defaults.allow_api_key),
            api_key_present=bool(environ.get("ANTHROPIC_API_KEY", "").strip()),
        )


def _is_ipv4_loopback(host: str) -> bool:
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.version == 4 and address.is_loopback
