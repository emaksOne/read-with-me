"""Who may use the app, and how a phone gets in: the same app seen by different devices."""

import re
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest
from fastapi import FastAPI, Request
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from httpx2 import Response
from starlette.routing import Mount, Route
from starlette.websockets import WebSocketDisconnect

from read_with_me.access_gate import is_from_phone
from read_with_me.app import create_app
from read_with_me.config import Config
from read_with_me.keep_awake import KeepAwake
from read_with_me.pairing import Pairing, PairingCode
from tests.clients import APP_NAME, MAC_IP, MAC_NAME, NETWORK, mac_client, other_device
from tests.fake_provider import FakeProvider
from tests.fake_sleep import RecordingSleepBlocker
from tests.pdf_fixtures import text_pdf

PAIRING_PAGE = "Scan the QR code on your Mac"


def phone_app(config: Config, code: PairingCode | None = None) -> FastAPI:
    """The app in phone mode, without keeping this Mac awake for real."""
    return create_app(
        config, FakeProvider(), KeepAwake(RecordingSleepBlocker()), pairing_code=code
    )


@pytest.fixture
def phone_config(config: Config) -> Config:
    return replace(config, phone=NETWORK)


@pytest.fixture
def secret(phone_config: Config) -> str:
    return Pairing(phone_config.data_dir).secret()


@pytest.fixture
def code(phone_config: Config, secret: str) -> PairingCode:
    return PairingCode(Pairing(phone_config.data_dir))


@pytest.fixture
def app(phone_config: Config, code: PairingCode) -> Iterator[FastAPI]:
    app = phone_app(phone_config, code)
    with mac_client(app):  # runs the app's start-up and shutdown
        yield app


def pair(device: TestClient, secret: str) -> None:
    device.get("/pair", params={"key": secret})
    assert device.get("/api/books").status_code == 200


def all_requests(app: FastAPI) -> list[tuple[str, str]]:
    """Every method and path the app answers, with ids filled in."""
    found: list[tuple[str, str]] = []
    for route in app.routes:
        if isinstance(route, Route):
            path = re.sub(r"\{[^}]*\}", "1", route.path)
            found += [(method, path) for method in sorted(route.methods or ())]
    for path, operations in app.openapi()["paths"].items():
        found += [(method.upper(), re.sub(r"\{[^}]*\}", "1", path)) for method in operations]
    assert any(isinstance(route, Mount) for route in app.routes)
    found += [("GET", path) for path in ("/", "/app.js", "/index.html", "/no/such/path")]
    return sorted(set(found))


# --- Strangers


def test_a_stranger_gets_only_the_pairing_page_from_every_route(app: FastAPI) -> None:
    mac = mac_client(app)
    mac.post("/api/books", files={"file": ("secret-book.pdf", text_pdf(["text"]), "application/pdf")})
    before = mac.get("/api/books").json()
    assert len(before) == 1
    stranger = other_device(app)
    requests = all_requests(app)
    assert ("DELETE", "/api/books/1") in requests
    assert ("GET", "/api/books/1/text-mode/pages/1/pictures/1") in requests
    assert ("GET", "/docs") in requests and ("GET", "/openapi.json") in requests

    for method, path in [*requests, ("OPTIONS", "/api/books"), ("POST", "/pair")]:
        response = stranger.request(method, path, follow_redirects=False)
        assert response.status_code == 403, (method, path)
        if method != "HEAD":
            assert PAIRING_PAGE in response.text, (method, path)
        assert "secret-book" not in response.text
        assert "set-cookie" not in response.headers

    assert mac.get("/api/books").json() == before


def test_a_stranger_cannot_open_a_websocket(app: FastAPI) -> None:
    with pytest.raises(WebSocketDisconnect):
        with other_device(app).websocket_connect("/api/books"):
            pass


@pytest.mark.parametrize(
    "headers",
    [
        {"X-Forwarded-For": "127.0.0.1"},
        {"Forwarded": "for=127.0.0.1"},
        {"X-Real-IP": "127.0.0.1"},
        {"Host": "127.0.0.1:8000"},
        {"Cookie": "read_with_me_phone="},
        {"Cookie": "read_with_me_phone=wrong"},
        {"Cookie": "read_with_me_phone=\u00e9".encode().decode("latin-1")},
    ],
)
def test_a_stranger_cannot_pass_by_sending_a_header(app: FastAPI, headers: dict[str, str]) -> None:
    raw = {name.encode(): value.encode("latin-1") for name, value in headers.items()}
    assert other_device(app).get("/api/books", headers=raw).status_code == 403


