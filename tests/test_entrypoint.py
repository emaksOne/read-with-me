from pathlib import Path

import pytest
from fastapi import FastAPI

from read_with_me.__main__ import run
from read_with_me.config import Config


class RecordingServe:
    """Stands in for the real uvicorn server + browser launch at the process boundary."""

    def __init__(self) -> None:
        self.calls: list[tuple[FastAPI, Config]] = []

    def __call__(self, app: FastAPI, config: Config) -> None:
        self.calls.append((app, config))


@pytest.fixture
def serve() -> RecordingServe:
    return RecordingServe()


@pytest.fixture
def base_env(tmp_path: Path) -> dict[str, str]:
    return {"READ_WITH_ME_DATA_DIR": str(tmp_path / "data")}


def test_starts_on_localhost_8000_with_safe_defaults(
    serve: RecordingServe, base_env: dict[str, str]
) -> None:
    exit_code = run(base_env, serve=serve)

    assert exit_code == 0
    [(_, config)] = serve.calls
    assert config.host == "127.0.0.1"
    assert config.port == 8000
    assert config.default_model == "sonnet"
    assert config.web_search is True
    assert config.allow_api_key is False


def test_config_is_read_from_environment(serve: RecordingServe, tmp_path: Path) -> None:
    env = {
        "READ_WITH_ME_DATA_DIR": str(tmp_path / "elsewhere"),
        "READ_WITH_ME_PORT": "8123",
        "READ_WITH_ME_DEFAULT_MODEL": "opus",
        "READ_WITH_ME_WEB_SEARCH": "false",
    }

    run(env, serve=serve)

    [(_, config)] = serve.calls
    assert config.data_dir == tmp_path / "elsewhere"
    assert config.port == 8123
    assert config.default_model == "opus"
    assert config.web_search is False


def test_refuses_to_start_when_api_key_is_set(
    serve: RecordingServe, base_env: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    env = {**base_env, "ANTHROPIC_API_KEY": "sk-ant-test"}

    exit_code = run(env, serve=serve)

    assert exit_code != 0
    assert serve.calls == []
    message = capsys.readouterr().err
    assert "ANTHROPIC_API_KEY" in message
    assert "unset ANTHROPIC_API_KEY" in message
    assert "READ_WITH_ME_ALLOW_API_KEY" in message


def test_starts_despite_api_key_when_explicitly_allowed(
    serve: RecordingServe, base_env: dict[str, str]
) -> None:
    env = {**base_env, "ANTHROPIC_API_KEY": "sk-ant-test", "READ_WITH_ME_ALLOW_API_KEY": "true"}

    exit_code = run(env, serve=serve)

    assert exit_code == 0
    [(_, config)] = serve.calls
    assert config.allow_api_key is True


def test_refuses_to_listen_beyond_localhost(
    serve: RecordingServe, base_env: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    env = {**base_env, "READ_WITH_ME_HOST": "0.0.0.0"}

    exit_code = run(env, serve=serve)

    assert exit_code != 0
    assert serve.calls == []
    assert "0.0.0.0" in capsys.readouterr().err


def test_refuses_unknown_default_model(
    serve: RecordingServe, base_env: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    env = {**base_env, "READ_WITH_ME_DEFAULT_MODEL": "sonet"}

    exit_code = run(env, serve=serve)

    assert exit_code != 0
    assert serve.calls == []
    assert "sonet" in capsys.readouterr().err
