"""Entry point: `uv run read-with-me` starts the server and opens the browser."""

import os
import sys
import threading
import time
import webbrowser
from collections.abc import Callable, Mapping

import uvicorn
from fastapi import FastAPI

from read_with_me.app import create_app
from read_with_me.config import Config, StartupError

Serve = Callable[[FastAPI, Config], None]


def serve_and_open_browser(app: FastAPI, config: Config) -> None:
    server = uvicorn.Server(uvicorn.Config(app, host=config.host, port=config.port))
    url = f"http://{config.host}:{config.port}/"

    def open_when_ready() -> None:
        while not server.started:
            if server.should_exit:
                return
            time.sleep(0.05)
        webbrowser.open(url)

    threading.Thread(target=open_when_ready, daemon=True).start()
    server.run()


def run(environ: Mapping[str, str], serve: Serve = serve_and_open_browser) -> int:
    try:
        config = Config.from_env(environ)
        app = create_app(config)
    except StartupError as error:
        print(f"Read With Me did not start.\n\n{error}", file=sys.stderr)
        return 1
    serve(app, config)
    return 0


def main() -> None:
    sys.exit(run(os.environ))


if __name__ == "__main__":
    main()
