"""HTTP routes for artifacts: passages and screenshots the reader picked from the
book to ask about.

An artifact is pending in its chat's input until a message is sent; it then belongs
to that message and can no longer be deleted.
"""

from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import (
    BaseModel,
    Field,
    StringConstraints,
    TypeAdapter,
    ValidationError,
    model_validator,
)
from starlette.datastructures import UploadFile

from read_with_me import screenshots
from read_with_me.screenshots import InvalidScreenshotError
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
    # None for a chat_text artifact: it is quoted from the chat, not a page.
    page: int | None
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
    """A passage from the book (kind text, with its page) or quoted from the chat
    (kind chat_text, with no page)."""

    kind: Literal["text", "chat_text"] = "text"
    text: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_ARTIFACT_TEXT_LENGTH),
    ]
    page: Annotated[int, Field(ge=1)] | None = None

    @model_validator(mode="after")
    def _page_matches_kind(self) -> "TextArtifactIn":
        if self.kind == "text" and self.page is None:
            raise ValueError("Give the page the passage is from.")
        if self.kind == "chat_text" and self.page is not None:
            raise ValueError("A passage quoted from the chat has no page.")
        return self


_PAGE = TypeAdapter(Annotated[int, Field(ge=1)])


def _storage(request: Request) -> Storage:
    storage: Storage = request.app.state.storage
    return storage


def _books_dir(request: Request) -> Path:
    books_dir: Path = request.app.state.books_dir
    return books_dir


def _chat_not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "Chat not found.")


def _unprocessable(detail: Any) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail)


@router.post("/chats/{chat_id}/artifacts", status_code=status.HTTP_201_CREATED)
async def create_artifact(request: Request, chat_id: int) -> ArtifactOut:
    """A text artifact as JSON ({text, page}, or {kind: "chat_text", text}), or a screenshot as multipart form data
    (image: a PNG file, page)."""
    content_type = request.headers.get("content-type", "")
    try:
        if content_type.startswith("multipart/form-data"):
            created = await _create_screenshot(request, chat_id)
        else:
            try:
                text = TextArtifactIn.model_validate_json(await request.body())
            except ValidationError as error:
                raise _unprocessable(
                    error.errors(include_url=False, include_context=False)
                ) from None
            storage = _storage(request)
            if text.page is None:
                created = await run_in_threadpool(
                    storage.add_chat_text_artifact, chat_id, text.text
                )
            else:
                created = await run_in_threadpool(
                    storage.add_text_artifact, chat_id, text.text, text.page
                )
    except (PageOutOfRangeError, InvalidScreenshotError) as error:
        raise _unprocessable(str(error)) from None
    if created is None:
        raise _chat_not_found()
    return ArtifactOut.of(created)


async def _create_screenshot(request: Request, chat_id: int) -> Artifact | None:
    async with request.form(max_files=1, max_fields=1) as form:
        image = form.get("image")
        if not isinstance(image, UploadFile):
            raise _unprocessable("Attach the screenshot as a PNG file named image.")
        try:
            page = _PAGE.validate_python(form.get("page"), strict=False)
        except ValidationError:
            raise _unprocessable("Give the page the screenshot was taken from.") from None
        # One byte past the limit is enough to know the image is too large.
        data = await image.read(screenshots.MAX_SCREENSHOT_BYTES + 1)
    return await run_in_threadpool(
        screenshots.add_screenshot, _storage(request), _books_dir(request), chat_id, data, page
    )


@router.get("/artifacts/{artifact_id}/image")
def get_artifact_image(request: Request, artifact_id: int) -> FileResponse:
    """A screenshot artifact's PNG. Ids are never reused, so it never changes."""
    image = _storage(request).get_artifact_image(artifact_id)
    path = None if image is None else screenshots.screenshot_path(_books_dir(request), image)
    if path is None or not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Screenshot not found.")
    return FileResponse(
        path,
        media_type=screenshots.PNG_MEDIA_TYPE,
        headers={"Cache-Control": "private, max-age=31536000, immutable"},
    )


@router.get("/chats/{chat_id}/artifacts")
def list_artifacts(request: Request, chat_id: int, pending: bool = False) -> list[ArtifactOut]:
    artifacts = _storage(request).list_artifacts(chat_id, pending_only=pending)
    if artifacts is None:
        raise _chat_not_found()
    return [ArtifactOut.of(artifact) for artifact in artifacts]


@router.delete("/artifacts/{artifact_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_artifact(request: Request, artifact_id: int) -> None:
    """Removes a pending artifact; one already sent is refused with 409."""
    match screenshots.delete_pending(_storage(request), _books_dir(request), artifact_id):
        case ArtifactDeletion.NOT_FOUND:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Artifact not found.")
        case ArtifactDeletion.SENT:
            raise HTTPException(
                status.HTTP_409_CONFLICT, "This was already sent and is part of the chat now."
            )
        case ArtifactDeletion.DELETED:
            pass
