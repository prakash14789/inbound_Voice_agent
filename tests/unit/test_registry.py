import pytest

from adapters.llm.fake import FakeLLM
from adapters.registry import (
    create_llm,
    create_stt,
    create_transport,
    create_tts,
    create_turn_detector,
)
from adapters.stt.fake import FakeSTT
from adapters.transport.file_replay import FileReplayTransport
from adapters.tts.fake import FakeTTS
from adapters.turn.fake import FakeTurnDetector
from core.config import load_config


def test_load_dev_config_and_create_fake_adapters() -> None:
    cfg = load_config("config/agent.dev.yaml")

    assert isinstance(create_stt(cfg), FakeSTT)
    assert isinstance(create_tts(cfg), FakeTTS)
    assert isinstance(create_llm(cfg), FakeLLM)
    assert isinstance(create_turn_detector(cfg), FakeTurnDetector)
    assert isinstance(create_transport(cfg), FileReplayTransport)


def test_unknown_provider_raises_clear_error() -> None:
    cfg = load_config("config/agent.dev.yaml")
    cfg.stt.provider = "nonexistent_provider"

    with pytest.raises(KeyError, match="Unknown STT provider: 'nonexistent_provider'"):
        create_stt(cfg)
