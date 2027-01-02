import errno
import re
import socket
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import replace
from logging.handlers import RotatingFileHandler
from pathlib import Path

import httpx2
import pytest
from fastapi import FastAPI

from read_with_me.__main__ import make_server, run
from read_with_me.app import create_app
from read_with_me.config import Config
from read_with_me.keep_awake import KeepAwake
from read_with_me.pairing import Pairing, PairingCode
from read_with_me.phone_mode_log import events, writing_to
from read_with_me.phone_network import PhoneNetwork
from read_with_me.provider import Done, TextDelta
from read_with_me.text_mode.converter import CONVERTER_VERSION
from tests.clients import (
    APP_NAME,
    MAC_IP,
    MAC_NAME,
    NETWORK,
    PHONE_IP,
    mac_client,
    other_device,
    paired_phone,
)
from tests.fake_provider import FakeProvider, Pause
from tests.fake_sleep import RecordingSleepBlocker
from tests.pdf_fixtures import drawn_pdf, text_pdf
from tests.test_text_mode import PROSE, prose_page
from tests.test_text_mode_conversion import Script, wait_until


class RecordingServe:
    """Stands in for the real uvicorn server + browser launch at the process boundary."""

    def __init__(self) -> None:
        self.calls: list[tuple[FastAPI, Config]] = []

    def __call__(self, app: FastAPI, config: Config) -> None:
        self.calls.append((app, config))


@pytest.fixture
def serve() -> RecordingServe:
    return RecordingServe()


def start(
    env: dict[str, str], serve: RecordingServe, *arguments: str, network: PhoneNetwork = NETWORK
) -> int:
    """A start on a free port, whatever this Mac is running."""
    return run(
        env,
        arguments,
        serve=serve,
        join_network=lambda: network,
        is_listening=lambda host, port: False,
    )


@pytest.fixture
def base_env(tmp_path: Path) -> dict[str, str]:
    return {"READ_WITH_ME_DATA_DIR": str(tmp_path / "data")}


def test_starts_on_localhost_8000_with_safe_defaults(
    serve: RecordingServe, base_env: dict[str, str]
) -> None:
    exit_code = start(base_env, serve)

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

    start(env, serve)

    [(_, config)] = serve.calls
    assert config.data_dir == tmp_path / "elsewhere"
    assert config.port == 8123
    assert config.default_model == "opus"
    assert config.web_search is False


