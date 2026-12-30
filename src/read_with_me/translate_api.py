"""HTTP route that translates a passage the reader selected.

One-shot and stateless: a tool-less request to the provider, no chat, no session.
The last results are cached by the frontend.
"""

from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, StringConstraints

from read_with_me import prompt
from read_with_me.ingestion import book_dir
from read_with_me.one_shot import AssistantError, ask_once
from read_with_me.provider import ChatRequest, TextPart
from read_with_me.storage import Storage

router = APIRouter(prefix="/api")

MAX_TEXT_LENGTH = 5_000
MAX_CONTEXT_LENGTH = 1_000


class TranslateIn(BaseModel):
    book_id: int
    text: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_TEXT_LENGTH)
    ]
    context: Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_CONTEXT_LENGTH)] = ""
    target: Literal["uk", "en", "ru"]


class TranslateOut(BaseModel):
    translation: str
    in_context: str | None


@router.post("/translate")
async def translate(request: Request, body: TranslateIn) -> TranslateOut:
    """Translates the selection. 502 with {kind, message, reset_at} when the assistant fails."""
    storage: Storage = request.app.state.storage
    if storage.get_book(body.book_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such book.")
    is_phrase = prompt.is_word_or_phrase(body.text)
    chat_request = ChatRequest(
        system_prompt=prompt.TRANSLATE_SYSTEM_PROMPT,
        user_content=(
            TextPart(
                prompt.translate_request(
                    body.text, body.context if is_phrase else "", body.target, is_phrase
                )
            ),
        ),
        model=request.app.state.default_model,
        working_directory=book_dir(request.app.state.books_dir, body.book_id).resolve(),
        allowed_tools=(),
    )
    try:
        reply = await ask_once(request.app.state.chat_service.provider, chat_request, "translating")
        parsed = prompt.parse_translation(reply)
        if parsed is None:
            raise AssistantError(
                "other", "The translation came back in an unexpected form. Please try again."
            )
    except AssistantError as error:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, error.detail()) from None
    translation, in_context = parsed
    return TranslateOut(translation=translation, in_context=in_context if is_phrase else None)
