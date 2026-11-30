import asyncio
import inspect
import os
import wave
from pathlib import Path

import pytest

from adapters.registry import STT_ADAPTERS
from core.audio import resample_pcm16
from core.config import load_config
from core.errors import ProviderError, ProviderTimeout
from tests.contract.conftest import LOCAL_PROVIDERS, require_provider_key

FIXTURE_PATH = Path("data/testsets/_fixtures/stt_short.wav")


class _HangingWebSocket:
    """WebSocket test double that accepts sends and never sends any server reply."""

    async def send(self, payload: str) -> None:
        return None

    async def recv(self) -> str:
        await asyncio.Future()
        return ""

    async def close(self) -> None:
        return None


def _read_fixture_pcm(target_rate: int) -> bytes:
    with wave.open(str(FIXTURE_PATH), "rb") as wf:
        src_rate = wf.getframerate()
        pcm = wf.readframes(wf.getnframes())
    return resample_pcm16(pcm, src_rate=src_rate, dst_rate=target_rate)


@pytest.mark.parametrize("provider_name,adapter_cls", sorted(STT_ADAPTERS.items()))
async def test_stt_open_stream_partials_final_and_close(
    provider_name: str,
    adapter_cls: type,
) -> None:
    require_provider_key(provider_name)

    if provider_name in LOCAL_PROVIDERS:
        stt = adapter_cls()
        await stt.open(call_id="contract-stt-1", vocab=["Swargaseema"], lang_hint="en")
        await stt.send_audio(b"\x00" * 320)
        await stt.end_audio()

        transcripts = [t async for t in stt.results()]
        assert any(not t.is_final for t in transcripts), "Expected at least one partial transcript"
        assert any(t.is_final and t.text.strip() for t in transcripts), (
            "Expected at least one non-empty final transcript"
        )

        await stt.close()
        with pytest.raises((RuntimeError, ValueError, ProviderError)):
            await stt.send_audio(b"\x00" * 320)
        return

    if not FIXTURE_PATH.exists():
        pytest.skip(
            f"Missing audio fixture {FIXTURE_PATH}; cut a 5s WAV excerpt before running live STT contract test."
        )

    cfg = load_config("config/agent.v1.yaml")
    pcm = _read_fixture_pcm(cfg.audio.stt_sample_rate)
    chunk_bytes = max(2, int(cfg.audio.stt_sample_rate * (cfg.audio.chunk_ms / 1000.0)) * 2)
    pace_s = cfg.audio.chunk_ms / 1000.0

    stt = adapter_cls()
    await stt.open(call_id="contract-stt-live", vocab=["Swargaseema"], lang_hint="hinglish")
    transcripts = []

    try:
        for offset in range(0, len(pcm), chunk_bytes):
            await stt.send_audio(pcm[offset : offset + chunk_bytes])
            await asyncio.sleep(pace_s)
        await stt.end_audio()
        async for item in stt.results():
            transcripts.append(item)
            if item.is_final and item.text.strip():
                break
    finally:
        await stt.close()

    assert any(t.is_final and t.text.strip() for t in transcripts), (
        f"Expected at least one non-empty final transcript, got {transcripts!r}"
    )

    with pytest.raises((RuntimeError, ValueError, ProviderError)):
        await stt.send_audio(b"\x00" * 320)


@pytest.mark.parametrize("provider_name,adapter_cls", sorted(STT_ADAPTERS.items()))
async def test_stt_simulated_timeout_raises_provider_timeout(
    provider_name: str,
    adapter_cls: type,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sig = inspect.signature(adapter_cls.__init__)
    if "simulate_timeout" in sig.parameters:
        stt = adapter_cls(simulate_timeout=True)
    elif "ws_connect" in sig.parameters and "recv_timeout_s" in sig.parameters:
        if not os.getenv("SARVAM_API_KEY"):
            monkeypatch.setenv("SARVAM_API_KEY", "contract-timeout-key")

        async def _connect_hanging(url: str, *, additional_headers: dict[str, str], open_timeout: float):
            return _HangingWebSocket()

        stt = adapter_cls(ws_connect=_connect_hanging, recv_timeout_s=0.05)
    else:
        pytest.fail(f"{provider_name!r} provides no timeout injection mechanism for contract test.")

    await stt.open(call_id="contract-stt-timeout", vocab=[], lang_hint="en")
    await stt.send_audio(b"\x00" * 320)

    try:
        with pytest.raises(ProviderTimeout):
            async for _ in stt.results():
                pass
    finally:
        await stt.close()
