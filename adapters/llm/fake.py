import asyncio
from collections.abc import AsyncIterator


class FakeLLM:
    """Scripted LLM adapter that streams tokens and supports cancellation."""

    version: str = "fake-llm-v1"

    def __init__(self, responses: list[str] | None = None) -> None:
        self._responses = responses or ["Our current offer is valid this month."]
        self._index = 0
        self._cancelled_turns: set[str] = set()

    async def reply(
        self,
        turn_id: str,
        system: str,
        facts: dict,
        history: list[dict],
    ) -> AsyncIterator[str]:
        text = self._responses[self._index % len(self._responses)]
        self._index += 1
        for word in text.split(" "):
            if turn_id in self._cancelled_turns:
                return
            await asyncio.sleep(0)
            yield word + " "

    async def cancel(self, turn_id: str) -> None:
        self._cancelled_turns.add(turn_id)
