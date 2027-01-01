"""The one gate in front of every route: the Mac itself and paired phones pass, nobody else."""

import ipaddress
import re
from typing import Literal
from urllib.parse import parse_qs

from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import HTTPConnection
from starlette.responses import HTMLResponse, RedirectResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from read_with_me.pairing import CODE_DIGITS, Pairing, PairingCode
from read_with_me.phone_network import APP_NAME, PAIRING_KEY, PAIRING_PATH, PhoneNetwork

Device = Literal["mac", "phone"]

COOKIE_NAME = "read_with_me_phone"
# Browsers cap a cookie's life at about 400 days. Every use starts the count again.
COOKIE_MAX_AGE = 400 * 24 * 60 * 60

_DEVICE_KEY = "read_with_me.device"
_HOST = re.compile(r"([a-z0-9.-]+)(?::\d+)?")
_POLICY_VIOLATION = 1008
# The form sends a few digits. A stranger can send anything.
_MAX_FORM_BYTES = 1024


def is_from_phone(connection: HTTPConnection) -> bool:
    """Whether a request that passed the gate came from a paired phone, not from the Mac."""
    return connection.scope.get(_DEVICE_KEY) == "phone"


class AccessGate:
    """Plain ASGI rather than BaseHTTPMiddleware: it sees every kind of connection, and
    replies stream through it untouched."""

    def __init__(
        self,
        app: ASGIApp,
        pairing: Pairing,
        phone: PhoneNetwork | None,
        code: PairingCode | None = None,
    ) -> None:
        self._app = app
        self._pairing = pairing
        self._phone = phone
        self._code = code

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self._app(scope, receive, send)
        elif scope["type"] == "http":
            admitted = await self._admit(scope, receive)
            if isinstance(admitted, Response):
                await admitted(scope, receive, send)
            else:
                scope[_DEVICE_KEY] = admitted
                await self._app(scope, receive, self._protecting(scope, send, admitted))
        elif scope["type"] == "websocket":
            admitted = await self._admit(scope, receive)
            if isinstance(admitted, Response):
                await send({"type": "websocket.close", "code": _POLICY_VIOLATION})
            else:
                scope[_DEVICE_KEY] = admitted
                await self._app(scope, receive, send)
        # Any other kind of connection is not passed on.

    async def _admit(self, scope: Scope, receive: Receive) -> Device | Response:
        """The device that may go on to the app, or the response to give instead."""
        headers = Headers(scope=scope)
        if not self._knows_host(scope, headers):
            return _page("Wrong address", "Read With Me doesn't answer at this address.")
        if _is_from_another_website(scope, headers):
            return _page("Not allowed", "Another website can't use Read With Me.")
        if self._phone and scope["type"] == "http" and scope["path"] == PAIRING_PATH:
            if scope["method"] == "GET":
                return self._pair_by_link(scope)
            if scope["method"] == "POST" and self._code:
                return await self._pair_by_code(self._code, receive)
        return self._known_device(scope) or self._pairing_page()

    def _known_device(self, scope: Scope) -> Device | None:
        if _is_from_this_mac(scope):
            return "mac"
        if self._phone and self._is_paired(scope):
            return "phone"
        return None

    def _knows_host(self, scope: Scope, headers: Headers) -> bool:
        """Whether the Host is a name or address of this Mac. A website that points its own
        name at the Mac (DNS rebinding) arrives from loopback, but with that name."""
        values = headers.getlist("host")
        match = _HOST.fullmatch(values[0].lower()) if len(values) == 1 else None
        if match is None:
            return False
        host = match[1].removesuffix(".")
        if host == "localhost" or _is_loopback(host):
            return True
        if self._phone is None:
            return False
        # The address the connection really reached, so a new IP address needs no restart.
        if _is_ip(host):
            return host == _server_host(scope)
        return host in (APP_NAME, self._phone.local_name)

    def _pair_by_link(self, scope: Scope) -> Response:
        key = HTTPConnection(scope).query_params.get(PAIRING_KEY, "")
        if self._pairing.accepts(key):
            return _open_app(key)
        # A page reloaded, or saved to the Home Screen, after a wrong code has this address.
        if self._known_device(scope):
            return _open_app()
        return self._pairing_page()

    async def _pair_by_code(self, code: PairingCode, receive: Receive) -> Response:
        form = await _read_form(receive)
        typed = form.get("code", [])
        secret = code.exchange(typed[0]) if len(typed) == 1 else None
        if secret is None:
            return self._pairing_page(wrong_code=True)
        return _open_app(secret)

    def _pairing_page(self, wrong_code: bool = False) -> Response:
        return _page(
            "Scan the QR code on your Mac",
            "This device isn't paired with Read With Me. On your Mac, run "
            "<code>uv run read-with-me --phone</code> and scan the code it shows.",
            _code_form(self._code, wrong_code) if self._phone and self._code else "",
        )

    def _is_paired(self, scope: Scope) -> bool:
        return self._pairing.accepts(HTTPConnection(scope).cookies.get(COOKIE_NAME, ""))

    def _protecting(self, scope: Scope, send: Send, device: Device) -> Send:
        async def send_protected(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                # For addresses where browsers leave out Sec-Fetch-*: plain HTTP on the network.
                headers["X-Frame-Options"] = "DENY"
                headers["Cross-Origin-Resource-Policy"] = "same-origin"
                if device == "phone":
                    renewal = Response()
                    _set_cookie(renewal, HTTPConnection(scope).cookies[COOKIE_NAME])
                    headers.append("Set-Cookie", renewal.headers["set-cookie"])
            await send(message)

        return send_protected


def _is_from_this_mac(scope: Scope) -> bool:
    """Decided by the connection's addresses alone: headers can be forged. A Mac opening its
    own network address connects from that same address, which no other device can do."""
    client = scope.get("client")
    if not client or not _is_ip(client[0]):
        return False
    return _is_loopback(client[0]) or client[0] == _server_host(scope)


def _is_from_another_website(scope: Scope, headers: Headers) -> bool:
    """Whether a page of another site, open in an admitted browser, sent this request."""
    origin = headers.get("origin")
    if origin is not None and origin.lower() != f"http://{headers['host'].lower()}":
        return True
    if headers.get("sec-fetch-site", "none") in ("none", "same-origin"):
        return False
    # Following a link to the app is fine: the other site can't see the page it opens.
    return not (
        scope["type"] == "http"
        and scope["method"] == "GET"
        and headers.get("sec-fetch-mode") == "navigate"
        and headers.get("sec-fetch-dest") == "document"
    )


async def _read_form(receive: Receive) -> dict[str, list[str]]:
    """The fields of a submitted form; none if it is too long or was cut off."""
    body = b""
    more = True
    while more:
        message = await receive()
        if message["type"] != "http.request":
            return {}
        body += message.get("body", b"")
        if len(body) > _MAX_FORM_BYTES:
            return {}
        more = message.get("more_body", False)
    return parse_qs(body.decode("ascii", "replace"))


def _server_host(scope: Scope) -> str | None:
    server = scope.get("server")
    return server[0] if server else None


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def _is_loopback(host: str) -> bool:
    return _is_ip(host) and ipaddress.ip_address(host).is_loopback


def _set_cookie(response: Response, secret: str) -> None:
    # Not Secure: the app speaks plain HTTP, where the browser would drop such a cookie.
    response.set_cookie(
        COOKIE_NAME, secret, max_age=COOKIE_MAX_AGE, path="/", httponly=True, samesite="strict"
    )


def _open_app(secret: str | None = None) -> Response:
    """Goes to the app's own address; with the secret, as a device paired from now on."""
    response = RedirectResponse("/", status_code=303)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    if secret is not None:
        _set_cookie(response, secret)
    return response


_NEW_CODE = (
    "For a new code, press Ctrl+C in the app's terminal on your Mac and start phone mode again."
)


def _code_form(code: PairingCode, wrong_code: bool) -> str:
    """The field for the code, or why it can't be used any more."""
    if code.outdated:
        return f'<p role="alert">The pairing was reset, so the old codes no longer work. {_NEW_CODE}</p>'
    if code.attempts_left == 0:
        return (
            '<p role="alert"><strong>Too many wrong codes.</strong> Typing a code is switched off '
            f"for every device. {_NEW_CODE} Paired devices keep working, and so does scanning the "
            "QR code.</p>"
        )
    error = described_by = ""
    if wrong_code:
        tries = "1 try" if code.attempts_left == 1 else f"{code.attempts_left} tries"
        error = (
            f'<p id="error" role="alert">That isn\'t the code. Check the {CODE_DIGITS} digits on '
            f"your Mac. {tries} left.</p>"
        )
        described_by = ' aria-invalid="true" aria-describedby="error"'
    return f"""<form method="post" action="{PAIRING_PATH}">
    <label for="code">Opened from the Home Screen? Type the {CODE_DIGITS}-digit code shown below the QR code.</label>
    {error}
    <div class="row">
      <input id="code" name="code" inputmode="numeric" autocomplete="off" required{described_by}>
      <button>Pair</button>
    </div>
  </form>"""


def _page(title: str, text: str, more: str = "") -> Response:
    return HTMLResponse(
        f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="mobile-web-app-capable" content="yes">
  <meta name="apple-mobile-web-app-capable" content="yes">
  <meta name="apple-mobile-web-app-title" content="Read With Me">
  <title>Read With Me</title>
  <style>
    :root {{ color-scheme: light dark; --error: light-dark(#c4291c, #ff6b5e); }}
    * {{ box-sizing: border-box; }}
    body {{ font: 1.1rem/1.5 system-ui, sans-serif; max-width: 34rem; margin: min(8vh, 5rem) auto 2rem; padding: 0 1.5rem; }}
    h1 {{ line-height: 1.2; }}
    code {{ white-space: nowrap; }}
    form {{ margin-top: 2rem; }}
    .row {{ display: flex; gap: .75rem; margin-top: .75rem; }}
    /* At 16px or more, Safari doesn't zoom in when the field gets the focus. */
    input, button {{ font: inherit; min-height: 48px; border-radius: 10px; }}
    input {{ flex: 1; min-width: 0; font-size: 1.4rem; letter-spacing: .15em; padding: 0 .75rem; border: 1px solid GrayText; }}
    button {{ padding: 0 1.5rem; border: 0; background: #0a66d8; color: #fff; }}
    #error {{ margin: .75rem 0 0; color: var(--error); }}
  </style>
</head>
<body>
  <h1>{title}</h1>
  <p>{text}</p>
  {more}
</body>
</html>
""",
        status_code=403,
        # Not framed: another website could trick the reader into typing the code there.
        headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY"},
    )
