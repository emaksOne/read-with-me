"""HTTP routes for artifacts: passages the reader picked from the book to ask about.

An artifact is pending in its chat's input until a message is sent; it then belongs
to that message and can no longer be deleted.
"""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field, StringConstraints

from read_with_me.storage import (
    Artifact,
    ArtifactDeletion,
    ArtifactKind,
    PageOutOfRangeError,
    Storage,
)

router = APIRouter(prefix="/api")

MAX_ARTIFACT_TEXT_LENGTH = 20_000


class ArtifactOut(BaseModel):
    id: int
    chat_id: int
    message_id: int | None
    kind: ArtifactKind
    text: str | None
    page: int
    created_at: str

    @classmethod
    def of(cls, artifact: Artifact) -> "ArtifactOut":
        return cls(
            id=artifact.id,
            chat_id=artifact.chat_id,
            message_id=artifact.message_id,
            kind=artifact.kind,
            text=artifact.text,
            page=artifact.page_number,
            created_at=artifact.created_at,
        )


class TextArtifactIn(BaseModel):
    text: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_ARTIFACT_TEXT_LENGTH),
    ]
    page: Annotated[int, Field(ge=1)]


def _storage(request: Request) -> Storage:
    storage: Storage = request.app.state.storage
    return storage


def _chat_not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "Chat not found.")


@router.post("/chats/{chat_id}/artifacts", status_code=status.HTTP_201_CREATED)
def create_artifact(request: Request, chat_id: int, artifact: TextArtifactIn) -> ArtifactOut:
    try:
        created = _storage(request).add_text_artifact(chat_id, artifact.text, artifact.page)
    except PageOutOfRangeError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    if created is None:
        raise _chat_not_found()
    return ArtifactOut.of(created)


@router.get("/chats/{chat_id}/artifacts")
def list_artifacts(request: Request, chat_id: int, pending: bool = False) -> list[ArtifactOut]:
    artifacts = _storage(request).list_artifacts(chat_id, pending_only=pending)
    if artifacts is None:
        raise _chat_not_found()
    return [ArtifactOut.of(artifact) for artifact in artifacts]


@router.delete("/artifacts/{artifact_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_artifact(request: Request, artifact_id: int) -> None:
    """Removes a pending artifact; one already sent is refused with 409."""
    match _storage(request).delete_pending_artifact(artifact_id):
        case ArtifactDeletion.NOT_FOUND:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Artifact not found.")
        case ArtifactDeletion.SENT:
            raise HTTPException(
                status.HTTP_409_CONFLICT, "This was already sent and is part of the chat now."
            )
        case ArtifactDeletion.DELETED:
            pass
