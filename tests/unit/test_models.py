from dataclasses import FrozenInstanceError

import pytest

from core.models import VoiceProfile


def test_voice_profile_is_frozen() -> None:
    profile = VoiceProfile(
        provider="sarvam_bulbul",
        model="bulbul-v4-flash",
        speaker_id="speaker-1",
        language="hi",
        sample_rate=8000,
        pace=1.0,
        pitch=0.0,
        loudness=1.0,
    )

    with pytest.raises(FrozenInstanceError):
        profile.speaker_id = "speaker-2"  # type: ignore[misc]
