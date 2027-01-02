"""Entry point: `uv run read-with-me` starts the server and opens the browser."""

import argparse
import copy
import logging
import os
import socket
import sys
import threading
import time
import webbrowser
from collections.abc import Callable, Mapping, Sequence
from contextlib import nullcontext
from dataclasses import replace
from typing import Any

import uvicorn
from fastapi import FastAPI
from uvicorn.config import LOGGING_CONFIG

from read_with_me.app import create_app, end_open_requests
from read_with_me.config import ENV_PREFIX, Config, StartupError
from read_with_me.pairing import Pairing, PairingCode
from read_with_me.phone_mode_log import writing_to
from read_with_me.phone_network import (
    PAIRING_PATH,
    PhoneNetwork,
    join_phone_network,
    pairing_instructions,
)

Serve = Callable[[FastAPI, Config], None]


class _Server(uvicorn.Server):
    """uvicorn, which waits for open requests before it tells the app to stop, so the app has
    to end them first."""

    def __init__(self, config: uvicorn.Config, app: FastAPI) -> None:
        super().__init__(config)
        self._app = app

    async def shutdown(self, sockets: list[socket.socket] | None = None) -> None:
        await end_open_requests(self._app)
        await super().shutdown(sockets)


def make_server(app: FastAPI, config: Config) -> uvicorn.Server:
    return _Server(
        uvicorn.Config(
            app,
            host=config.bind_address,
            port=config.port,
            # The gate trusts the connection's address, so no header may replace it.
            proxy_headers=False,
            log_config=_log_config(),
            # For a request that still doesn't end, such as a download to a phone that left.
            timeout_graceful_shutdown=2,
        ),
        app,
    )


def serve_and_open_browser(app: FastAPI, config: Config) -> None:
    server = make_server(app, config)
    url = f"http://{config.host}:{config.port}/"

    def open_when_ready() -> None:
        while not server.started:
            if server.should_exit:
                return
            time.sleep(0.05)
        webbrowser.open(url)

    threading.Thread(target=open_when_ready, daemon=True).start()
    server.run()


def _is_listening(host: str, port: int) -> bool:
    """Whether a program answers there. Binding the port wouldn't tell: macOS lets phone mode
    listen on every address while another copy listens on 127.0.0.1, and the reverse."""
    try:
        socket.create_connection((host, port), timeout=2).close()
    except TimeoutError:
        return True  # A free port refuses at once. This one is taken by a busy program.
    except OSError:
        return False
    return True


def run(
    environ: Mapping[str, str],
    arguments: Sequence[str] = (),
    serve: Serve = serve_and_open_browser,
    join_network: Callable[[], PhoneNetwork] = join_phone_network,
    is_listening: Callable[[str, int], bool] = _is_listening,
) -> int:
    options = _parse(arguments)
    try:
        config = Config.from_env(environ)
        pairing = Pairing(config.data_dir)
        if options.reset_phone:
            pairing.reset()
            print("Every paired device is disconnected. To pair again, start with --phone.")
            if not options.phone:
                return 0
        if is_listening(config.host, config.port):
            raise StartupError(_already_running(config.port))
        if options.phone:
            config = replace(config, phone=join_network())
        code = PairingCode(pairing) if config.phone else None
        app = create_app(config, pairing_code=code)
    except StartupError as error:
        print(f"Read With Me did not start.\n\n{error}", file=sys.stderr)
        return 1
    if config.phone and code:
        instructions = pairing_instructions(
            config.phone, config.port, pairing.secret(), code.text
        )
        # Flushed, so it comes before the server's own output.
        print(instructions, flush=True)
    log_file = config.data_dir / "logs" / "phone-mode.log"
    with writing_to(log_file) if config.phone else nullcontext():
        serve(app, config)
    return 0


def _already_running(port: int) -> str:
    return (
        f"Port {port} is in use, most likely by Read With Me in another terminal.\n"
        "\n"
        "To restart it or switch phone mode on or off, press Ctrl+C in that terminal, then "
        "start again.\n"
        f"If another program uses the port, set {ENV_PREFIX}PORT to a different number."
    )


def main() -> None:
    sys.exit(run(os.environ, sys.argv[1:]))


def _parse(arguments: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="read-with-me", description="Local PDF reader with an AI chat about the book."
    )
    parser.add_argument(
        "--phone",
        action="store_true",
        help="phone mode: also let a paired phone on your Wi-Fi use the app",
    )
    parser.add_argument(
        "--reset-phone",
        action="store_true",
        help="disconnect every paired phone, then exit unless --phone is given too",
    )
    return parser.parse_args(arguments)


def _log_config() -> dict[str, Any]:
    """uvicorn's own logging, with request paths cut down before they are written."""
    config = copy.deepcopy(LOGGING_CONFIG)
    config["filters"] = {"plain_paths": {"()": lambda: _log_plain_path}}
    config["handlers"]["access"]["filters"] = ["plain_paths"]
    return config


def _log_plain_path(record: logging.LogRecord) -> bool:
    """Keeps the pairing secret out of the access log: no query strings, and no refused
    or unknown path, which may be a mistyped pairing link."""
    if isinstance(record.args, tuple) and len(record.args) == 5:
        client, method, target, http_version, status = record.args
        path = str(target).split("?", 1)[0]
        refused = isinstance(status, int) and 400 <= status < 500
        if refused and path != PAIRING_PATH and not path.startswith("/api/"):
            path = "[hidden]"
        record.args = (client, method, path, http_version, status)
    return True


if __name__ == "__main__":
    main()
