import time
from collections.abc import AsyncIterator

from core.models import AudioChunk, TurnEvent
from core.ports import LLM, STT, TTS, TurnDetector
from core.session import Session
from core.trace import TraceWriter, TurnTrace


class Orchestrator:
    """Turn loop: STT -> TurnDetector -> (placeholder router) -> LLM -> TTS, with tracing."""

    def __init__(
        self,
        stt: STT,
        turn_detector: TurnDetector,
        llm: LLM,
        tts: TTS,
        system_prompt: str = "You are a helpful voice assistant.",
        tracer: TraceWriter | None = None,
    ) -> None:
        self._stt = stt
        self._turn_detector = turn_detector
        self._llm = llm
        self._tts = tts
        self._system_prompt = system_prompt
        self._tracer = tracer or TraceWriter()

    def _layer_metadata(self, session: Session) -> dict[str, tuple[str, str]]:
        return {
            "stt": (
                getattr(self._stt, "provider", type(self._stt).__name__),
                getattr(self._stt, "version", "unknown"),
            ),
            "turn": (
                getattr(self._turn_detector, "provider", type(self._turn_detector).__name__),
                getattr(self._turn_detector, "version", "unknown"),
            ),
            "router": ("core.router", "placeholder-v1"),
            "llm": (
                getattr(self._llm, "provider", type(self._llm).__name__),
                getattr(self._llm, "version", "unknown"),
            ),
            "tts": (
                session.voice_profile.provider,
                f"{session.voice_profile.model} ({getattr(self._tts, 'version', 'unknown')})",
            ),
        }

    def _record_and_flush_failure(
        self,
        session: Session,
        turn: TurnTrace,
        layer: str,
        *,
        input_summary: str,
        output_summary: str,
        ms: float,
        exc: Exception,
    ) -> None:
        meta = self._layer_metadata(session)
        provider, version = meta[layer]
        self._tracer.record_layer(
            turn,
            layer,
            input_summary=input_summary,
            output_summary=output_summary,
            provider=provider,
            version=version,
            ms=ms,
            error=f"{type(exc).__name__}: {exc}",
        )
        self._tracer.mark_skipped_layers(turn, meta)
        self._tracer.flush_turn(turn)

    async def run_call(
        self,
        session: Session,
        audio_stream: AsyncIterator[bytes],
    ) -> list[AudioChunk]:
        """Run a call turn loop over incoming PCM16 audio and write one trace line per turn."""
        output_chunks: list[AudioChunk] = []
        meta = self._layer_metadata(session)

        await self._stt.open(
            call_id=session.call_id,
            vocab=[],
            lang_hint=session.voice_profile.language,
        )
        await self._tts.open(call_id=session.call_id, voice_profile=session.voice_profile)
        try:
            audio_bytes = 0
            audio_chunks = 0
            ingest_start = time.perf_counter()
            try:
                async for pcm in audio_stream:
                    audio_bytes += len(pcm)
                    audio_chunks += 1
                    await self._stt.send_audio(pcm)
                await self._stt.end_audio()
            except Exception as exc:
                turn_id = session.next_turn_id()
                turn = self._tracer.start_turn(session.call_id, turn_id, session.voice_profile)
                self._record_and_flush_failure(
                    session,
                    turn,
                    "stt",
                    input_summary=f"audio_chunks={audio_chunks} bytes={audio_bytes}",
                    output_summary="failed",
                    ms=(time.perf_counter() - ingest_start) * 1000.0,
                    exc=exc,
                )
                raise

            results_iter = aiter(self._stt.results())
            stt_start = time.perf_counter()
            first_turn = True

            while True:
                try:
                    transcript = await anext(results_iter)
                except StopAsyncIteration:
                    break
                except Exception as exc:
                    stt_ms = (time.perf_counter() - stt_start) * 1000.0
                    turn_id = session.next_turn_id()
                    turn = self._tracer.start_turn(session.call_id, turn_id, session.voice_profile)
                    stt_in = (
                        f"audio_chunks={audio_chunks} bytes={audio_bytes}"
                        if first_turn
                        else "audio_stream"
                    )
                    self._record_and_flush_failure(
                        session,
                        turn,
                        "stt",
                        input_summary=stt_in,
                        output_summary="failed",
                        ms=stt_ms,
                        exc=exc,
                    )
                    raise

                stt_ms = (time.perf_counter() - stt_start) * 1000.0
                stt_in = (
                    f"audio_chunks={audio_chunks} bytes={audio_bytes}"
                    if first_turn
                    else "audio_stream"
                )
                stt_out = f"text={transcript.text!r} final={transcript.is_final} conf={transcript.confidence}"

                turn_detect_start = time.perf_counter()
                try:
                    event = self._turn_detector.on_partial(transcript, agent_speaking=False)
                except Exception as exc:
                    turn_detect_ms = (time.perf_counter() - turn_detect_start) * 1000.0
                    turn_id = session.next_turn_id()
                    turn = self._tracer.start_turn(session.call_id, turn_id, session.voice_profile)
                    self._tracer.record_layer(
                        turn,
                        "stt",
                        input_summary=stt_in,
                        output_summary=stt_out,
                        provider=meta["stt"][0],
                        version=meta["stt"][1],
                        ms=stt_ms,
                    )
                    self._record_and_flush_failure(
                        session,
                        turn,
                        "turn",
                        input_summary=f"text={transcript.text!r} final={transcript.is_final}",
                        output_summary="failed",
                        ms=turn_detect_ms,
                        exc=exc,
                    )
                    raise
                turn_detect_ms = (time.perf_counter() - turn_detect_start) * 1000.0

                if not transcript.is_final and event != TurnEvent.END_OF_TURN:
                    continue

                first_turn = False
                turn_id = session.next_turn_id()
                turn = self._tracer.start_turn(session.call_id, turn_id, session.voice_profile)
                self._tracer.record_layer(
                    turn,
                    "stt",
                    input_summary=stt_in,
                    output_summary=stt_out,
                    provider=meta["stt"][0],
                    version=meta["stt"][1],
                    ms=stt_ms,
                )
                self._tracer.record_layer(
                    turn,
                    "turn",
                    input_summary=f"text={transcript.text!r} final={transcript.is_final}",
                    output_summary=event.value,
                    provider=meta["turn"][0],
                    version=meta["turn"][1],
                    ms=turn_detect_ms,
                )

                router_start = time.perf_counter()
                facts: dict = {}
                router_ms = (time.perf_counter() - router_start) * 1000.0
                self._tracer.record_layer(
                    turn,
                    "router",
                    input_summary=f"text={transcript.text!r}",
                    output_summary=f"facts_keys={list(facts.keys())}",
                    provider=meta["router"][0],
                    version=meta["router"][1],
                    ms=router_ms,
                )

                session.history.append({"role": "user", "content": transcript.text})

                llm_start = time.perf_counter()
                reply_parts: list[str] = []
                try:
                    async for token in self._llm.reply(
                        turn_id=turn_id,
                        system=self._system_prompt,
                        facts=facts,
                        history=session.history,
                    ):
                        reply_parts.append(token)
                except Exception as exc:
                    self._record_and_flush_failure(
                        session,
                        turn,
                        "llm",
                        input_summary=f"history_len={len(session.history)}",
                        output_summary="failed",
                        ms=(time.perf_counter() - llm_start) * 1000.0,
                        exc=exc,
                    )
                    raise
                llm_ms = (time.perf_counter() - llm_start) * 1000.0
                reply_text = "".join(reply_parts).strip()
                self._tracer.record_layer(
                    turn,
                    "llm",
                    input_summary=f"history_len={len(session.history)} facts={len(facts)}",
                    output_summary=f"text={reply_text!r}",
                    provider=meta["llm"][0],
                    version=meta["llm"][1],
                    ms=llm_ms,
                )

                session.history.append({"role": "assistant", "content": reply_text})

                tts_start = time.perf_counter()
                turn_chunks = 0
                turn_bytes = 0
                try:
                    async for chunk in self._tts.speak(turn_id=turn_id, text=reply_text):
                        output_chunks.append(chunk)
                        turn_chunks += 1
                        turn_bytes += len(chunk.pcm)
                except Exception as exc:
                    self._record_and_flush_failure(
                        session,
                        turn,
                        "tts",
                        input_summary=f"text={reply_text!r}",
                        output_summary=f"failed chunks={turn_chunks}",
                        ms=(time.perf_counter() - tts_start) * 1000.0,
                        exc=exc,
                    )
                    raise
                tts_ms = (time.perf_counter() - tts_start) * 1000.0
                self._tracer.record_layer(
                    turn,
                    "tts",
                    input_summary=f"text={reply_text!r}",
                    output_summary=f"chunks={turn_chunks} bytes={turn_bytes}",
                    provider=meta["tts"][0],
                    version=meta["tts"][1],
                    ms=tts_ms,
                )
                self._tracer.flush_turn(turn)

                stt_start = time.perf_counter()
        finally:
            await self._stt.close()
            await self._tts.close()

        return output_chunks
