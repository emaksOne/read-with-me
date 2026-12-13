"""A test-only ChatProvider: records requests and replays scripted events."""

import asyncio
from collections.abc import AsyncGenerator
from dataclasses import dataclass

from read_with_me.provider import ChatRequest, Done, ProviderEvent, TextDelta


@dataclass(frozen=True)
class Pause:
    """Not a provider event: the fake waits this long before the next event."""

    seconds: float


# An exception step is raised, as a crashing provider would.
ScriptStep = ProviderEvent | Pause | Exception

DEFAULT_REPLY: tuple[ScriptStep, ...] = (TextDelta("OK."), Done())


class FakeProvider:
    def __init__(self) -> None:
        self.requests: list[ChatRequest] = []
        self._scripts: list[tuple[ScriptStep, ...]] = []

    def will_reply(self, *steps: ScriptStep) -> None:
        """Queues the events for the next request; unscripted requests get DEFAULT_REPLY."""
        self._scripts.append(steps)

    @property
    def last_request(self) -> ChatRequest:
        assert self.requests, "the provider was never called"
        return self.requests[-1]

    async def stream(self, request: ChatRequest) -> AsyncGenerator[ProviderEvent]:
        self.requests.append(request)
        steps = self._scripts.pop(0) if self._scripts else DEFAULT_REPLY
        for step in steps:
            if isinstance(step, Pause):
                await asyncio.sleep(step.seconds)
            elif isinstance(step, Exception):
                raise step
            else:
                yield step
