"""HTTP routes for the one reply that may be in progress across the app."""

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel

from read_with_me.chat_service import ChatService

router = APIRouter(prefix="/api")


def _service(request: Request) -> ChatService:
    service: ChatService = request.app.state.chat_service
    return service


class StatusOut(BaseModel):
    replying: bool
    chat_id: int | None


@router.get("/status")
def get_status(request: Request) -> StatusOut:
    """Whether a reply is in progress, and in which chat: every tab polls this to
    disable Send while one streams."""
    chat_id = _service(request).replying_chat_id
    return StatusOut(replying=chat_id is not None, chat_id=chat_id)


class StopIn(BaseModel):
    # The chat the reader means to stop: a stale page must not stop another chat's reply.
    chat_id: int | None = None


@router.post("/replies/stop", status_code=status.HTTP_204_NO_CONTENT)
async def stop_reply(request: Request, stop: StopIn | None = None) -> None:
    """Stops the reply in progress, keeping its partial text; a no-op when there is none.
    Returns once the stopped reply is saved; 409 if the reply is another chat's."""
    if not await _service(request).stop(stop.chat_id if stop else None):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "That reply has ended; another chat is replying now."
        )
