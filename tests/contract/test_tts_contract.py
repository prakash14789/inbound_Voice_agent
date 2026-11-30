import time
from dataclasses import FrozenInstanceError, replace

import pytest

from adapters.registry import TTS_ADAPTERS
from core.config import load_config
from core.errors import ProviderError
from tests.contract.conftest import make_voice_profile, require_provider_key


@pytest.mark.parametrize("provider_name,adapter_cls", sorted(TTS_ADAPTERS.items()))
async def test_tts_speak_returns_chunks_at_profile_sample_rate(
    provider_name: str,
    adapter_cls: type,
) -> None:
    require_provider_key(provider_name)
    cfg = load_config("config/agent.dev.yaml")
    profile = make_voice_profile(cfg)
    tts = adapter_cls()

    await tts.open(call_id="contract-tts-1", voice_profile=profile)
    try:
        chunks = [chunk async for chunk in tts.speak("turn-1", "Namaste, welcome to Swargaseema.")]
        assert len(chunks) > 0
        assert all(len(c.pcm) > 0 for c in chunks)
        assert all(c.sample_rate == profile.sample_rate for c in chunks)
    finally:
        await tts.close()


@pytest.mark.parametrize("provider_name,adapter_cls", sorted(TTS_ADAPTERS.items()))
async def test_tts_cancel_stops_audio_within_configured_limit(
    provider_name: str,
    adapter_cls: type,
) -> None:
    require_provider_key(provider_name)
    cfg = load_config("config/agent.dev.yaml")
    profile = make_voice_profile(cfg)
    tts = adapter_cls()

    await tts.open(call_id="contract-tts-cancel", voice_profile=profile)
    try:
        long_text = " ".join(f"word{i}" for i in range(30))
        stream = aiter(tts.speak("turn-cancel", long_text))
        first_chunk = await anext(stream)
        assert len(first_chunk.pcm) > 0

        start = time.perf_counter()
        await tts.cancel("turn-cancel")
        remaining = [chunk async for chunk in stream]
        elapsed_ms = (time.perf_counter() - start) * 1000.0

        assert elapsed_ms <= cfg.tts.cancel_ms
        assert len(remaining) < 29
    finally:
        await tts.close()


@pytest.mark.parametrize("provider_name,adapter_cls", sorted(TTS_ADAPTERS.items()))
async def test_tts_voice_profile_cannot_be_changed_mid_call(
    provider_name: str,
    adapter_cls: type,
) -> None:
    require_provider_key(provider_name)
    cfg = load_config("config/agent.dev.yaml")
    profile = make_voice_profile(cfg)

    with pytest.raises(FrozenInstanceError):
        profile.speaker_id = "other-speaker"  # type: ignore[misc]

    tts = adapter_cls()
    await tts.open(call_id="contract-tts-lock", voice_profile=profile)
    try:
        other_profile = replace(profile, speaker_id=f"{profile.speaker_id}-switched")
        with pytest.raises((RuntimeError, ValueError, ProviderError)):
            await tts.open(call_id="contract-tts-lock", voice_profile=other_profile)
    finally:
        await tts.close()