def test_refuses_to_start_when_api_key_is_set(
    serve: RecordingServe, base_env: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    env = {**base_env, "ANTHROPIC_API_KEY": "sk-ant-test"}

    exit_code = start(env, serve)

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

    exit_code = start(env, serve)

    assert exit_code == 0
    [(_, config)] = serve.calls
    assert config.allow_api_key is True


def test_refuses_to_listen_beyond_localhost(
    serve: RecordingServe, base_env: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    env = {**base_env, "READ_WITH_ME_HOST": "0.0.0.0"}

    exit_code = start(env, serve)

    assert exit_code != 0
    assert serve.calls == []
    assert "0.0.0.0" in capsys.readouterr().err


def test_refuses_unknown_default_model(
    serve: RecordingServe, base_env: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    env = {**base_env, "READ_WITH_ME_DEFAULT_MODEL": "sonet"}

    exit_code = start(env, serve)

    assert exit_code != 0
    assert serve.calls == []
    assert "sonet" in capsys.readouterr().err


# --- Phone mode


def test_normal_start_never_listens_beyond_the_mac(
    serve: RecordingServe, base_env: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    start(base_env, serve)

    [(_, config)] = serve.calls
    assert config.phone is None
    assert config.bind_address == "127.0.0.1"
    assert "/pair" not in capsys.readouterr().out


def test_phone_flag_listens_on_the_network_and_prints_working_links(
    serve: RecordingServe, base_env: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert start({**base_env, "READ_WITH_ME_PORT": "8123"}, serve, "--phone") == 0

    [(app, config)] = serve.calls
    assert config.bind_address == "0.0.0.0"
    output = capsys.readouterr().out
    assert "█" in output
    links = re.findall(r"http://\S+/pair\S+", output)
    assert [link.split("/pair")[0] for link in links] == [
        f"http://{APP_NAME}:8123",
        f"http://{MAC_IP}:8123",
    ]
    with mac_client(app):
        for host, link in zip([APP_NAME, MAC_IP], links):
            assert 'id="library"' in other_device(app, host).get(link).text


def printed_code(output: str) -> str:
    [code] = re.findall(r"^ +(\d{3} \d{3})$", output, re.MULTILINE)
    return str(code)


def test_phone_mode_prints_a_code_that_pairs_and_is_new_at_every_start(
    serve: RecordingServe, base_env: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    codes = []
    for _ in range(3):
        start(base_env, serve, "--phone")
        codes.append(printed_code(capsys.readouterr().out))
    assert len(set(codes)) > 1

    (app, _) = serve.calls[-1]
    with mac_client(app):
        icon = other_device(app, APP_NAME)
        assert 'id="library"' in icon.post("/pair", data={"code": codes[-1]}).text


def test_phone_mode_says_what_keeps_the_mac_awake(
    serve: RecordingServe, base_env: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    start(base_env, serve, "--phone")

    output = capsys.readouterr().out
    assert "lid open" in output
    assert "charger connected" in output


def test_a_name_that_cant_be_announced_leaves_only_the_working_link(
    serve: RecordingServe, base_env: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    network = replace(NETWORK, name_problem="another device on this network uses it")

    assert start(base_env, serve, "--phone", network=network) == 0

    output = capsys.readouterr().out
    assert re.findall(r"http://\S+/pair", output) == [f"http://{MAC_IP}:8000/pair"]
    assert f"{APP_NAME} can't be used: another device on this network uses it" in output


def test_phone_mode_without_a_network_prints_only_the_name(
    serve: RecordingServe, base_env: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    offline = PhoneNetwork(MAC_NAME, ip_address=None, name_problem="the Mac isn't connected")

    start(base_env, serve, "--phone", network=offline)

    output = capsys.readouterr().out
    assert re.findall(r"http://\S+/pair", output) == [f"http://{APP_NAME}:8000/pair"]
    assert "isn't connected" in output


def test_phone_mode_still_refuses_another_host_setting(
    serve: RecordingServe, base_env: dict[str, str]
) -> None:
    assert start({**base_env, "READ_WITH_ME_HOST": "0.0.0.0"}, serve, "--phone") != 0
    assert serve.calls == []


def test_the_link_stays_the_same_until_a_reset(
    serve: RecordingServe, base_env: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    def printed_links() -> list[str]:
        start(base_env, serve, "--phone")
        return re.findall(r"http://\S+/pair\S+", capsys.readouterr().out)

    first = printed_links()
    assert printed_links() == first

    assert start(base_env, serve, "--reset-phone") == 0

    assert len(serve.calls) == 2  # a reset alone doesn't start the app
    assert set(printed_links()).isdisjoint(first)


def test_secret_is_readable_only_by_the_user(serve: RecordingServe, base_env: dict[str, str]) -> None:
    secret_file = Path(base_env["READ_WITH_ME_DATA_DIR"]) / "phone_secret"
    start(base_env, serve, "--phone")
    assert secret_file.stat().st_mode & 0o777 == 0o600

    secret_file.chmod(0o644)
    start(base_env, serve, "--phone")
    assert secret_file.stat().st_mode & 0o777 == 0o600


def never_join() -> PhoneNetwork:
    raise AssertionError("announced the app's name")


def test_normal_start_announces_no_name(serve: RecordingServe, base_env: dict[str, str]) -> None:
    exit_code = run(
        base_env, serve=serve, join_network=never_join, is_listening=lambda host, port: False
    )
    assert exit_code == 0


@pytest.mark.parametrize("first_start_listens_on", ["127.0.0.1", "0.0.0.0"])
@pytest.mark.parametrize("second_start", [[], ["--phone"]])
def test_a_second_start_on_the_same_port_is_refused(
    serve: RecordingServe,
    base_env: dict[str, str],
    capsys: pytest.CaptureFixture[str],
    first_start_listens_on: str,
    second_start: list[str],
) -> None:
    with socket.socket() as first:
        first.bind((first_start_listens_on, 0))
        first.listen()
        port = first.getsockname()[1]
        env = {**base_env, "READ_WITH_ME_PORT": str(port)}

        assert run(env, second_start, serve=serve, join_network=never_join) != 0

    assert serve.calls == []
    message = capsys.readouterr().err
    assert str(port) in message
    assert "Ctrl+C" in message
    assert "READ_WITH_ME_PORT" in message


# --- The phone mode log


class ServeOnce:
    """Runs the app's start and stop, with a paired phone's visit in between, and keeps the
    secrets that must not be logged."""

    def __init__(self) -> None:
        self.private: list[str] = [PHONE_IP, MAC_IP, APP_NAME, MAC_NAME]

    def __call__(self, app: FastAPI, config: Config) -> None:
        secret = Pairing(config.data_dir).secret()
        with mac_client(app) as browser:
            phone = paired_phone(app, config)
            phone.portal = browser.portal
            self.private += [secret, *phone.cookies.values()]
            assert phone.post("/api/phone/heartbeat").json()["phone"] is True


def phone_log_path(env: dict[str, str]) -> Path:
    return Path(env["READ_WITH_ME_DATA_DIR"]) / "logs" / "phone-mode.log"


def test_phone_mode_log_survives_a_restart_and_holds_nothing_private(
    base_env: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    serve = ServeOnce()
    for _ in range(2):
        assert run(
            base_env, ["--phone"], serve=serve, join_network=lambda: NETWORK,
            is_listening=lambda host, port: False,
        ) == 0
        serve.private.append(printed_code(capsys.readouterr().out))

    log = phone_log_path(base_env).read_text()
    assert log.count("phone mode started") == 2
    assert log.count("phone active") == 2
    assert log.count("phone mode stopped normally") == 2
    for private in serve.private:
        assert private not in log
        assert private.replace(" ", "") not in log


def test_a_normal_start_writes_no_log(serve: RecordingServe, base_env: dict[str, str]) -> None:
    start(base_env, serve)
    assert not phone_log_path(base_env).parent.exists()


def test_a_log_that_cant_be_opened_warns_once_and_the_app_runs(
    base_env: dict[str, str], caplog: pytest.LogCaptureFixture
) -> None:
    phone_log_path(base_env).mkdir(parents=True)  # a folder where the file should be
    serve = ServeOnce()

    assert run(
        base_env, ["--phone"], serve=serve, join_network=lambda: NETWORK,
        is_listening=lambda host, port: False,
    ) == 0

    assert len(serve.private) > 4
    assert len([r for r in caplog.records if "phone-mode.log" in r.getMessage()]) == 1


@contextmanager
def full_disk() -> Iterator[None]:
    """Nothing can be written to an open log file any more."""

    def refuse(handler: RotatingFileHandler) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(RotatingFileHandler, "flush", refuse, raising=False)
        yield


def test_a_log_that_stops_being_writable_warns_once(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, capfd: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "logs" / "phone-mode.log"
    with writing_to(path), full_disk():
        events.info("one")
        events.info("two")

    assert len([r for r in caplog.records if "phone-mode.log" in r.getMessage()]) == 1
    assert "Traceback" not in capfd.readouterr().err


def test_the_log_is_limited_to_four_files_of_1_mb(tmp_path: Path) -> None:
    path = tmp_path / "logs" / "phone-mode.log"
    with writing_to(path):
        for _ in range(60):
            events.info("x" * 100_000)
    files = sorted(path.parent.iterdir())
    assert [file.name for file in files] == ["phone-mode.log"] + [
        f"phone-mode.log.{n}" for n in (1, 2, 3)
    ]
    assert all(file.stat().st_size <= 1_000_000 for file in files)


# --- The real server


@contextmanager
def running(
    app: FastAPI, config: Config, quit_when: threading.Event | None = None
) -> Iterator[str]:
    """The app behind the real server on a free port, listening on the Mac only. It quits
    after the block, or as soon as quit_when is set."""
    server = make_server(app, config)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]})
        thread.start()

        def quit_early() -> None:
            assert quit_when
            quit_when.wait()
            server.should_exit = True

        if quit_when:
            threading.Thread(target=quit_early, daemon=True).start()
        try:
            while not server.started:
                assert thread.is_alive()
                time.sleep(0.01)
            yield f"http://127.0.0.1:{listener.getsockname()[1]}"
        finally:
            server.should_exit = True
            thread.join()


def test_server_keeps_the_secret_out_of_its_logs_and_ignores_proxy_headers(
    config: Config, capfd: pytest.CaptureFixture[str]
) -> None:
    config = replace(config, phone=NETWORK)
    secret = Pairing(config.data_dir).secret()
    encoded = "".join(f"%{ord(character):02X}" for character in secret)
    code = PairingCode(Pairing(config.data_dir))
    digits = code.text.replace(" ", "")
    keep_awake = KeepAwake(RecordingSleepBlocker())
    app = create_app(config, provider=FakeProvider(), keep_awake=keep_awake, pairing_code=code)

    with running(app, config) as url, httpx2.Client(base_url=url) as mac:
        assert mac.get(f"/pair?key={secret}").status_code == 303
        assert mac.post("/pair", data={"code": code.text}).status_code == 303
        assert mac.post("/pair", data={"code": digits + "9"}).status_code == 403
        for path in [f"/pair?code={digits}", f"/pair/{digits}", f"/{digits}", f"/?{digits}"]:
            mac.get(path)
        for path in [
            f"/pair?key={secret}x",
            f"/pair?key={secret[:-4]}",
            f"/pair?key={encoded}",
            f"/pair?{secret}",
            f"/pair/{secret}",
            f"/pair{secret[:-4]}",
            f"//PAIR%3Fkey={secret}",
            f"/{secret}",
            f"/{encoded}",
            f"/api/books?key={secret}",
        ]:
            mac.get(path)
        assert mac.get("/api/books", headers={"X-Forwarded-For": "8.8.8.8"}).status_code == 200

    logged = "".join(capfd.readouterr())
    assert "GET /api/books" in logged
    assert "POST /pair" in logged
    assert digits not in logged and code.text not in logged
    assert secret[:-4] not in logged
    assert encoded[:30] not in logged


def test_quitting_does_not_wait_for_a_page_that_hangs(
    config: Config, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    script = Script(tmp_path / "script")
    script.hang_on(1)
    config = replace(config, phone=NETWORK)
    blocker = RecordingSleepBlocker()
    app = create_app(
        config,
        provider=FakeProvider(),
        keep_awake=KeepAwake(blocker),
        page_worker=script.worker(CONVERTER_VERSION),
    )

    def ask_for_the_page(url: str) -> None:
        with suppress(httpx2.HTTPError):
            httpx2.get(url, timeout=60)

    with running(app, config) as url:
        files = {"file": ("a.pdf", drawn_pdf([prose_page(PROSE)]), "application/pdf")}
        book = httpx2.post(f"{url}/api/books", files=files).json()
        page = f"{url}/api/books/{book['id']}/text-mode/pages/1"
        reader = threading.Thread(target=ask_for_the_page, args=(page,))
        reader.start()
        wait_until(lambda: script.started == [1])
        assert blocker.holding
        quitting = time.monotonic()

    assert time.monotonic() - quitting < 4
    assert not blocker.holding
    reader.join()
    assert "Traceback" not in "".join(capfd.readouterr())


def test_quitting_stops_a_reply_and_keeps_its_text(config: Config) -> None:
    provider = FakeProvider()
    provider.will_reply(TextDelta("Half an"), Pause(30), TextDelta(" answer"), Done())
    app = create_app(config, provider=provider)
    events: list[str] = []
    quit_now = threading.Event()

    def read_the_reply(response: httpx2.Response) -> None:
        events.extend(response.iter_text())

    with running(app, config, quit_now) as url, httpx2.Client(base_url=url) as mac:
        files = {"file": ("a.pdf", text_pdf(["text"]), "application/pdf")}
        book = mac.post("/api/books", files=files).json()
        chat = mac.post(f"/api/books/{book['id']}/chats").json()
        body = {"content": "Hi", "current_page": 1}
        with mac.stream("POST", f"/api/chats/{chat['id']}/messages", json=body) as response:
            reader = threading.Thread(target=read_the_reply, args=(response,))
            reader.start()
            wait_until(lambda: any("Half an" in event for event in events))
            quitting = time.monotonic()
            quit_now.set()
            reader.join()
    assert time.monotonic() - quitting < 4
    assert "event: stopped" in events[-1]

    with mac_client(create_app(config, provider=provider)) as restarted:
        *_, reply = restarted.get(f"/api/chats/{chat['id']}/messages").json()
        assert (reply["status"], reply["content"]) == ("stopped", "Half an")


def test_replies_stream_through_the_gate_as_they_are_written(config: Config) -> None:
    provider = FakeProvider()
    provider.will_reply(TextDelta("First"), Pause(1.5), TextDelta("second"), Done())
    app = create_app(config, provider=provider)

    with running(app, config) as url, httpx2.Client(base_url=url) as mac:
        files = {"file": ("a.pdf", text_pdf(["text"]), "application/pdf")}
        book = mac.post("/api/books", files=files).json()
        chat = mac.post(f"/api/books/{book['id']}/chats").json()
        started = time.monotonic()
        body = {"content": "Hi", "current_page": 1}
        with mac.stream("POST", f"/api/chats/{chat['id']}/messages", json=body) as response:
            for text in response.iter_text():
                if "First" in text:
                    break
            assert time.monotonic() - started < 1
