from core.models import Transcript, TurnEvent


class FakeTurnDetector:
    """Scripted TurnDetector adapter for offline tests."""

    version: str = "fake-turn-v1"

    def __init__(self, events: list[TurnEvent] | None = None) -> None:
        self._events = events or [TurnEvent.END_OF_TURN]
        self._index = 0

    def on_partial(self, t: Transcript, agent_speaking: bool) -> TurnEvent:
        event = self._events[self._index % len(self._events)]
        self._index += 1
        return event
