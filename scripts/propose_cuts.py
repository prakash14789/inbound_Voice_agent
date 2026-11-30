import argparse
import asyncio
import csv
import math
import random
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from adapters.registry import STT_ADAPTERS, create_stt
from core.config import load_config
from core.models import LanguageCode
from scripts.prepare_testset import SUPPORTED_LANGS, convert_through_mulaw, find_ffmpeg
from scripts.run_eval import _load_dotenv, _read_wav_pcm16, _run_stt_clip, load_domain_terms

DRAFTS_COLUMNS: tuple[str, ...] = (
    "source_file",
    "start_s",
    "end_s",
    "language",
    "draft_text",
    "expected_text",
    "split",
    "speaker_id",
    "gender",
    "noise_level",
    "reviewed",
)
FIXED_SPLIT_SEED: int = 20261130
WORK_RATIO: float = 0.7
MIN_SEGMENT_S: float = 3.0
MAX_SEGMENT_S: float = 12.0
DEFAULT_NOISE_DB: float = -35.0
AUDIO_SUFFIXES: frozenset[str] = frozenset(
    {".mp3", ".wav", ".m4a", ".ogg", ".flac", ".aac", ".webm"}
)
RAW_LANG_RE = re.compile(r"^(en|hi|hinglish|te)(?:_|$)", re.IGNORECASE)
_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")
_SILENCE_START_RE = re.compile(r"silence_start:\s*([0-9.]+)")
_SILENCE_END_RE = re.compile(r"silence_end:\s*([0-9.]+)")


@dataclass(frozen=True)
class _ProposedSegment:
    raw_path: Path
    source_file: str
    language: str
    start_s: float
    end_s: float