# --- Pairing


@pytest.mark.parametrize("host", [MAC_NAME, MAC_IP])
def test_pairing_link_opens_the_app_at_a_clean_address(
    app: FastAPI, secret: str, host: str
) -> None:
    phone = other_device(app, host)

    response = phone.get("/pair", params={"key": secret}, follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/"
    assert response.headers["cache-control"] == "no-store"
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/" in cookie
    max_age = re.search(r"max-age=(\d+)", cookie)
    assert max_age and int(max_age.group(1)) >= 180 * 24 * 3600
    assert 'id="library"' in phone.get("/").text
    assert phone.get("/api/books").json() == []


@pytest.mark.parametrize("query", ["", "?key=", "?key=wrong", "?key=%FF%00", "?key=é", "?other=1"])
def test_a_wrong_pairing_link_does_not_pair(app: FastAPI, query: str) -> None:
    device = other_device(app)

    response = device.get(f"/pair{query}", follow_redirects=False)

    assert response.status_code == 403
    assert PAIRING_PAGE in response.text
    assert device.get("/api/books").status_code == 403


def test_using_the_app_renews_the_pairing(app: FastAPI, secret: str) -> None:
    phone = other_device(app)
    pair(phone, secret)

    assert "max-age=" in phone.get("/").headers["set-cookie"].lower()


def test_pairing_survives_a_restart(phone_config: Config, app: FastAPI, secret: str) -> None:
    phone = other_device(app)
    pair(phone, secret)

    restarted = phone_app(phone_config)
    with mac_client(restarted):
        same_phone = other_device(restarted)
        same_phone.cookies = phone.cookies
        assert same_phone.get("/api/books").status_code == 200


def test_reset_disconnects_a_paired_phone_at_once(
    phone_config: Config, app: FastAPI, secret: str
) -> None:
    phone = other_device(app)
    pair(phone, secret)

    new_secret = Pairing(phone_config.data_dir).reset()

    assert phone.get("/api/books").status_code == 403
    assert phone.get("/pair", params={"key": secret}).status_code == 403
    pair(phone, new_secret)


def test_a_missing_secret_lets_nobody_in(phone_config: Config, app: FastAPI, secret: str) -> None:
    phone = other_device(app)
    pair(phone, secret)

    for path in phone_config.data_dir.glob("phone_secret*"):
        path.write_text("")

    assert phone.get("/api/books").status_code == 403
    assert other_device(app).get("/pair", params={"key": ""}).status_code == 403


# --- Pairing with a typed code


def type_code(device: TestClient, code: str) -> Response:
    """Sends the form of the pairing page, without following the redirect."""
    return device.post("/pair", data={"code": code}, follow_redirects=False)


def wrong_codes(code: PairingCode, count: int) -> list[str]:
    right = int(code.text.replace(" ", ""))
    return [f"{(right + step) % 1_000_000:06}" for step in range(1, count + 1)]


def is_paired(device: TestClient) -> bool:
    return device.get("/api/books").status_code == 200


def test_typing_the_code_pairs_a_device_and_lasts_across_a_restart(
    phone_config: Config, app: FastAPI, code: PairingCode
) -> None:
    icon = other_device(app)
    assert 'name="code"' in icon.get("/").text

    response = type_code(icon, code.text)

    assert response.status_code == 303
    assert response.headers["location"] == "/"
    assert response.headers["cache-control"] == "no-store"
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert code.text.replace(" ", "") not in cookie
    assert 'id="library"' in icon.get("/").text

    restarted = phone_app(phone_config, PairingCode(Pairing(phone_config.data_dir)))
    with mac_client(restarted):
        same_icon = other_device(restarted)
        same_icon.cookies = icon.cookies
        assert is_paired(same_icon)


def test_the_code_works_with_or_without_the_space_and_on_several_devices(
    app: FastAPI, code: PairingCode
) -> None:
    for typed in [code.text, code.text.replace(" ", ""), f" {code.text} "]:
        device = other_device(app)
        assert type_code(device, typed).status_code == 303
        assert is_paired(device)


def test_wrong_codes_are_refused_and_guessing_ends_for_every_device_together(
    app: FastAPI, code: PairingCode, secret: str
) -> None:
    paired = other_device(app)
    pair(paired, secret)
    for wrong in wrong_codes(code, 4):
        response = type_code(other_device(app), wrong)
        assert response.status_code == 403
        assert "set-cookie" not in response.headers
        assert "That isn't the code" in response.text
        assert wrong not in response.text
    # A right code doesn't give a guesser new attempts.
    assert type_code(other_device(app), code.text).status_code == 303

    last = type_code(other_device(app), wrong_codes(code, 5)[-1])

    for page in [last, type_code(other_device(app), code.text), other_device(app).get("/")]:
        assert page.status_code == 403
        assert "Too many wrong codes" in page.text
        assert 'name="code"' not in page.text
    assert is_paired(paired)
    pair(other_device(app), secret)  # the QR link still works


def test_guesses_sent_at_once_share_the_same_few_attempts(app: FastAPI, code: PairingCode) -> None:
    with ThreadPoolExecutor(max_workers=20) as pool:
        pages = list(
            pool.map(lambda wrong: type_code(other_device(app), wrong).text, wrong_codes(code, 40))
        )

    assert sum("That isn't the code" in page for page in pages) <= 4
    assert type_code(other_device(app), code.text).status_code == 403


def test_an_old_code_is_refused_after_a_restart(phone_config: Config, code: PairingCode) -> None:
    newer = PairingCode(Pairing(phone_config.data_dir))
    while newer.text == code.text:
        newer = PairingCode(Pairing(phone_config.data_dir))
    restarted = phone_app(phone_config, newer)
    with mac_client(restarted):
        device = other_device(restarted)
        assert type_code(device, code.text).status_code == 403
        assert not is_paired(device)


@pytest.mark.parametrize("files_left", ["new secret", "no secret"])
def test_a_reset_ends_the_code_at_once(
    phone_config: Config, app: FastAPI, code: PairingCode, files_left: str
) -> None:
    if files_left == "new secret":
        Pairing(phone_config.data_dir).reset()
    else:
        (phone_config.data_dir / "phone_secret").unlink()
    device = other_device(app)

    response = type_code(device, code.text)

    assert response.status_code == 403
    assert "set-cookie" not in response.headers
    assert "pairing was reset" in response.text
    assert 'name="code"' not in response.text
    assert not is_paired(device)


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"code=",
        b"code=12345",
        b"code=1234567",
        b"code=abcdef",
        "code=\u0661\u0662\u0663\u0664\u0665\u0666".encode(),
        b"code=%FF%00",
        b"\xff\xfe\x00",
        b"code=000000&code=000001",
        b'{"code": "000000"}',
        b"&" * 900,
        b"code=" + b"1" * 5_000_000,
    ],
)
def test_a_malformed_form_is_refused_and_uses_no_attempt(
    app: FastAPI, code: PairingCode, body: bytes
) -> None:
    for _ in range(6):
        response = other_device(app).post("/pair", content=body, follow_redirects=False)
        assert response.status_code == 403
        assert "set-cookie" not in response.headers
    assert type_code(other_device(app), code.text).status_code == 303


