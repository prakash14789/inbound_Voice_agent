import asyncio
import base64
import json
from urllib.parse import parse_qs, urlparse

import pytest

from adapters.registry import STT_ADAPTERS, create_stt
from adapters.stt.sarvam import SarvamSTT
from core.config import load_config
from core.errors import (
    ProviderBadOutput,
    ProviderDown,
    ProviderRateLimited,
    ProviderTimeout,
)


class FakeWebSocket:
    """In-memory async WebSocket stub for testing SarvamSTT without network."""

    def __init__(
        self,
        incoming: list[str | Exception] | None = None,
        *,
        send_error: Exception | None = None,
    ) -> None:
        self._incoming = list(incoming or [])
        self._send_error = send_error
        self.sent: list[dict] = []
        self.closed = False

    async def send(self, payload: str) -> None:
        if self._send_error is not None:
            raise self._send_error
        self.sent.append(json.loads(payload))

    async def recv(self) -> str:
        if not self._incoming:
            raise StopAsyncIteration
        item = self._incoming.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    async def close(self) -> None:
        self.closed = True


class FakeWSCloseError(Exception):
    """Mimics websockets.exceptions.ConnectionClosedError with code and reason."""

    def __init__(self, code: int, reason: str = "") -> None:
        super().__init__(f"code={code} reason={reason}")
        self.code = code
        self.reason = reason


def test_sarvam_stt_is_registered_and_created_from_v1_config() -> None:
    assert "sarvam_saaras" in STT_ADAPTERS
    cfg = load_config("config/agent.v1.yaml")
    stt = create_stt(cfg)
    assert isinstance(stt, SarvamSTT)
    assert stt.version == cfg.stt.model


async def test_sarvam_stt_missing_api_key_raises_provider_down(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)
    stt = SarvamSTT(config_path="config/agent.v1.yaml")

    with pytest.raises(ProviderDown, match="SARVAM_API_KEY"):
        await stt.open(call_id="call-nokey", vocab=[], lang_hint="en")


@pytest.mark.parametrize(
    ("lang_hint", "expected_code"),
    [
        ("en", "en-IN"),
        ("hi", "hi-IN"),
        ("hinglish", "hi-IN"),
        ("te", "te-IN"),
        (None, "auto"),
    ],
)
async def test_sarvam_stt_open_stream_and_results(
    monkeypatch: pytest.MonkeyPatch,
    lang_hint: str | None,
    expected_code: str,
) -> None:
    monkeypatch.setenv("SARVAM_API_KEY", "test-secret-key")
    captured: dict = {}
    ws = FakeWebSocket(
        incoming=[
            json.dumps({"event": "session.begin", "request_id": "req-1", "config": {}}),
            json.dumps({"event": "vad.speech_start", "utterance_idx": 0}),
            json.dumps(
                {
                    "event": "transcript.partial",
                    "utterance_idx": 0,
                    "text": "Swargaseema plot",
                    "language": expected_code if expected_code != "auto" else "hi-IN",
                }
            ),
            json.dumps(
                {
                    "event": "transcript.final",
                    "utterance_idx": 0,
                    "text": "Swargaseema plot price",
                    "language": expected_code if expected_code != "auto" else "hi-IN",
                    "language_confidence": "0.94",
                }
            ),
            json.dumps({"event": "session.end", "request_id": "req-1"}),
        ]
    )

    async def fake_connect(url: str, *, additional_headers: dict[str, str], open_timeout: float):
        captured["url"] = url
        captured["headers"] = additional_headers
        captured["open_timeout"] = open_timeout
        return ws

    stt = SarvamSTT(config_path="config/agent.v1.yaml", ws_connect=fake_connect)
    vocab = [f"term_{i}" for i in range(60)] + ["x" * 80]
    await stt.open(call_id="call-1", vocab=vocab, lang_hint=lang_hint)  # type: ignore[arg-type]

    parsed = urlparse(captured["url"])
    qs = parse_qs(parsed.query)
    assert parsed.path == "/speech-to-text-realtime/ws"
    assert qs["language_code"] == [expected_code]
    assert qs["model"] == ["saaras:v4"]
    assert qs["mode"] == ["codemix"]
    assert qs["sample_rate"] == ["16000"]
    assert captured["headers"] == {"Api-Subscription-Key": "test-secret-key"}
    sent_keyterms = json.loads(qs["keyterms"][0])
    assert len(sent_keyterms) == 50
    assert all(len(t) <= 64 for t in sent_keyterms)

    items: list = []

    async def _send() -> None:
        # Send 20,000 bytes (>16,000 frame cap) -> must split into <=16,000-byte frames.
        await stt.send_audio(b"\x01\x02" * 10000)
        assert len(ws.sent) == 2
        assert all(frame["event"] == "audio_input" for frame in ws.sent)
        assert all(len(base64.b64decode(frame["audio"])) <= 16000 for frame in ws.sent)
        await stt.end_audio()
        assert ws.sent[-1] == {"event": "end"}

    async def _recv() -> None:
        async for t in stt.results():
            items.append(t)

    await asyncio.gather(_send(), _recv())
    assert len(items) == 2
    assert items[0].is_final is False
    assert items[0].text == "Swargaseema plot"
    assert items[0].confidence is None
    assert items[1].is_final is True
    assert items[1].text == "Swargaseema plot price"
    assert items[1].confidence == pytest.approx(0.94)

    sent_count_before_close = len(ws.sent)
    await stt.close()
    assert len(ws.sent) == sent_count_before_close
    assert ws.closed is True

    with pytest.raises(RuntimeError):
        await stt.send_audio(b"\x00\x00")


@pytest.mark.parametrize(
    ("incoming", "expected_exc"),
    [
        (["not-json"], ProviderBadOutput),
        (
            [json.dumps({"event": "error", "code": "inactivity_timeout", "is_fatal": True, "message": "idle"})],
            ProviderTimeout,
        ),
        (
            [json.dumps({"event": "error", "code": "rate_limit", "is_fatal": True, "message": "429", "status_code": 429})],
            ProviderRateLimited,
        ),
        (
            [json.dumps({"event": "error", "code": "invalid_request", "is_fatal": True, "message": "bad param"})],
            ProviderBadOutput,
        ),
        (
            [json.dumps({"event": "error", "code": "invalid_subscription_key", "is_fatal": True, "message": "bad key", "status_code": 401})],
            ProviderDown,
        ),
        ([TimeoutError("recv timed out")], ProviderTimeout),
        ([FakeWSCloseError(1008, "inactivity_timeout")], ProviderTimeout),
        ([FakeWSCloseError(1003, "rate limit exceeded")], ProviderRateLimited),
        ([FakeWSCloseError(1003, "invalid_subscription_key")], ProviderDown),
        ([FakeWSCloseError(1011, "internal server error")], ProviderDown),
        ([FakeWSCloseError(4000, "invalid model")], ProviderBadOutput),
    ],
)
async def test_sarvam_stt_error_mapping(
    monkeypatch: pytest.MonkeyPatch,
    incoming: list[str | Exception],
    expected_exc: type[Exception],
) -> None:
    monkeypatch.setenv("SARVAM_API_KEY", "test-secret-key")
    ws = FakeWebSocket(incoming=incoming)

    async def fake_connect(url: str, *, additional_headers: dict[str, str], open_timeout: float):
        return ws

    stt = SarvamSTT(config_path="config/agent.v1.yaml", ws_connect=fake_connect)
    await stt.open(call_id="call-err", vocab=[], lang_hint="en")
    try:
        with pytest.raises(expected_exc):
            async for _ in stt.results():
                pass
    finally:
        await stt.close()
