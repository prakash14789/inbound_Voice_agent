from dataclasses import dataclass
from enum import Enum
from typing import Literal

LanguageCode = Literal["en", "hi", "hinglish", "te"]


class TurnEvent(str, Enum):
    """Turn-detection classification for incoming caller audio/transcripts."""

    NOISE = "NOISE"
    BACKCHANNEL = "BACKCHANNEL"
    REAL_INTERRUPTION = "REAL_INTERRUPTION"
    END_OF_TURN = "END_OF_TURN"
    KEEP_WAITING = "KEEP_WAITING"


@dataclass
class Transcript:
    """Normalized STT output."""

    text: str
    is_final: bool
    confidence: float | None
    language: LanguageCode | None
    words: list[dict]


@dataclass
class AudioChunk:
    """Normalized PCM16 audio chunk at the call's sample rate."""

    pcm: bytes
    sample_rate: int
    word_marks: list[dict] | None


@dataclass(frozen=True)
class VoiceProfile:
    """Immutable voice configuration pinned for the duration of a call."""

    provider: str
    model: str
    speaker_id: str
    language: LanguageCode
    sample_rate: int
    pace: float
    pitch: float
    loudness: float
