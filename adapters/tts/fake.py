import asyncio
import math
import struct
from collections.abc import AsyncIterator

from core.models import AudioChunk, VoiceProfile


class FakeTTS:
    """Scripted TTS adapter that synthesizes a PCM16 sine-wave tone."""

    version: str = "fake-tts-v1"

    def __init__(self, freq_hz: float = 440.0, chunk_ms: int = 100) -> None:
        self._freq_hz = freq_hz
        self._chunk_ms = chunk_ms
        self._call_id: str | None = None
        self._voice_profile: VoiceProfile | None = None
        self._cancelled_turns: set[str] = set()

    async def open(self, call_id: str, voice_profile: VoiceProfile) -> None:
        if self._voice_profile is not None and (
            call_id != self._call_id or voice_profile != self._voice_profile
        ):
            raise RuntimeError("VoiceProfile is frozen for the whole call and cannot be changed.")
        self._call_id = call_id
        self._voice_profile = voice_profile

    async def speak(self, turn_id: str, text: str) -> AsyncIterator[AudioChunk]:
        sample_rate = self._voice_profile.sample_rate if self._voice_profile else 8000
        num_samples = max(1, int(sample_rate * (self._chunk_ms / 1000.0)))
        words = [w for w in text.split() if w] or [""]

        for idx, word in enumerate(words):
            if turn_id in self._cancelled_turns:
                return
            samples = [
                int(16000 * math.sin(2.0 * math.pi * self._freq_hz * (n / sample_rate)))
                for n in range(num_samples)
            ]
            pcm = struct.pack(f"<{len(samples)}h", *samples)
            word_marks = [{"word": word, "start_ms": idx * self._chunk_ms, "end_ms": (idx + 1) * self._chunk_ms}]
            await asyncio.sleep(0)
            yield AudioChunk(pcm=pcm, sample_rate=sample_rate, word_marks=word_marks)

    async def cancel(self, turn_id: str) -> None:
        self._cancelled_turns.add(turn_id)

    async def close(self) -> None:
        self._call_id = None
        self._voice_profile = None
