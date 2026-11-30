import asyncio
import base64
import contextlib
import json
import os
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import yaml
from pydantic import BaseModel

from core.config import AgentConfig, load_config
from core.errors import (
    ProviderBadOutput,
    ProviderDown,
    ProviderRateLimited,
    ProviderTimeout,
)
from core.models import LanguageCode, Transcript

_LANG_HINT_TO_SARVAM: dict[LanguageCode, str] = {
    "en": "en-IN",
    "hi": "hi-IN",
    # Sarvam docs have no separate "hinglish" code; hinglish uses hi-IN with mode="codemix".
    "hinglish": "hi-IN",
    "te": "te-IN",
}

_SARVAM_TO_LANG_CODE: dict[str, LanguageCode] = {
    "en-IN": "en",
    "en": "en",
    "hi-IN": "hi",
    "hi": "hi",
    "te-IN": "te",
    "te": "te",
}


class SarvamSTTSettings(BaseModel):
    """Vendor settings loaded from config/*.yaml for Sarvam Realtime STT."""

    ws_url: str
    stream_type: str
    endpointing: str
    encoding: str
    threshold: float
    prefix_padding_ms: int
    min_speech_duration_ms: int
    return_timestamps: bool
    connect_timeout_s: float
    recv_timeout_s: float
    max_frame_bytes: int
    max_keyterms: int
    max_keyterm_chars: int


def _load_sarvam_settings(config_path: str | Path) -> tuple[AgentConfig, SarvamSTTSettings]:
    raw = yaml.safe_load(Path(config_path).read_text(encoding="utf-8"))
    agent_cfg = AgentConfig.model_validate(raw)
    stt_raw = raw.get("stt", {})
    vendor_cfg = SarvamSTTSettings.model_validate(stt_raw)
    return agent_cfg, vendor_cfg


def _load_vocab_terms(vocab_file: str | None, extra_vocab: list[str], limit: int, max_len: int) -> list[str]:
    terms: list[str] = []
    seen: set[str] = set()

    def _add(raw_term: str) -> None:
        term = raw_term.strip()
        if not term or term.startswith("#") or len(term) > max_len or term in seen:
            return
        if len(terms) < limit:
            seen.add(term)
            terms.append(term)

    if vocab_file:
        path = Path(vocab_file)
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                _add(line)

    for item in extra_vocab:
        _add(item)

    return terms


def _map_response_language(raw_lang: str | None, lang_hint: LanguageCode | None) -> LanguageCode | None:
    if not raw_lang:
        return lang_hint
    mapped = _SARVAM_TO_LANG_CODE.get(raw_lang)
    if mapped is not None:
        if lang_hint == "hinglish" and mapped in ("hi", "en"):
            return "hinglish"
        return mapped
    return lang_hint


def _map_ws_close(exc: Exception) -> Exception:
    code = getattr(exc, "code", None)
    reason = str(getattr(exc, "reason", "") or exc).lower()
    if code == 1008:
        return ProviderTimeout(f"Sarvam STT inactivity timeout: {exc}")
    if code == 1003:
        if "rate" in reason or "quota" in reason or "limit" in reason:
            return ProviderRateLimited(f"Sarvam STT rate limited: {exc}")
        return ProviderDown(f"Sarvam STT rejected connection (1003): {exc}")
    if code == 4000:
        if "invalid" in reason:
            return ProviderBadOutput(f"Sarvam STT invalid request (4000): {exc}")
        return ProviderDown(f"Sarvam STT rejected request (4000): {exc}")
    if code == 1011:
        return ProviderDown(f"Sarvam STT server error (1011): {exc}")
    return ProviderDown(f"Sarvam STT connection failed: {exc}")


def _map_error_event(msg: dict[str, Any]) -> Exception:
    code = str(msg.get("code", ""))
    status_code = msg.get("status_code")
    detail = str(msg.get("message", "Sarvam STT error"))

    if code == "inactivity_timeout" or status_code == 408:
        return ProviderTimeout(f"Sarvam STT timeout ({code}): {detail}")
    if status_code == 429 or "rate" in code:
        return ProviderRateLimited(f"Sarvam STT rate limited ({code}): {detail}")
    if code in {"invalid_request", "invalid_model", "invalid_config", "chunk_too_large"} or status_code == 400:
        return ProviderBadOutput(f"Sarvam STT bad request/output ({code}): {detail}")
    return ProviderDown(f"Sarvam STT error ({code}): {detail}")


