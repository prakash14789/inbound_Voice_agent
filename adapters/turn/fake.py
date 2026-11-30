import string

from core.models import Transcript, TurnEvent

DEFAULT_BACKCHANNELS: frozenset[str] = frozenset(
    {"haan", "hmm", "hm", "ok", "okay", "achha", "accha", "theek", "avunu", "sare", "ji"}
)
MULTI_WORD_BACKCHANNELS: frozenset[str] = frozenset({"theek hai"})


class FakeTurnDetector:
    """TurnDetector fake: replays scripted events or classifies backchannels vs interruptions."""

    version: str = "fake-turn-v1"

    def __init__(self, events: list[TurnEvent] | None = None) -> None:
        self._events = events
        self._index = 0

    def on_partial(self, t: Transcript, agent_speaking: bool) -> TurnEvent:
        if self._events is not None:
            event = self._events[self._index % len(self._events)]
            self._index += 1
            return event

        cleaned = t.text.strip().lower().strip(string.punctuation)
        if not cleaned:
            return TurnEvent.NOISE

        words = [w.strip(string.punctuation) for w in cleaned.split() if w.strip(string.punctuation)]
        if not words:
            return TurnEvent.NOISE

        if cleaned in MULTI_WORD_BACKCHANNELS or all(w in DEFAULT_BACKCHANNELS for w in words):
            return TurnEvent.BACKCHANNEL

        if agent_speaking:
            return TurnEvent.REAL_INTERRUPTION

        return TurnEvent.END_OF_TURN if t.is_final else TurnEvent.KEEP_WAITING
