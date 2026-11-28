import asyncio

from adapters.llm.fake import FakeLLM
from adapters.stt.fake import FakeSTT
from adapters.transport.file_replay import FileReplayTransport
from adapters.tts.fake import FakeTTS
from adapters.turn.fake import FakeTurnDetector
from core.models import Transcript, TurnEvent, VoiceProfile
from core.orchestrator import Orchestrator
from core.session import Session


async def test_two_sessions_do_not_share_state() -> None:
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

    session_a = Session(
        call_id="call-a",
        voice_profile=profile,
        pending_user_question="price?",
        pending_topic="pricing",
        awaiting_confirmation=True,
    )
    session_b = Session(call_id="call-b", voice_profile=profile)

    orch_a = Orchestrator(
        stt=FakeSTT([Transcript("alpha", True, 0.9, "en", [])]),
        turn_detector=FakeTurnDetector([TurnEvent.END_OF_TURN]),
        llm=FakeLLM(["reply alpha"]),
        tts=FakeTTS(),
    )
    orch_b = Orchestrator(
        stt=FakeSTT([Transcript("beta", True, 0.9, "hi", [])]),
        turn_detector=FakeTurnDetector([TurnEvent.END_OF_TURN]),
        llm=FakeLLM(["reply beta"]),
        tts=FakeTTS(),
    )

    await asyncio.gather(
        orch_a.run_call(session_a, FileReplayTransport(silence_ms=40).receive_audio()),
        orch_b.run_call(session_b, FileReplayTransport(silence_ms=40).receive_audio()),
    )

    assert session_a.history != session_b.history
    assert session_a.history[0]["content"] == "alpha"
    assert session_b.history[0]["content"] == "beta"
    assert session_a.pending_user_question == "price?"
    assert session_b.pending_user_question is None
    assert session_a.awaiting_confirmation is True
    assert session_b.awaiting_confirmation is False
