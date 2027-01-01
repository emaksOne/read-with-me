"""How a phone finds this Mac on the home network."""

import io
import socket
import subprocess
from dataclasses import dataclass
from urllib.parse import urlencode

import segno

from read_with_me.name_announcement import announce

# The app's own name rather than the Mac's: macOS doesn't always announce that one.
APP_NAME = "read-with-me.local"
PAIRING_PATH = "/pair"
PAIRING_KEY = "key"


@dataclass(frozen=True)
class PhoneNetwork:
    # The Mac's own Bonjour name, lower case. Still accepted, but no longer given out.
    local_name: str
    # None when the Mac isn't connected to a network.
    ip_address: str | None
    # Why APP_NAME doesn't lead to this Mac, or None when it does.
    name_problem: str | None = None


def join_phone_network() -> PhoneNetwork:
    """Announces the app's name, from now until this process ends."""
    name_problem = announce(APP_NAME, _ip_address)
    return PhoneNetwork(_local_name(), _ip_address(), name_problem)


def pairing_instructions(network: PhoneNetwork, port: int, secret: str, code: str) -> str:
    """What the terminal shows when phone mode starts."""

    def link(host: str) -> str:
        return f"http://{host}:{port}{PAIRING_PATH}?{urlencode({PAIRING_KEY: secret})}"

    # Without an address no link works yet, but the name will once the Mac has a network.
    if network.ip_address and network.name_problem:
        main_link = link(network.ip_address)
    else:
        main_link = link(APP_NAME)
    lines = ["Phone mode: paired phones on this Wi-Fi can use the app."]
    if network.ip_address is None:
        lines += [
            "",
            "The Mac isn't connected to a network. Connect it to your Wi-Fi before you scan.",
            "",
        ]
    elif network.name_problem:
        lines += [
            "",
            f"{APP_NAME} can't be used: {network.name_problem}.",
            "This code has the Mac's IP address instead. If the address changes, restart phone",
            "mode and scan again.",
            "",
        ]
    lines += [
        "Scan this code with your iPhone's camera. You only need to do it once.",
        "",
        _qr_code(main_link),
        "",
        f"  {main_link}",
    ]
    if network.ip_address and not network.name_problem:
        lines += [
            "",
            "If the phone can't open that address, open this link instead. It pairs separately:",
            f"  {link(network.ip_address)}",
        ]
    lines += [
        "",
        "An icon on the Home Screen pairs separately. Open it and type this code, which is new",
        "at every start:",
        f"  {code}",
        "",
        "Keep the Mac's lid open and its charger connected: closing the lid puts it to sleep.",
        "The Mac stays awake while you read, for 2 hours at most. It may sleep after",
        "30 minutes without the phone. The screen can be off or locked.",
        "",
        "Anyone with a link or the code can use the app. To disconnect every phone:",
        "  uv run read-with-me --reset-phone",
        "",
    ]
    return "\n".join(lines)


def _qr_code(link: str) -> str:
    drawing = io.StringIO()
    segno.make(link).terminal(drawing, compact=True)
    # White on black whatever the terminal's theme, so the code is never inverted.
    return "\n".join(
        f"\x1b[97;40m{line}\x1b[0m" for line in drawing.getvalue().rstrip("\n").split("\n")
    )


def _local_name() -> str:
    try:
        name = subprocess.run(
            ["scutil", "--get", "LocalHostName"], capture_output=True, text=True, timeout=5
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        name = ""
    return f"{name or socket.gethostname().split('.')[0]}.local".lower()


def _ip_address() -> str | None:
    """The address on the local network. Aimed at the multicast group Bonjour uses, so a
    VPN's default route doesn't win. Connecting a UDP socket sends nothing."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("224.0.0.251", 5353))
        except OSError:
            return None
        address: str = probe.getsockname()[0]
        return address
