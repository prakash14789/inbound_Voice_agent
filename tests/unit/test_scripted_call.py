from pathlib import Path

from adapters.llm.fake import FakeLLM
from adapters.stt.fake import FakeSTT
from adapters.transport.file_replay import FileReplayTransport
from adapters.tts.fake import FakeTTS
from adapters.turn.fake import FakeTurnDetector
from core.models import Transcript, TurnEvent, VoiceProfile
from core.orchestrator import Orchestrator
from core.session import Session
from core.trace import TraceWriter


async def test_scripted_five_turn_call(tmp_path: Path) -> None:
    transcripts = [
        Transcript(text=f"caller turn {i}", is_final=True, confidence=0.95, language="en", words=[])
        for i in range(1, 6)
    ]
    responses = [f"agent reply {i}" for i in range(1, 6)]

    stt = FakeSTT(transcripts=transcripts)
    turn_detector = FakeTurnDetector(events=[TurnEvent.END_OF_TURN] * 5)
    llm = FakeLLM(responses=responses)
    tts = FakeTTS()
    transport = FileReplayTransport(silence_ms=100, chunk_ms=20)

    profile = VoiceProfile(
        provider="fake_tts",
        model="fake-tts-v1",
        speaker_id="fake-speaker",
        language="en",
        sample_rate=8000,
        pace=1.0,
        pitch=0.0,
        loudness=1.0,
    )
    session = Session(call_id="call-5turns", voice_profile=profile)
    orchestrator = Orchestrator(
        stt=stt,
        turn_detector=turn_detector,
        llm=llm,
        tts=tts,
        tracer=TraceWriter(trace_dir=tmp_path),
    )

    chunks = await orchestrator.run_call(session, transport.receive_audio())

    assert session.turn_id == 5
    assert session.history == [
        item
        for i in range(1, 6)
        for item in (
            {"role": "user", "content": f"caller turn {i}"},
            {"role": "assistant", "content": f"agent reply {i}"},
        )
    ]
    assert len(chunks) > 0
    assert all(len(c.pcm) > 0 and c.sample_rate == 8000 and c.word_marks for c in chunks)