def test_a_right_code_in_an_oversized_form_is_refused(app: FastAPI, code: PairingCode) -> None:
    body = f"code={code.text.replace(' ', '')}&x=".encode() + b"1" * 5_000
    response = other_device(app).post("/pair", content=body, follow_redirects=False)
    assert response.status_code == 403


def test_the_code_is_not_accepted_in_the_address(app: FastAPI, code: PairingCode) -> None:
    digits = code.text.replace(" ", "")
    for name in ("code", "key"):
        response = other_device(app).get("/pair", params={name: digits}, follow_redirects=False)
        assert response.status_code == 403


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "https://evil.example"},
        {"Origin": "null"},
        {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"},
        {"Host": "evil.example"},
    ],
)
def test_another_website_can_neither_pair_nor_use_up_the_attempts(
    app: FastAPI, code: PairingCode, headers: dict[str, str]
) -> None:
    for typed in [code.text, *wrong_codes(code, 6)]:
        response = other_device(app).post(
            "/pair", data={"code": typed}, headers=headers, follow_redirects=False
        )
        assert response.status_code == 403
        assert "set-cookie" not in response.headers
    assert type_code(other_device(app), code.text).status_code == 303


def test_the_pairing_page_cannot_be_framed(app: FastAPI) -> None:
    assert other_device(app).get("/").headers["x-frame-options"] == "DENY"