def _run_silencedetect(
    ffmpeg_bin: str,
    media_path: Path,
    *,
    noise_db: float,
    min_silence_s: float,
) -> tuple[float, list[tuple[float, float]]]:
    """Run ffmpeg silencedetect and return (total_duration_s, [(speech_start, speech_end), ...])."""
    cmd = [
        ffmpeg_bin,
        "-v",
        "info",
        "-i",
        str(media_path),
        "-af",
        f"silencedetect=noise={noise_db:.1f}dB:d={min_silence_s:.3f}",
        "-f",
        "null",
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    stderr = proc.stderr

    total_s = 0.0
    dur_match = _DURATION_RE.search(stderr)
    if dur_match:
        total_s = (
            int(dur_match.group(1)) * 3600
            + int(dur_match.group(2)) * 60
            + float(dur_match.group(3))
        )

    silences: list[tuple[float, float]] = []
    cur_start: float | None = None
    last_ts = 0.0
    for line in stderr.splitlines():
        if start_m := _SILENCE_START_RE.search(line):
            cur_start = float(start_m.group(1))
            last_ts = max(last_ts, cur_start)
        elif end_m := _SILENCE_END_RE.search(line):
            end_t = float(end_m.group(1))
            last_ts = max(last_ts, end_t)
            if cur_start is not None:
                silences.append((cur_start, end_t))
                cur_start = None
    if cur_start is not None:
        silences.append((cur_start, max(total_s, cur_start)))
    if total_s <= 0.0:
        total_s = last_ts

    speech: list[tuple[float, float]] = []
    cursor = 0.0
    for s_start, s_end in silences:
        if s_start > cursor:
            speech.append((cursor, min(s_start, total_s)))
        cursor = max(cursor, s_end)
    if total_s > cursor:
        speech.append((cursor, total_s))
    return total_s, speech


def _clip_intervals(
    intervals: list[tuple[float, float]],
    seg_start: float,
    seg_end: float,
) -> list[tuple[float, float]]:
    clipped: list[tuple[float, float]] = []
    for a, b in intervals:
        lo = max(a, seg_start)
        hi = min(b, seg_end)
        if hi > lo:
            clipped.append((lo, hi))
    return clipped


def _group_subsegments(
    intervals: list[tuple[float, float]],
    *,
    min_s: float,
    max_s: float,
) -> list[tuple[float, float]]:
    """Group short adjacent sub-stretches inside a long stretch without exceeding max_s."""
    grouped: list[tuple[float, float]] = []
    cur_start: float | None = None
    cur_end: float | None = None

    for s_start, s_end in intervals:
        if (s_end - s_start) > max_s:
            if cur_start is not None and cur_end is not None:
                grouped.append((cur_start, cur_end))
                cur_start, cur_end = None, None
            grouped.append((s_start, s_end))
            continue

        if cur_start is None or cur_end is None:
            cur_start, cur_end = s_start, s_end
        elif (s_end - cur_start) <= max_s:
            cur_end = s_end
        else:
            grouped.append((cur_start, cur_end))
            cur_start, cur_end = s_start, s_end

    if cur_start is not None and cur_end is not None:
        grouped.append((cur_start, cur_end))
    return [seg for seg in grouped if (seg[1] - seg[0]) >= min_s or (seg[1] - seg[0]) > max_s]


def _split_long_stretch(
    ffmpeg_bin: str,
    media_path: Path,
    seg_start: float,
    seg_end: float,
    *,
    noise_db: float,
    silence_s: float,
    min_s: float,
    max_s: float,
    finer_cache: dict[float, list[tuple[float, float]]],
) -> list[tuple[float, float]]:
    """Split a continuous speech stretch > max_s using finer pauses, then balanced chunks."""
    candidates: list[tuple[float, float]] = [(seg_start, seg_end)]

    for sub_silence in (min(silence_s * 0.5, 0.25), 0.15):
        if sub_silence >= silence_s:
            continue
        if sub_silence not in finer_cache:
            _, finer_cache[sub_silence] = _run_silencedetect(
                ffmpeg_bin,
                media_path,
                noise_db=noise_db,
                min_silence_s=sub_silence,
            )
        sub_intervals = _clip_intervals(finer_cache[sub_silence], seg_start, seg_end)
        if sub_intervals:
            candidates = _group_subsegments(sub_intervals, min_s=min_s, max_s=max_s)
            if all((b - a) <= max_s for a, b in candidates):
                break

    final: list[tuple[float, float]] = []
    for a, b in candidates:
        piece_dur = b - a
        if piece_dur < min_s:
            continue
        if piece_dur <= max_s:
            final.append((a, b))
        else:
            parts = math.ceil(piece_dur / max_s)
            step = piece_dur / parts
            for idx in range(parts):
                p_start = a + idx * step
                p_end = b if idx == parts - 1 else (a + (idx + 1) * step)
                if (p_end - p_start) >= min_s:
                    final.append((p_start, p_end))
    return final


def detect_candidate_segments(
    ffmpeg_bin: str,
    media_path: Path,
    *,
    noise_db: float = DEFAULT_NOISE_DB,
    silence_s: float = 0.5,
    min_s: float = MIN_SEGMENT_S,
    max_s: float = MAX_SEGMENT_S,
) -> list[tuple[float, float]]:
    """Propose (start_s, end_s) segments of [min_s, max_s] seconds using silencedetect."""
    total_s, raw_speech = _run_silencedetect(
        ffmpeg_bin,
        media_path,
        noise_db=noise_db,
        min_silence_s=silence_s,
    )
    max_end = round(total_s, 2)
    finer_cache: dict[float, list[tuple[float, float]]] = {}
    segments: list[tuple[float, float]] = []
    for s_start, s_end in raw_speech:
        dur = s_end - s_start
        if dur < min_s:
            continue
        pieces = (
            [(s_start, s_end)]
            if dur <= max_s
            else _split_long_stretch(
                ffmpeg_bin,
                media_path,
                s_start,
                s_end,
                noise_db=noise_db,
                silence_s=silence_s,
                min_s=min_s,
                max_s=max_s,
                finer_cache=finer_cache,
            )
        )
        for p_start, p_end in pieces:
            s_r = max(0.0, round(p_start, 2))
            e_r = min(max_end, round(p_end, 2))
            if min_s <= (e_r - s_r) <= max_s:
                segments.append((s_r, e_r))
    return segments


def _load_existing_draft(
    draft_csv: Path,
) -> dict[tuple[str, str, str], dict[str, str]]:
    existing: dict[tuple[str, str, str], dict[str, str]] = {}
    if not draft_csv.exists():
        return existing
    with draft_csv.open("r", encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            src = (row.get("source_file") or "").strip()
            s_raw = (row.get("start_s") or "").strip()
            e_raw = (row.get("end_s") or "").strip()
            if not src or not s_raw or not e_raw:
                continue
            key = (src, f"{float(s_raw):.2f}", f"{float(e_raw):.2f}")
            existing[key] = {k: (v or "") for k, v in row.items() if k is not None}
    return existing


def _assign_splits(
    segments: list[_ProposedSegment],
    existing: dict[tuple[str, str, str], dict[str, str]],
) -> list[str]:
    """Assign reproducible ~70/30 work/locked splits per language without changing prior splits."""
    splits = [""] * len(segments)
    by_lang: dict[str, list[int]] = {}
    for idx, seg in enumerate(segments):
        by_lang.setdefault(seg.language, []).append(idx)
        key = (seg.source_file, f"{seg.start_s:.2f}", f"{seg.end_s:.2f}")
        prev_split = (existing.get(key, {}).get("split") or "").strip().lower()
        if prev_split in ("work", "locked"):
            splits[idx] = prev_split

    for lang, indices in by_lang.items():
        unassigned = [i for i in indices if not splits[i]]
        if not unassigned:
            continue
        existing_work = sum(1 for i in indices if splits[i] == "work")
        target_work = max(1, round(len(indices) * WORK_RATIO))
        need_work = max(0, min(len(unassigned), target_work - existing_work))

        shuffled = list(unassigned)
        random.Random(f"{FIXED_SPLIT_SEED}:{lang}").shuffle(shuffled)
        for pos, seg_idx in enumerate(shuffled):
            splits[seg_idx] = "work" if pos < need_work else "locked"
    return splits


def _write_draft_csv(draft_path: Path, rows: list[dict[str, str]]) -> None:
    with draft_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(DRAFTS_COLUMNS), quoting=csv.QUOTE_MINIMAL)
        writer.writeheader()
        writer.writerows(rows)


async def _transcribe_with_retry(
    *,
    cfg: Any,
    call_id: str,
    vocab: list[str],
    lang_hint: LanguageCode,
    pcm: bytes,
    realtime_pace: bool,
) -> tuple[str, str | None]:
    delays = (3.0, 8.0, 15.0, 30.0)
    text = ""
    clip_error: str | None = None
    for attempt in range(len(delays) + 1):
        text, _, _, _, _, clip_error = await _run_stt_clip(
            stt=create_stt(cfg),
            call_id=call_id,
            vocab=vocab,
            lang_hint=lang_hint,
            pcm=pcm,
            sample_rate=cfg.audio.stt_sample_rate,
            chunk_ms=cfg.audio.chunk_ms,
            realtime_pace=realtime_pace,
        )
        if clip_error is None or not clip_error.startswith("ProviderRateLimited"):
            return text, clip_error
        if attempt < len(delays):
            await asyncio.sleep(delays[attempt])
    return text, clip_error


async def propose_cuts(
    *,
    raw_dir: str | Path = "data/recordings/raw",
    review_dir: str | Path = "data/testsets/_review",
    cuts_draft_csv: str | Path = "data/testsets/cuts_draft.csv",
    config_path: str | Path = "config/agent.v1.yaml",
    vocab_file: str | Path = "vocab/domain_terms.txt",
    noise_db: float = DEFAULT_NOISE_DB,
    silence_s: float | None = None,
    realtime_pace: bool = False,
) -> dict[str, Any]:
    """Detect speech segments in raw files, export previews, transcribe with STT, write cuts_draft.csv."""
    _load_dotenv()
    ffmpeg_bin = find_ffmpeg()
    raw_root = Path(raw_dir)
    review_root = Path(review_dir)
    draft_path = Path(cuts_draft_csv)

    if not raw_root.exists():
        raise FileNotFoundError(f"Raw recordings directory does not exist: {raw_root}")

    cfg = load_config(config_path)
    if cfg.stt.provider not in STT_ADAPTERS:
        raise KeyError(f"Unknown STT provider: {cfg.stt.provider!r}")

    effective_silence_s = (
        silence_s if silence_s is not None else max(0.2, cfg.turn.silence_ms / 1000.0)
    )
    vocab_path = cfg.stt.vocab_file or vocab_file
    domain_terms = load_domain_terms(vocab_path)

    raw_files: list[tuple[Path, str]] = []
    for entry in sorted(raw_root.iterdir()):
        if not entry.is_file() or entry.name.startswith("."):
            continue
        if entry.suffix.lower() not in AUDIO_SUFFIXES:
            continue
        lang_match = RAW_LANG_RE.match(entry.stem)
        if not lang_match:
            continue
        lang = lang_match.group(1).lower()
        if lang in SUPPORTED_LANGS:
            raw_files.append((entry, lang))

    per_file_counts: dict[str, int] = {}
    proposed: list[_ProposedSegment] = []
    for raw_path, lang in raw_files:
        bounds = detect_candidate_segments(
            ffmpeg_bin,
            raw_path,
            noise_db=noise_db,
            silence_s=effective_silence_s,
        )
        per_file_counts[raw_path.name] = len(bounds)
        for s_r, e_r in bounds:
            proposed.append(
                _ProposedSegment(
                    raw_path=raw_path,
                    source_file=raw_path.name,
                    language=lang,
                    start_s=s_r,
                    end_s=e_r,
                )
            )

    existing = _load_existing_draft(draft_path)
    splits = _assign_splits(proposed, existing)

    review_root.mkdir(parents=True, exist_ok=True)
    draft_path.parent.mkdir(parents=True, exist_ok=True)

    rows_to_write: list[dict[str, str]] = []
    errors: list[dict[str, str]] = []
    for seg, split_val in zip(proposed, splits, strict=True):
        start_str = f"{seg.start_s:.2f}"
        end_str = f"{seg.end_s:.2f}"
        preview_wav = review_root / f"{seg.raw_path.stem}_{start_str}-{end_str}.wav"
        convert_through_mulaw(
            ffmpeg_bin,
            seg.raw_path,
            preview_wav,
            start_s=seg.start_s,
            duration_s=seg.end_s - seg.start_s,
        )
        pcm = _read_wav_pcm16(preview_wav, target_rate=cfg.audio.stt_sample_rate)
        lang_hint: LanguageCode = seg.language  # type: ignore[assignment]
        draft_text, clip_error = await _transcribe_with_retry(
            cfg=cfg,
            call_id=f"draft-{seg.raw_path.stem}-{start_str}-{end_str}",
            vocab=domain_terms,
            lang_hint=lang_hint,
            pcm=pcm,
            realtime_pace=realtime_pace,
        )
        if clip_error is not None:
            errors.append({"preview": preview_wav.name, "error": clip_error})
            print(f"WARNING [{preview_wav.name}]: {clip_error}")

        key = (seg.source_file, start_str, end_str)
        prev = existing.get(key, {})
        rows_to_write.append(
            {
                "source_file": seg.source_file,
                "start_s": start_str,
                "end_s": end_str,
                "language": seg.language,
                "draft_text": draft_text,
                "expected_text": prev.get("expected_text", ""),
                "split": split_val,
                "speaker_id": prev.get("speaker_id") or "spk01",
                "gender": prev.get("gender") or "unknown",
                "noise_level": prev.get("noise_level") or "quiet",
                "reviewed": prev.get("reviewed", ""),
            }
        )

    _write_draft_csv(draft_path, rows_to_write)

    return {
        "cuts_draft_csv": str(draft_path),
        "review_dir": str(review_root),
        "per_file": per_file_counts,
        "total_segments": len(rows_to_write),
        "work_segments": sum(1 for r in rows_to_write if r["split"] == "work"),
        "locked_segments": sum(1 for r in rows_to_write if r["split"] == "locked"),
        "errors": errors,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Propose 3-12s speech cuts via ffmpeg silencedetect and draft STT transcripts."
    )
    parser.add_argument("--raw-dir", default="data/recordings/raw")
    parser.add_argument("--review-dir", default="data/testsets/_review")
    parser.add_argument("--cuts-draft-csv", default="data/testsets/cuts_draft.csv")
    parser.add_argument("--config", default="config/agent.v1.yaml")
    parser.add_argument("--vocab", default="vocab/domain_terms.txt")
    parser.add_argument("--noise-db", type=float, default=DEFAULT_NOISE_DB)
    parser.add_argument("--silence-s", type=float, default=None)
    parser.add_argument(
        "--realtime-pace",
        action="store_true",
        help="Stream preview audio at real-time pace instead of fast chunks.",
    )
    args = parser.parse_args()

    summary = asyncio.run(
        propose_cuts(
            raw_dir=args.raw_dir,
            review_dir=args.review_dir,
            cuts_draft_csv=args.cuts_draft_csv,
            config_path=args.config,
            vocab_file=args.vocab,
            noise_db=args.noise_db,
            silence_s=args.silence_s,
            realtime_pace=args.realtime_pace,
        )
    )
    print(f"Draft CSV written to {summary['cuts_draft_csv']}")
    print(f"Preview WAVs written to {summary['review_dir']}")
    for filename, count in summary["per_file"].items():
        print(f"  - {filename}: {count} segments")
    print(
        f"Total proposed={summary['total_segments']} "
        f"(work={summary['work_segments']}, locked={summary['locked_segments']}, "
        f"errors={len(summary['errors'])})"
    )


if __name__ == "__main__":
    main()
