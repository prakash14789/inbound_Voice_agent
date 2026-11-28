import asyncio
import wave
from collections.abc import AsyncIterator
from pathlib import Path


class FileReplayTransport:
    """Transport adapter that replays a WAV file or generates PCM16 silence."""

    version: str = "file-replay-v1"

    def __init__(
        self,
        wav_path: str | Path | None = None,
        sample_rate: int = 8000,
        silence_ms: int = 200,
        chunk_ms: int = 20,
    ) -> None:
        self._wav_path = Path(wav_path) if wav_path is not None else None
        self._sample_rate = sample_rate
        self._silence_ms = silence_ms
        self._chunk_ms = chunk_ms
        self.sent_audio: list[bytes] = []

    async def receive_audio(self) -> AsyncIterator[bytes]:
        if self._wav_path is not None and self._wav_path.exists():
            with wave.open(str(self._wav_path), "rb") as wf:
                frames_per_chunk = max(1, int(wf.getframerate() * (self._chunk_ms / 1000.0)))
                while True:
                    data = wf.readframes(frames_per_chunk)
                    if not data:
                        break
                    await asyncio.sleep(0)
                    yield data
            return

        bytes_per_sample = 2  # PCM16
        total_samples = max(1, int(self._sample_rate * (self._silence_ms / 1000.0)))
        chunk_samples = max(1, int(self._sample_rate * (self._chunk_ms / 1000.0)))
        for offset in range(0, total_samples, chunk_samples):
            count = min(chunk_samples, total_samples - offset)
            await asyncio.sleep(0)
            yield b"\x00" * (count * bytes_per_sample)

    async def send_audio(self, pcm: bytes) -> None:
        self.sent_audio.append(pcm)