def test_an_icon_saved_from_the_pairing_address_opens_the_app_once_paired(
    app: FastAPI, code: PairingCode
) -> None:
    """After a wrong code the page's address is /pair, and an icon may keep that one."""
    icon = other_device(app)
    type_code(icon, code.text)

    response = icon.get("/pair", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/"


# --- The Mac's own browser


@pytest.mark.parametrize("address", ["127.0.0.1", MAC_IP, "10.0.0.7"])
def test_the_mac_needs_no_pairing_at_any_of_its_addresses(app: FastAPI, address: str) -> None:
    mac = mac_client(app, address)
    assert mac.get("/api/books").status_code == 200
    assert 'id="library"' in mac.get("/").text


def test_without_phone_mode_only_the_mac_is_served(config: Config) -> None:
    secret = Pairing(config.data_dir).secret()
    app = create_app(config, provider=FakeProvider())
    with mac_client(app) as mac:
        assert mac.get("/api/books").status_code == 200
        device = other_device(app, MAC_IP)
        assert device.get("/pair", params={"key": secret}).status_code == 403
        assert device.get("/api/books").status_code == 403


def test_routes_can_tell_the_phone_from_the_mac(app: FastAPI, secret: str) -> None:
    def who(request: Request) -> bool:
        return is_from_phone(request)

    app.router.routes.insert(0, APIRoute("/api/who", who))
    phone = other_device(app)
    pair(phone, secret)

    assert phone.get("/api/who").json() is True
    assert mac_client(app).get("/api/who").json() is False
    assert mac_client(app, MAC_IP).get("/api/who").json() is False


# --- Other websites


@pytest.mark.parametrize(
    "host",
    ["evil.example", "evil.example:8000", f"{MAC_NAME}.evil.example", "127.0.0.1.evil.example",
     "192.168.1.99:8000", "127.0.0.1:8000@evil.example", ""],
)
def test_an_unknown_host_is_refused_even_from_the_mac(app: FastAPI, host: str) -> None:
    response = mac_client(app).get("/api/books", headers={"Host": host})
    assert response.status_code == 403


def test_an_unknown_host_is_refused_without_phone_mode(client: TestClient) -> None:
    assert client.get("/", headers={"Host": "evil.example"}).status_code == 403
    assert client.get("/", headers={"Host": MAC_NAME}).status_code == 403
    assert client.get("/", headers={"Host": APP_NAME}).status_code == 403
    assert client.get("/", headers={"Host": "localhost:8000"}).status_code == 200


def test_an_unknown_host_is_refused_for_a_paired_phone(app: FastAPI, secret: str) -> None:
    phone = other_device(app)
    pair(phone, secret)
    assert phone.get("/api/books", headers={"Host": "evil.example"}).status_code == 403
    assert phone.get("/api/books", headers={"Host": MAC_NAME.upper() + ".:8000"}).status_code == 200


@pytest.mark.parametrize("name", [APP_NAME, MAC_NAME])
def test_a_phone_can_use_the_apps_name_and_the_macs_own(
    app: FastAPI, secret: str, name: str
) -> None:
    phone = other_device(app, name)
    pair(phone, secret)
    assert phone.get("/api/books").status_code == 200


@pytest.mark.parametrize("address", ["127.0.0.1", MAC_IP])
@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "https://evil.example"},
        {"Origin": "null"},
        {"Origin": "http://127.0.0.1:3000"},
        {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "no-cors", "Sec-Fetch-Dest": "image"},
        {"Sec-Fetch-Site": "same-site", "Sec-Fetch-Mode": "cors", "Sec-Fetch-Dest": "empty"},
        {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "iframe"},
    ],
)
def test_another_website_cannot_use_the_mac_browsers_access(
    app: FastAPI, address: str, headers: dict[str, str]
) -> None:
    mac = mac_client(app, address)
    upload = {"file": ("planted.pdf", text_pdf(["text"]), "application/pdf")}

    assert mac.post("/api/books", files=upload, headers=headers).status_code == 403
    assert mac.get("/api/books", headers=headers).status_code == 403
    assert mac.get("/api/books").json() == []


def test_a_link_on_another_website_still_opens_the_app(app: FastAPI) -> None:
    headers = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate",
               "Sec-Fetch-Dest": "document"}
    mac = mac_client(app)
    assert mac.get("/", headers=headers).status_code == 200
    assert mac.post("/api/books", headers=headers).status_code == 403


def test_the_apps_own_requests_are_allowed(app: FastAPI) -> None:
    upload = {"file": ("mine.pdf", text_pdf(["text"]), "application/pdf")}
    headers = {"Origin": "http://127.0.0.1:8000", "Sec-Fetch-Site": "same-origin"}
    assert mac_client(app).post("/api/books", files=upload, headers=headers).status_code == 201


def test_pages_cannot_be_framed_or_embedded_by_another_website(app: FastAPI) -> None:
    headers = mac_client(app, MAC_IP).get("/").headers
    assert headers["x-frame-options"] == "DENY"
    assert headers["cross-origin-resource-policy"] == "same-origin"
