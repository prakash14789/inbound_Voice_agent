from pathlib import Path

import yaml
from pydantic import BaseModel

from core.models import LanguageCode


class STTConfig(BaseModel):
    provider: str
    model: str
    mode: str = "codemix"
    vocab_file: str | None = None


class TTSConfig(BaseModel):
    provider: str
    model: str
    speaker_id: str
    language: LanguageCode
    sample_rate: int = 8000
    pace: float = 1.0
    pitch: float = 0.0
    loudness: float = 1.0
    cancel_ms: int = 800


class TurnConfig(BaseModel):
    detector: str
    silence_ms: int = 500
    min_words_to_interrupt: int = 1
    backchannel_list: str | None = None
    resume_after_false_alarm_ms: int = 1500


class LLMConfig(BaseModel):
    provider: str
    model: str
    max_tokens: int = 120
    temperature: float = 0.1


class RetrievalConfig(BaseModel):
    facts_db: str = "memory"
    min_score: float = 0.65


class GuardConfig(BaseModel):
    numeric_check: bool = True
    max_regenerations: int = 1


class TransportConfig(BaseModel):
    provider: str = "file_replay"


class AudioConfig(BaseModel):
    input_sample_rate: int = 8000
    stt_sample_rate: int = 16000
    output_sample_rate: int = 8000
    ring_buffer_ms: int = 400
    chunk_ms: int = 100


class AgentConfig(BaseModel):
    stt: STTConfig
    tts: TTSConfig
    turn: TurnConfig
    llm: LLMConfig
    retrieval: RetrievalConfig
    guard: GuardConfig
    transport: TransportConfig = TransportConfig()
    audio: AudioConfig = AudioConfig()


def load_config(path: str | Path) -> AgentConfig:
    """Load and validate an agent YAML configuration file."""
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return AgentConfig.model_validate(data)
