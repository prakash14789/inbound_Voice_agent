import json
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.models import VoiceProfile

EXPECTED_LAYERS: tuple[str, ...] = ("stt", "turn", "router", "llm", "tts")


@dataclass
class LayerTrace:
    """Execution summary and timing for a single pipeline layer within a turn."""

    input: str
    output: str
    provider: str
    version: str
    ms: float
    error: str | None = None


@dataclass
class TurnTrace:
    """Structured per-turn trace written as one JSON line per turn."""

    call_id: str
    turn_id: str
    timestamp: str
    voice_profile: dict[str, Any] | None = None
    layers: dict[str, LayerTrace] = field(default_factory=dict)
    error: str | None = None
    total_ms: float = 0.0


class TraceWriter:
    """Writes one JSONL trace record per turn to logs/traces/<call_id>.jsonl."""

    def __init__(self, trace_dir: str | Path = Path("logs/traces")) -> None:
        self._trace_dir = Path(trace_dir)

    def path_for(self, call_id: str) -> Path:
        """Return the JSONL trace file path for a call."""
        return self._trace_dir / f"{call_id}.jsonl"

    def start_turn(
        self,
        call_id: str,
        turn_id: str,
        voice_profile: VoiceProfile | None = None,
    ) -> TurnTrace:
        """Create a new TurnTrace with a UTC ISO-8601 timestamp."""
        return TurnTrace(
            call_id=call_id,
            turn_id=turn_id,
            timestamp=datetime.now(UTC).isoformat(),
            voice_profile=asdict(voice_profile) if voice_profile is not None else None,
        )

    def record_layer(
        self,
        turn: TurnTrace,
        layer: str,
        *,
        input_summary: str,
        output_summary: str,
        provider: str,
        version: str,
        ms: float,
        error: str | None = None,
    ) -> None:
        """Record a layer's input, output, provider, version, timing, and optional error."""
        turn.layers[layer] = LayerTrace(
            input=input_summary,
            output=output_summary,
            provider=provider,
            version=version,
            ms=round(ms, 3),
            error=error,
        )
        if error is not None and turn.error is None:
            turn.error = f"{layer}: {error}"

    def mark_skipped_layers(
        self,
        turn: TurnTrace,
        layer_versions: dict[str, tuple[str, str]] | None = None,
    ) -> None:
        """Fill any unrecorded expected layers as skipped after an earlier failure."""
        metadata = layer_versions or {}
        for layer in EXPECTED_LAYERS:
            if layer in turn.layers:
                continue
            provider, version = metadata.get(layer, ("unknown", "unknown"))
            turn.layers[layer] = LayerTrace(
                input="skipped",
                output="skipped",
                provider=provider,
                version=version,
                ms=0.0,
                error=None,
            )

    def flush_turn(self, turn: TurnTrace) -> Path:
        """Append the completed turn trace as one JSON line and return the file path."""
        turn.total_ms = round(sum(layer.ms for layer in turn.layers.values()), 3)
        path = self.path_for(turn.call_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(asdict(turn), ensure_ascii=False) + "\n")
        return path
