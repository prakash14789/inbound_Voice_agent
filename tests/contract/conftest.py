import os

import pytest

from core.config import AgentConfig
from core.models import VoiceProfile

LOCAL_PROVIDERS: frozenset[str] = frozenset(
    {
        "fake_stt",
        "fake_tts",
        "fake_llm",
        "fake_turn",
        "rules",
        "file_replay",
    }
)

NETWORK_PROVIDER_ENV_KEYS: dict[str, str] = {
    "sarvam_saaras": "SARVAM_API_KEY",
    "sarvam_bulbul": "SARVAM_API_KEY",
    "deepgram": "DEEPGRAM_API_KEY",
    "cartesia": "CARTESIA_API_KEY",
    "elevenlabs": "ELEVENLABS_API_KEY",
    "claude": "ANTHROPIC_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "gemini": "GEMINI_API_KEY",
}


def require_provider_key(provider_name: str) -> None:
    """Skip network adapter tests when no API key is set in the environment."""
    if provider_name in LOCAL_PROVIDERS:
        return
    env_key = NETWORK_PROVIDER_ENV_KEYS.get(provider_name, f"{provider_name.upper()}_API_KEY")
    if not os.getenv(env_key):
        pytest.skip(f"Skipping network contract test for {provider_name!r}: {env_key} is not set.")


def make_voice_profile(cfg: AgentConfig) -> VoiceProfile:
    """Build a frozen VoiceProfile from validated YAML configuration."""
    return VoiceProfile(
        provider=cfg.tts.provider,
        model=cfg.tts.model,
        speaker_id=cfg.tts.speaker_id,
        language=cfg.tts.language,
        sample_rate=cfg.tts.sample_rate,
        pace=cfg.tts.pace,
        pitch=cfg.tts.pitch,
        loudness=cfg.tts.loudness,
    )
