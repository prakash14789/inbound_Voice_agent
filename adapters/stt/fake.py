import asyncio
from collections.abc import AsyncIterator

from core.errors import ProviderTimeout
from core.models import LanguageCode, Transcript


class FakeSTT:
    """Scripted STT adapter for offline tests."""

    version: str = "fake-stt-v1"

    def __init__(
        self,
        transcripts: list[Transcript] | None = None,
        simulate_timeout: bool = False,
        low_confidence: float | None = None,
    ) -> None:
        self._transcripts = transcripts or [
            Transcript(
                text="hello",
                is_final=False,
                confidence=low_confidence if low_confidence is not None else 0.7,
                language="en",
                words=[],
            ),
            Transcript(
                text="hello, what is the offer?",
                is_final=True,
                confidence=low_confidence if low_confidence is not None else 0.95,
                language="en",
                words=[],
            ),
        ]
        self._simulate_timeout = simulate_timeout
        self._low_confidence = low_confidence
        self._opened = False
        self._ended = False

    async def open(self, call_id: str, vocab: list[str], lang_hint: LanguageCode | None) -> None:
        self._opened = True
        self._ended = False

    async def send_audio(self, pcm: bytes) -> None:
        if not self._opened:
            raise RuntimeError("FakeSTT must be opened before sending audio.")
        if self._ended:
            raise RuntimeError("FakeSTT cannot receive audio after end_audio().")

    async def end_audio(self) -> None:
        if not self._opened:
            raise RuntimeError("FakeSTT must be opened before calling end_audio.")
        self._ended = True

    async def results(self) -> AsyncIterator[Transcript]:
        if self._simulate_timeout:
            raise ProviderTimeout("FakeSTT simulated timeout")
        for item in self._transcripts:
            await asyncio.sleep(0)
            if self._low_confidence is not None:
                yield Transcript(
                    text=item.text,
                    is_final=item.is_final,
                    confidence=self._low_confidence,
                    language=item.language,
                    words=item.words,
                )
            else:
                yield item

    async def close(self) -> None:
        self._opened = False
