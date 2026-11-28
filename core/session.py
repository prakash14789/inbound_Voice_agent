from dataclasses import dataclass, field

from core.models import VoiceProfile


@dataclass
class Session:
    """Per-call state container. One instance per call; no shared mutable state."""

    call_id: str
    voice_profile: VoiceProfile
    turn_id: int = 0
    history: list[dict] = field(default_factory=list)
    pending_user_question: str | None = None
    pending_topic: str | None = None
    awaiting_confirmation: bool = False

    def next_turn_id(self) -> str:
        """Advance and return the next turn identifier for this call."""
        self.turn_id += 1
        return f"turn-{self.turn_id}"
