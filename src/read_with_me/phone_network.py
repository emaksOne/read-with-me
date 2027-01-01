"""How a phone finds this Mac on the home network."""

import io
import socket
import subprocess
from dataclasses import dataclass
from urllib.parse import urlencode

import segno

PAIRING_PATH = "/pair"
PAIRING_KEY = "key"


@dataclass(frozen=True)
class PhoneNetwork:
    # The Mac's Bonjour name, lower case: it stays the same when the IP address changes.
    local_name: str
    # None when the Mac isn't connected to a network.
    ip_address: str | None


def find_phone_network() -> PhoneNetwork:
    return PhoneNetwork(local_name=_local_name(), ip_address=_ip_address())


def pairing_instructions(network: PhoneNetwork, port: int, secret: str) -> str:
    """What the terminal shows when phone mode starts."""

    def link(host: str) -> str:
        return f"http://{host}:{port}{PAIRING_PATH}?{urlencode({PAIRING_KEY: secret})}"

    main_link = link(network.local_name)
    lines = [
        "Phone mode: paired phones on this Wi-Fi can use the app.",
        "Scan this code with your iPhone's camera. You only need to do it once.",
        "",
        _qr_code(main_link),
        "",
        f"  {main_link}",
    ]
    if network.ip_address:
        lines += [
            "",
            "If the phone can't open that address, open this link instead. It pairs separately:",
            f"  {link(network.ip_address)}",
        ]
    lines += [
        "",
        "Keep the Mac's lid open and its charger connected: closing the lid puts it to sleep.",
        "The Mac stays awake while you read, for 2 hours at most. It may sleep after",
        "30 minutes without the phone. The screen can be off or locked.",
        "",
        "Anyone with these links can use the app. To disconnect every phone:",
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
