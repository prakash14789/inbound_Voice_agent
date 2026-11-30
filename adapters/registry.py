from adapters.llm.fake import FakeLLM
from adapters.stt.fake import FakeSTT
from adapters.stt.sarvam import SarvamSTT
from adapters.transport.file_replay import FileReplayTransport
from adapters.tts.fake import FakeTTS
from adapters.turn.fake import FakeTurnDetector
from core.config import AgentConfig
from core.ports import LLM, STT, TTS, TurnDetector

STT_ADAPTERS: dict[str, type] = {
    "fake_stt": FakeSTT,
    "sarvam_saaras": SarvamSTT,
}

TTS_ADAPTERS: dict[str, type] = {
    "fake_tts": FakeTTS,
}

LLM_ADAPTERS: dict[str, type] = {
    "fake_llm": FakeLLM,
}

TURN_ADAPTERS: dict[str, type] = {
    "fake_turn": FakeTurnDetector,
}

TRANSPORT_ADAPTERS: dict[str, type] = {
    "file_replay": FileReplayTransport,
}


def _lookup(registry: dict[str, type], name: str, kind: str) -> type:
    if name not in registry:
        raise KeyError(f"Unknown {kind} provider: {name!r}")
    return registry[name]


def create_stt(config: AgentConfig) -> STT:
    cls = _lookup(STT_ADAPTERS, config.stt.provider, "STT")
    if cls is SarvamSTT:
        return cls(config=config)
    return cls()


def create_tts(config: AgentConfig) -> TTS:
    cls = _lookup(TTS_ADAPTERS, config.tts.provider, "TTS")
    return cls()


def create_llm(config: AgentConfig) -> LLM:
    cls = _lookup(LLM_ADAPTERS, config.llm.provider, "LLM")
    return cls()


def create_turn_detector(config: AgentConfig) -> TurnDetector:
    cls = _lookup(TURN_ADAPTERS, config.turn.detector, "TurnDetector")
    return cls()


def create_transport(config: AgentConfig) -> FileReplayTransport:
    cls = _lookup(TRANSPORT_ADAPTERS, config.transport.provider, "Transport")
    return cls()
