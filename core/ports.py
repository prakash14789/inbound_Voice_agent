from collections.abc import AsyncIterator
from typing import Protocol

from core.models import AudioChunk, LanguageCode, Transcript, TurnEvent, VoiceProfile


class STT(Protocol):
    """Speech-to-text adapter interface."""

    version: str

    async def open(self, call_id: str, vocab: list[str], lang_hint: LanguageCode | None) -> None: ...
    async def send_audio(self, pcm: bytes) -> None: ...
    async def end_audio(self) -> None: ...
    def results(self) -> AsyncIterator[Transcript]: ...
    async def close(self) -> None: ...


class TTS(Protocol):
    """Text-to-speech adapter interface."""

    version: str

    async def open(self, call_id: str, voice_profile: VoiceProfile) -> None: ...
    async def speak(self, turn_id: str, text: str) -> AsyncIterator[AudioChunk]: ...
    async def cancel(self, turn_id: str) -> None: ...
    async def close(self) -> None: ...


class LLM(Protocol):
    """Large language model adapter interface."""

    version: str

    async def reply(
        self,
        turn_id: str,
        system: str,
        facts: dict,
        history: list[dict],
    ) -> AsyncIterator[str]: ...
    async def cancel(self, turn_id: str) -> None: ...


class TurnDetector(Protocol):
    """Turn and barge-in detector interface."""

    version: str

    def on_partial(self, t: Transcript, agent_speaking: bool) -> TurnEvent: ...
