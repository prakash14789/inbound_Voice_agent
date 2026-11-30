import asyncio
from pathlib import Path

from adapters.llm.fake import FakeLLM
from adapters.stt.fake import FakeSTT
from adapters.transport.file_replay import FileReplayTransport
from adapters.tts.fake import FakeTTS
from adapters.turn.fake import FakeTurnDetector
from core.models import LanguageCode, Transcript, TurnEvent, VoiceProfile
from core.orchestrator import Orchestrator
from core.session import Session
from core.trace import TraceWriter


async def test_twenty_sessions_do_not_share_state(tmp_path: Path) -> None:
    tracer = TraceWriter(trace_dir=tmp_path)
    languages: list[LanguageCode] = ["en", "hi", "hinglish", "te"]
    sessions: list[Session] = []
    orchestrators: list[Orchestrator] = []

    for i in range(20):
        profile = VoiceProfile(
            provider="fake_tts",
            model="fake-tts-v1",
            speaker_id=f"fake-speaker-{i}",
            language=languages[i % len(languages)],
            sample_rate=8000,
            pace=1.0,
            pitch=0.0,
            loudness=1.0,
        )
        session = Session(
            call_id=f"call-{i}",
            voice_profile=profile,
            pending_user_question=f"question-{i}" if i % 2 == 0 else None,
            pending_topic=f"topic-{i}" if i % 3 == 0 else None,
            awaiting_confirmation=(i % 2 == 1),
        )
        orchestrator = Orchestrator(
            stt=FakeSTT(
                [
                    Transcript(f"user-{i}-t1", True, 0.9, languages[i % len(languages)], []),
                    Transcript(f"user-{i}-t2", True, 0.95, languages[i % len(languages)], []),
                ]
            ),
            turn_detector=FakeTurnDetector([TurnEvent.END_OF_TURN, TurnEvent.END_OF_TURN]),
            llm=FakeLLM([f"reply-{i}-t1", f"reply-{i}-t2"]),
            tts=FakeTTS(),
            tracer=tracer,
        )
        sessions.append(session)
        orchestrators.append(orchestrator)

    await asyncio.gather(
        *(
            orch.run_call(sess, FileReplayTransport(silence_ms=40).receive_audio())
            for orch, sess in zip(orchestrators, sessions, strict=True)
        )
    )

    for i, session in enumerate(sessions):
        assert session.call_id == f"call-{i}"
        assert session.turn_id == 2
        assert session.voice_profile.speaker_id == f"fake-speaker-{i}"
        assert session.history == [
            {"role": "user", "content": f"user-{i}-t1"},
            {"role": "assistant", "content": f"reply-{i}-t1"},
            {"role": "user", "content": f"user-{i}-t2"},
            {"role": "assistant", "content": f"reply-{i}-t2"},
        ]
        assert session.pending_user_question == (f"question-{i}" if i % 2 == 0 else None)
        assert session.pending_topic == (f"topic-{i}" if i % 3 == 0 else None)
        assert session.awaiting_confirmation is (i % 2 == 1)

    # Verify mutating one session's history never affects any other session.
    sessions[0].history.append({"role": "user", "content": "mutated"})
    for session in sessions[1:]:
        assert len(session.history) == 4
