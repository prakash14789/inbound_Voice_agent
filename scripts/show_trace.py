import argparse
import json
from pathlib import Path
from typing import Any


def read_trace_records(trace_path: str | Path) -> list[dict[str, Any]]:
    """Load all JSONL turn records from a trace file."""
    path = Path(trace_path)
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _truncate(text: str, width: int) -> str:
    if len(text) <= width:
        return text
    return text[: width - 3] + "..."


def _cell(layers: dict[str, Any], name: str, width: int = 24) -> str:
    layer = layers.get(name)
    if not layer:
        return "-"
    ms = layer.get("ms", 0.0)
    if layer.get("error"):
        summary = f"ERR: {layer['error']}"
    else:
        summary = str(layer.get("output", ""))
    return _truncate(f"{summary} ({ms:.2f}ms)", width)


def format_trace_table(records: list[dict[str, Any]]) -> str:
    """Format a list of turn trace records into a readable ASCII table, one row per turn."""
    if not records:
        return "No trace records found."

    headers = ["turn_id", "stt", "turn", "router", "llm", "tts", "total_ms", "error"]
    rows: list[list[str]] = []

    for rec in records:
        layers = rec.get("layers", {})
        rows.append(
            [
                str(rec.get("turn_id", "")),
                _cell(layers, "stt", width=30),
                _cell(layers, "turn", width=22),
                _cell(layers, "router", width=22),
                _cell(layers, "llm", width=28),
                _cell(layers, "tts", width=26),
                f"{rec.get('total_ms', 0.0):.2f}",
                _truncate(str(rec.get("error") or "none"), 28),
            ]
        )

    widths = [
        max(len(headers[i]), *(len(row[i]) for row in rows))
        for i in range(len(headers))
    ]

    def fmt_row(cols: list[str]) -> str:
        return " | ".join(col.ljust(widths[i]) for i, col in enumerate(cols))

    divider = "-+-".join("-" * w for w in widths)
    call_id = records[0].get("call_id", "unknown")
    lines = [
        f"Call: {call_id} | Turns: {len(records)}",
        fmt_row(headers),
        divider,
        *(fmt_row(row) for row in rows),
    ]
    return "\n".join(lines)


def _resolve_trace_path(target: str | None, trace_dir: Path) -> Path:
    if target is None:
        files = sorted(trace_dir.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not files:
            raise FileNotFoundError(f"No trace files found in {trace_dir}")
        return files[0]

    candidate = Path(target)
    if candidate.exists():
        return candidate
    by_call_id = trace_dir / f"{target}.jsonl"
    if by_call_id.exists():
        return by_call_id
    raise FileNotFoundError(f"Trace file not found for {target!r}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Print a call trace as a readable table.")
    parser.add_argument(
        "target",
        nargs="?",
        help="Call ID or path to a .jsonl trace file (defaults to most recent trace).",
    )
    parser.add_argument(
        "--trace-dir",
        default="logs/traces",
        help="Directory containing call trace .jsonl files.",
    )
    args = parser.parse_args()

    trace_path = _resolve_trace_path(args.target, Path(args.trace_dir))
    records = read_trace_records(trace_path)
    print(format_trace_table(records))


if __name__ == "__main__":
    main()
