"""HTTP route for the phone: it says that the reader is there, and learns how long the
Mac will stay awake."""

from datetime import UTC, datetime

from fastapi import APIRouter, Request
from pydantic import BaseModel

from read_with_me.access_gate import is_from_phone
from read_with_me.keep_awake import KeepAwake

router = APIRouter(prefix="/api/phone")


class HeartbeatOut(BaseModel):
    # False for the Mac's own browser, which has no more to send: it doesn't count.
    phone: bool
    # Until the hard limit, after which the Mac may sleep whatever the reader does.
    seconds_left: float | None = None
    awake_until: datetime | None = None


# Async, so it runs on the event loop, as KeepAwake requires.
@router.post("/heartbeat")
async def heartbeat(request: Request) -> HeartbeatOut:
    """Sent by every open page while it is visible; only a phone's keeps the Mac awake."""
    keep_awake: KeepAwake | None = request.app.state.keep_awake
    if keep_awake is None or not is_from_phone(request):
        return HeartbeatOut(phone=False)
    seconds_left = keep_awake.phone_is_in_use()
    return HeartbeatOut(
        phone=True,
        seconds_left=seconds_left,
        awake_until=datetime.fromtimestamp(keep_awake.limit, UTC),
    )