class SarvamSTT:
    """Sarvam Saaras v4 Realtime WebSocket STT adapter implementing core.ports.STT."""

    provider: str = "sarvam_saaras"

    def __init__(
        self,
        config: AgentConfig | None = None,
        config_path: str | Path = "config/agent.v1.yaml",
        ws_connect: Callable[..., Awaitable[Any]] | None = None,
        recv_timeout_s: float | None = None,
    ) -> None:
        loaded_agent, vendor_settings = _load_sarvam_settings(config_path)
        self._config = config or loaded_agent
        if config is not None and not Path(config_path).exists():
            self._config = load_config("config/agent.v1.yaml")
        self._settings = vendor_settings
        self._ws_connect = ws_connect
        self._recv_timeout_s = (
            recv_timeout_s if recv_timeout_s is not None else self._settings.recv_timeout_s
        )
        self.version: str = self._config.stt.model

        self._ws: Any = None
        self._opened = False
        self._lang_hint: LanguageCode | None = None

    async def open(self, call_id: str, vocab: list[str], lang_hint: LanguageCode | None) -> None:
        api_key = os.getenv("SARVAM_API_KEY", "").strip()
        if not api_key:
            raise ProviderDown("SARVAM_API_KEY environment variable is not set.")

        self._lang_hint = lang_hint
        language_code = _LANG_HINT_TO_SARVAM[lang_hint] if lang_hint is not None else "auto"

        query: dict[str, str] = {
            "model": self._config.stt.model,
            "language_code": language_code,
            "mode": self._config.stt.mode,
            "stream_type": self._settings.stream_type,
            "endpointing": self._settings.endpointing,
            "encoding": self._settings.encoding,
            "sample_rate": str(self._config.audio.stt_sample_rate),
            "return_timestamps": str(self._settings.return_timestamps).lower(),
        }
        if self._settings.endpointing == "vad":
            query["threshold"] = str(self._settings.threshold)
            query["prefix_padding_ms"] = str(self._settings.prefix_padding_ms)
            query["silence_duration_ms"] = str(self._config.turn.silence_ms)
            query["min_speech_duration_ms"] = str(self._settings.min_speech_duration_ms)

        keyterms = _load_vocab_terms(
            self._config.stt.vocab_file,
            vocab,
            limit=self._settings.max_keyterms,
            max_len=self._settings.max_keyterm_chars,
        )
        if keyterms and self._config.stt.model == "saaras:v4":
            query["keyterms"] = json.dumps(keyterms, ensure_ascii=False)

        url = f"{self._settings.ws_url}?{urlencode(query)}"
        headers = {"Api-Subscription-Key": api_key}

        connect_fn = self._ws_connect
        if connect_fn is None:
            try:
                import websockets
            except ImportError as exc:
                raise ProviderDown(
                    "The 'websockets' package is required for live SarvamSTT connections."
                ) from exc
            connect_fn = websockets.connect

        try:
            self._ws = await connect_fn(
                url,
                additional_headers=headers,
                open_timeout=self._settings.connect_timeout_s,
            )
            self._opened = True
        except TimeoutError as exc:
            raise ProviderTimeout(f"Sarvam STT connection timed out: {exc}") from exc
        except Exception as exc:
            if hasattr(exc, "code"):
                raise _map_ws_close(exc) from exc
            raise ProviderDown(f"Failed to connect to Sarvam STT: {exc}") from exc

    async def send_audio(self, pcm: bytes) -> None:
        if not self._opened or self._ws is None:
            raise RuntimeError("SarvamSTT must be opened before sending audio.")
        if not pcm:
            return

        step = self._settings.max_frame_bytes
        for offset in range(0, len(pcm), step):
            chunk = pcm[offset : offset + step]
            payload = json.dumps(
                {
                    "event": "audio_input",
                    "audio": base64.b64encode(chunk).decode("ascii"),
                }
            )
            try:
                await asyncio.wait_for(
                    self._ws.send(payload),
                    timeout=self._recv_timeout_s,
                )
            except TimeoutError as exc:
                raise ProviderTimeout(f"Sarvam STT send timed out: {exc}") from exc
            except Exception as exc:
                raise _map_ws_close(exc) from exc

    async def end_audio(self) -> None:
        if not self._opened or self._ws is None:
            raise RuntimeError("SarvamSTT must be opened before calling end_audio.")
        try:
            await asyncio.wait_for(
                self._ws.send(json.dumps({"event": "end"})),
                timeout=self._recv_timeout_s,
            )
        except TimeoutError as exc:
            raise ProviderTimeout(f"Sarvam STT end_audio timed out: {exc}") from exc
        except Exception as exc:
            raise _map_ws_close(exc) from exc

    async def results(self) -> AsyncIterator[Transcript]:
        if not self._opened or self._ws is None:
            raise RuntimeError("SarvamSTT must be opened before reading results.")

        while True:
            try:
                raw_message = await asyncio.wait_for(
                    self._ws.recv(),
                    timeout=self._recv_timeout_s,
                )
            except StopAsyncIteration:
                break
            except TimeoutError as exc:
                raise ProviderTimeout(f"Sarvam STT receive timed out: {exc}") from exc
            except Exception as exc:
                raise _map_ws_close(exc) from exc

            try:
                msg = json.loads(raw_message)
            except (TypeError, json.JSONDecodeError) as exc:
                raise ProviderBadOutput(f"Sarvam STT returned invalid JSON: {exc}") from exc

            if not isinstance(msg, dict) or "event" not in msg:
                raise ProviderBadOutput(f"Sarvam STT returned unexpected payload: {msg!r}")

            event_type = msg["event"]
            if event_type in {"session.begin", "vad.speech_start", "vad.speech_end", "config.updated", "pong"}:
                continue
            if event_type == "session.end":
                break
            if event_type == "error":
                raise _map_error_event(msg)
            if event_type == "transcript.partial":
                text = msg.get("text")
                if not isinstance(text, str):
                    raise ProviderBadOutput(f"Sarvam partial missing text string: {msg!r}")
                yield Transcript(
                    text=text,
                    is_final=False,
                    confidence=None,
                    language=_map_response_language(msg.get("language"), self._lang_hint),
                    words=[],
                )
            elif event_type == "transcript.final":
                text = msg.get("text")
                if not isinstance(text, str):
                    raise ProviderBadOutput(f"Sarvam final missing text string: {msg!r}")
                raw_conf = msg.get("language_confidence")
                try:
                    confidence = float(raw_conf) if raw_conf is not None else None
                except (TypeError, ValueError) as exc:
                    raise ProviderBadOutput(
                        f"Sarvam final invalid language_confidence: {raw_conf!r}"
                    ) from exc
                yield Transcript(
                    text=text,
                    is_final=True,
                    confidence=confidence,
                    language=_map_response_language(msg.get("language"), self._lang_hint),
                    words=[],
                )

    async def close(self) -> None:
        ws = self._ws
        self._opened = False
        self._ws = None
        if ws is None:
            return
        with contextlib.suppress(Exception):
            await ws.close()
