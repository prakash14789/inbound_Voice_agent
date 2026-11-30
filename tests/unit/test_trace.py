import json
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from adapters.llm.fake import FakeLLM
from adapters.stt.fake import FakeSTT
from adapters.transport.file_replay import FileReplayTransport
from adapters.tts.fake import FakeTTS
from adapters.turn.fake import FakeTurnDetector
from core.errors import ProviderDown, ProviderTimeout
from core.models import AudioChunk, Transcript, TurnEvent, VoiceProfile
from core.orchestrator import Orchestrator
from core.session import Session
from core.trace import EXPECTED_LAYERS, TraceWriter
from scripts.show_trace import format_trace_table, read_trace_records


class FailingAfterOneTurnLLM:
    """Test LLM stub that succeeds on turn 1 and fails on turn 2."""

    version: str = "failing-llm-v1"

    def __init__(self) -> None:
        self._calls = 0

    async def reply(
        self,
        turn_id: str,
        system: str,
        facts: dict,
        history: list[dict],
    ) -> AsyncIterator[str]:
        self._calls += 1
        if self._calls >= 2:
            raise ProviderDown("simulated llm outage")
        yield "first reply"

    async def cancel(self, turn_id: str) -> None:
        return None


class FailingTTS:
    """Test TTS stub that raises ProviderTimeout during speak."""

    version: str = "failing-tts-v1"

    async def open(self, call_id: str, voice_profile: VoiceProfile) -> None:
        return None

    async def speak(self, turn_id: str, text: str) -> AsyncIterator[AudioChunk]:
        if False:  # pragma: no cover - keeps method as an async generator
            yield AudioChunk(pcm=b"", sample_rate=8000, word_marks=None)
        raise ProviderTimeout("simulated tts timeout")

    async def cancel(self, turn_id: str) -> None:
        return None

    async def close(self) -> None:
        return None


def _make_profile() -> VoiceProfile:
    return VoiceProfile(
        provider="fake_tts",
        model="fake-tts-v1",
        speaker_id="fake-speaker",
        language="en",
        sample_rate=8000,
        pace=1.0,
        pitch=0.0,
        loudness=1.0,
    )


def test_default_trace_path_uses_logs_traces_jsonl() -> None:
    writer = TraceWriter()
    assert writer.path_for("call-123") == Path("logs/traces/call-123.jsonl")


async def test_trace_records_every_layer_for_every_turn_in_fake_call(tmp_path: Path) -> None:
    transcripts = [
        Transcript(text=f"question {i}", is_final=True, confidence=0.95, language="en", words=[])
        for i in range(1, 6)
    ]
    responses = [f"answer {i}" for i in range(1, 6)]

    tracer = TraceWriter(trace_dir=tmp_path)
    session = Session(call_id="call-trace-ok", voice_profile=_make_profile())
    orchestrator = Orchestrator(
        stt=FakeSTT(transcripts=transcripts),
        turn_detector=FakeTurnDetector(events=[TurnEvent.END_OF_TURN] * 5),
        llm=FakeLLM(responses=responses),
        tts=FakeTTS(),
        tracer=tracer,
    )

    await orchestrator.run_call(session, FileReplayTransport(silence_ms=40).receive_audio())

    trace_path = tmp_path / "call-trace-ok.jsonl"
    assert trace_path.exists()
    records = read_trace_records(trace_path)
    assert len(records) == 5

    for idx, record in enumerate(records, start=1):
        assert record["call_id"] == "call-trace-ok"
        assert record["turn_id"] == f"turn-{idx}"
        assert record["timestamp"]
        assert record["error"] is None
        assert set(record["layers"].keys()) == set(EXPECTED_LAYERS)
        for layer_name in EXPECTED_LAYERS:
            layer = record["layers"][layer_name]
            assert {"input", "output", "provider", "version", "ms", "error"} <= set(layer.keys())
            assert layer["provider"]
            assert layer["version"]
            assert layer["ms"] >= 0
            assert layer["error"] is None

    table = format_trace_table(records)
    assert "turn-1" in table
    assert "turn-5" in table


async def test_trace_records_every_layer_on_stt_failure(tmp_path: Path) -> None:
    tracer = TraceWriter(trace_dir=tmp_path)
    session = Session(call_id="call-stt-fail", voice_profile=_make_profile())
    orchestrator = Orchestrator(
        stt=FakeSTT(simulate_timeout=True),
        turn_detector=FakeTurnDetector(),
        llm=FakeLLM(),
        tts=FakeTTS(),
        tracer=tracer,
    )

    with pytest.raises(ProviderTimeout):
        await orchestrator.run_call(session, FileReplayTransport(silence_ms=40).receive_audio())

    records = [
        json.loads(line)
        for line in (tmp_path / "call-stt-fail.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(records) == 1
    record = records[0]
    assert record["turn_id"] == "turn-1"
    assert "ProviderTimeout" in record["error"]
    assert set(record["layers"].keys()) == set(EXPECTED_LAYERS)
    assert "ProviderTimeout" in record["layers"]["stt"]["error"]
    for downstream in ("turn", "router", "llm", "tts"):
        assert record["layers"][downstream]["output"] == "skipped"


async def test_trace_records_every_layer_on_llm_and_tts_failure(tmp_path: Path) -> None:
    tracer = TraceWriter(trace_dir=tmp_path)

    # LLM fails on turn 2 after turn 1 succeeds
    session_llm = Session(call_id="call-llm-fail", voice_profile=_make_profile())
    orch_llm = Orchestrator(
        stt=FakeSTT(
            transcripts=[
                Transcript("t1", True, 0.9, "en", []),
                Transcript("t2", True, 0.9, "en", []),
            ]
        ),
        turn_detector=FakeTurnDetector([TurnEvent.END_OF_TURN, TurnEvent.END_OF_TURN]),
        llm=FailingAfterOneTurnLLM(),
        tts=FakeTTS(),
        tracer=tracer,
    )

    with pytest.raises(ProviderDown):
        await orch_llm.run_call(session_llm, FileReplayTransport(silence_ms=40).receive_audio())

    llm_records = read_trace_records(tmp_path / "call-llm-fail.jsonl")
    assert len(llm_records) == 2
    assert llm_records[0]["error"] is None
    assert set(llm_records[0]["layers"].keys()) == set(EXPECTED_LAYERS)
    assert "ProviderDown" in llm_records[1]["error"]
    assert set(llm_records[1]["layers"].keys()) == set(EXPECTED_LAYERS)
    assert "ProviderDown" in llm_records[1]["layers"]["llm"]["error"]
    assert llm_records[1]["layers"]["tts"]["output"] == "skipped"

    # TTS fails on turn 1
    session_tts = Session(call_id="call-tts-fail", voice_profile=_make_profile())
    orch_tts = Orchestrator(
        stt=FakeSTT(transcripts=[Transcript("t1", True, 0.9, "en", [])]),
        turn_detector=FakeTurnDetector([TurnEvent.END_OF_TURN]),
        llm=FakeLLM(["ok"]),
        tts=FailingTTS(),
        tracer=tracer,
    )

    with pytest.raises(ProviderTimeout):
        await orch_tts.run_call(session_tts, FileReplayTransport(silence_ms=40).receive_audio())

    tts_records = read_trace_records(tmp_path / "call-tts-fail.jsonl")
    assert len(tts_records) == 1
    assert set(tts_records[0]["layers"].keys()) == set(EXPECTED_LAYERS)
    assert "ProviderTimeout" in tts_records[0]["layers"]["tts"]["error"]
