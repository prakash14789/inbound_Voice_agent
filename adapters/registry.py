from adapters.llm.fake import FakeLLM
from adapters.stt.fake import FakeSTT
from adapters.transport.file_replay import FileReplayTransport
from adapters.tts.fake import FakeTTS
from adapters.turn.fake import FakeTurnDetector
from core.config import AgentConfig

STT_ADAPTERS: dict[str, type] = {
    "fake_stt": FakeSTT,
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


def create_stt(config: AgentConfig) -> FakeSTT:
    cls = _lookup(STT_ADAPTERS, config.stt.provider, "STT")
    return cls()


def create_tts(config: AgentConfig) -> FakeTTS:
    cls = _lookup(TTS_ADAPTERS, config.tts.provider, "TTS")
    return cls()


def create_llm(config: AgentConfig) -> FakeLLM:
    cls = _lookup(LLM_ADAPTERS, config.llm.provider, "LLM")
    return cls()


def create_turn_detector(config: AgentConfig) -> FakeTurnDetector:
    cls = _lookup(TURN_ADAPTERS, config.turn.detector, "TurnDetector")
    return cls()


def create_transport(config: AgentConfig) -> FileReplayTransport:
    cls = _lookup(TRANSPORT_ADAPTERS, config.transport.provider, "Transport")
    return cls()
