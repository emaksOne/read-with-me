"""Announces a `.local` name for this Mac on the home network (multicast DNS).

The name is registered with macOS's own name service over a connection this process owns, so
macOS withdraws it when the process ends, however that happens. Nothing has to be cleaned up.
"""

import ctypes
import logging
import select
import socket
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager

# How soon a new IP address is noticed, and how often a refused name is tried again.
CHECK_EVERY = 5.0
# macOS first asks the network for about a second whether the name is free.
FIRST_ANSWER_WITHIN = 5.0

NO_NETWORK = "the Mac isn't connected to a network"
NAME_TAKEN = "another device on this network uses it"
NO_ANSWER = "macOS's name service doesn't answer"

# From <dns_sd.h>, part of macOS's libSystem.
_FLAG_UNIQUE = 0x20
_ANY_INTERFACE = 0
_TYPE_A = 1
_CLASS_IN = 1
_NAME_CONFLICT = -65548

_RegisterRecordReply = ctypes.CFUNCTYPE(
    None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int32, ctypes.c_void_p
)

log = logging.getLogger(__name__)


def announce(name: str, find_address: Callable[[], str | None]) -> str | None:
    """Makes the name lead to this Mac's current address until the process ends. Returns why
    it doesn't yet, or None once it does. A name that fails is tried again in the background."""
    first_outcome: list[str | None] = []
    known = threading.Event()

    def report(outcome: str | None) -> None:
        if not known.is_set():
            first_outcome.append(outcome)
            known.set()

    threading.Thread(
        target=_keep_announcing, args=(name, find_address, report), daemon=True
    ).start()
    return first_outcome[0] if known.wait(FIRST_ANSWER_WITHIN) else NO_ANSWER


def _keep_announcing(
    name: str, find_address: Callable[[], str | None], report: Callable[[str | None], None]
) -> None:
    announced = False

    def on_announced() -> None:
        nonlocal announced
        announced = True
        report(None)

    while True:
        address = find_address()
        if address is None:
            report(NO_NETWORK)
        else:
            problem = _announce_while_current(name, address, find_address, on_announced)
            if problem is None:
                continue  # The address changed: announce the new one at once.
            report(problem)
            if announced:
                log.warning(
                    "Phones can't find this Mac at %s any more: %s. Use the link with the "
                    "Mac's IP address.",
                    name,
                    problem,
                )
                announced = False
        time.sleep(CHECK_EVERY)


def _announce_while_current(
    name: str,
    address: str,
    find_address: Callable[[], str | None],
    on_announced: Callable[[], None],
) -> str | None:
    """Returns why the announcement ended, or None when the Mac has a new address."""
    answers: list[int] = []
    # Kept in a variable: macOS calls it for as long as the connection is open.
    reply = _RegisterRecordReply(lambda _ref, _record, _flags, error, _context: answers.append(error))
    with _connection() as (dnssd, connection):
        if connection is None:
            return NO_ANSWER
        error = dnssd.DNSServiceRegisterRecord(
            connection,
            ctypes.byref(ctypes.c_void_p()),
            ctypes.c_uint32(_FLAG_UNIQUE),
            ctypes.c_uint32(_ANY_INTERFACE),
            name.encode("ascii"),
            ctypes.c_uint16(_TYPE_A),
            ctypes.c_uint16(_CLASS_IN),
            ctypes.c_uint16(4),
            socket.inet_aton(address),
            ctypes.c_uint32(0),
            reply,
            None,
        )
        if error:
            return _explain(error)
        answer_ready = select.poll()
        answer_ready.register(dnssd.DNSServiceRefSockFD(connection), select.POLLIN)
        # Kept while the network is away: that may be brief, and nobody can look it up then.
        while find_address() in (address, None):
            if not answer_ready.poll(CHECK_EVERY * 1000):
                continue
            if dnssd.DNSServiceProcessResult(connection):
                return NO_ANSWER
            while answers:
                if error := answers.pop(0):
                    return _explain(error)
                on_announced()
    return None


@contextmanager
def _connection() -> Iterator[tuple[ctypes.CDLL, ctypes.c_void_p | None]]:
    """macOS's name service, and a connection to it if it is running."""
    dnssd = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
    connection = ctypes.c_void_p()
    if dnssd.DNSServiceCreateConnection(ctypes.byref(connection)):
        yield dnssd, None
        return
    try:
        yield dnssd, connection
    finally:
        dnssd.DNSServiceRefDeallocate(connection)


def _explain(error: int) -> str:
    return NAME_TAKEN if error == _NAME_CONFLICT else f"macOS refused it (error {error})"
