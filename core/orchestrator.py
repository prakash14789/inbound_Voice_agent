from collections.abc import AsyncIterator

from core.models import AudioChunk, TurnEvent
from core.ports import LLM, STT, TTS, TurnDetector
from core.session import Session


class Orchestrator:
    """Minimal turn loop: STT -> TurnDetector -> (placeholder router) -> LLM -> TTS."""

    def __init__(
        self,
        stt: STT,
        turn_detector: TurnDetector,
        llm: LLM,
        tts: TTS,
        system_prompt: str = "You are a helpful voice assistant.",
    ) -> None:
        self._stt = stt
        self._turn_detector = turn_detector
        self._llm = llm
        self._tts = tts
        self._system_prompt = system_prompt

    async def run_call(
        self,
        session: Session,
        audio_stream: AsyncIterator[bytes],
    ) -> list[AudioChunk]:
        """Run a call turn loop over incoming PCM16 audio and return synthesized AudioChunks."""
        output_chunks: list[AudioChunk] = []
        await self._stt.open(
            call_id=session.call_id,
            vocab=[],
            lang_hint=session.voice_profile.language,
        )
        await self._tts.open(call_id=session.call_id, voice_profile=session.voice_profile)
        try:
            async for pcm in audio_stream:
                await self._stt.send_audio(pcm)

            async for transcript in self._stt.results():
                event = self._turn_detector.on_partial(transcript, agent_speaking=False)
                if not transcript.is_final and event != TurnEvent.END_OF_TURN:
                    continue

                turn_id = session.next_turn_id()
                session.history.append({"role": "user", "content": transcript.text})

                # Placeholder router/facts lookup
                facts: dict = {}

                reply_parts: list[str] = []
                async for token in self._llm.reply(
                    turn_id=turn_id,
                    system=self._system_prompt,
                    facts=facts,
                    history=session.history,
                ):
                    reply_parts.append(token)

                reply_text = "".join(reply_parts).strip()
                session.history.append({"role": "assistant", "content": reply_text})

                async for chunk in self._tts.speak(turn_id=turn_id, text=reply_text):
                    output_chunks.append(chunk)
        finally:
            await self._stt.close()
            await self._tts.close()

        return output_chunks
