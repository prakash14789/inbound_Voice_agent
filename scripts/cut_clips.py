import argparse
import csv
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from scripts.prepare_testset import (
    MANIFEST_COLUMNS,
    SUPPORTED_LANGS,
    analyze_wav,
    convert_through_mulaw,
    find_ffmpeg,
)

CUTS_COLUMNS: tuple[str, ...] = (
    "source_file",
    "start_s",
    "end_s",
    "language",
    "expected_text",
    "split",
    "speaker_id",
    "gender",
    "noise_level",
)
REQUIRED_CUTS_COLUMNS: tuple[str, ...] = CUTS_COLUMNS[:6]
CUT_MANIFEST_COLUMNS: list[str] = [*MANIFEST_COLUMNS, "split"]
VALID_SPLITS: tuple[str, ...] = ("work", "locked")


@dataclass(frozen=True)
class _CutSpec:
    raw_path: Path
    source_file: str
    start_s: float
    end_s: float
    language: str
    expected_text: str
    split: str
    speaker_id: str
    gender: str
    noise_level: str


def _parse_float(raw_value: str | None, *, field: str, row_num: int) -> float:
    text = (raw_value or "").strip()
    if not text:
        raise ValueError(f"Row {row_num}: missing {field}")
    try:
        return float(text)
    except ValueError as exc:
        raise ValueError(f"Row {row_num}: invalid {field} {text!r}") from exc


def _resolve_raw_file(raw_root: Path, source_file: str, *, row_num: int) -> Path:
    name = source_file.strip()
    if not name:
        raise ValueError(f"Row {row_num}: missing source_file")
    candidate = (raw_root / name).resolve()
    raw_resolved = raw_root.resolve()
    if not candidate.is_relative_to(raw_resolved):
        raise ValueError(f"Row {row_num}: source_file must stay inside {raw_root}: {name!r}")
    if not candidate.is_file():
        raise FileNotFoundError(f"Row {row_num}: raw file not found: {candidate}")
    return candidate


def _parse_cuts(cuts_path: Path, raw_root: Path) -> list[_CutSpec]:
    if not cuts_path.exists():
        raise FileNotFoundError(f"Cuts CSV does not exist: {cuts_path}")
    if not raw_root.exists():
        raise FileNotFoundError(f"Raw recordings directory does not exist: {raw_root}")

    specs: list[_CutSpec] = []
    # Use utf-8-sig so both plain UTF-8 (Google Sheets) and UTF-8 with BOM (Excel) parse cleanly.
    with cuts_path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        fieldnames = reader.fieldnames or []
        missing_cols = [col for col in REQUIRED_CUTS_COLUMNS if col not in fieldnames]
        if missing_cols:
            raise ValueError(
                f"{cuts_path}: missing required columns {', '.join(missing_cols)}"
            )

        for row_num, row in enumerate(reader, start=2):
            if not any((val or "").strip() for val in row.values()):
                continue

            source_file = (row.get("source_file") or "").strip()
            raw_path = _resolve_raw_file(raw_root, source_file, row_num=row_num)
            start_s = _parse_float(row.get("start_s"), field="start_s", row_num=row_num)
            end_s = _parse_float(row.get("end_s"), field="end_s", row_num=row_num)
            if start_s < 0:
                raise ValueError(f"Row {row_num}: start_s must be >= 0 (got {start_s})")
            if end_s <= start_s:
                raise ValueError(
                    f"Row {row_num}: end_s ({end_s}) must be greater than start_s ({start_s})"
                )

            language = (row.get("language") or "").strip().lower()
            if language not in SUPPORTED_LANGS:
                raise ValueError(
                    f"Row {row_num}: unsupported language {language!r}; "
                    f"expected one of {', '.join(SUPPORTED_LANGS)}"
                )

            split = (row.get("split") or "").strip().lower()
            if split not in VALID_SPLITS:
                raise ValueError(
                    f"Row {row_num}: invalid split {split!r}; expected 'work' or 'locked'"
                )

            expected_text = (row.get("expected_text") or "").strip()
            speaker_id = (row.get("speaker_id") or "").strip() or "spk01"
            gender = (row.get("gender") or "").strip() or "unknown"
            noise_level = (row.get("noise_level") or "").strip() or "quiet"

            specs.append(
                _CutSpec(
                    raw_path=raw_path,
                    source_file=source_file,
                    start_s=start_s,
                    end_s=end_s,
                    language=language,
                    expected_text=expected_text,
                    split=split,
                    speaker_id=speaker_id,
                    gender=gender,
                    noise_level=noise_level,
                )
            )
    return specs


def _archive_existing_testsets(out_root: Path) -> int:
    """Move pre-existing per-language WAVs and manifest.csv files into _full_calls without deleting."""
    moved = 0
    archive_root = out_root / "_full_calls"
    superseded_root: Path | None = None

    for lang in SUPPORTED_LANGS:
        lang_dir = out_root / lang
        if not lang_dir.exists():
            continue
        for entry in sorted(lang_dir.iterdir()):
            if not entry.is_file():
                continue
            if entry.suffix != ".wav" and entry.name != "manifest.csv":
                continue
            dest = archive_root / lang / entry.name
            if dest.exists():
                if superseded_root is None:
                    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
                    superseded_root = archive_root / "_superseded" / stamp
                dest = superseded_root / lang / entry.name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(entry), str(dest))
            moved += 1
    return moved


def cut_clips(
    *,
    cuts_csv: str | Path = "data/testsets/cuts.csv",
    raw_dir: str | Path = "data/recordings/raw",
    testset_dir: str | Path = "data/testsets",
) -> dict[str, Any]:
    """Cut speech segments from raw audio per cuts.csv and rewrite per-language manifests."""
    ffmpeg_bin = find_ffmpeg()
    cuts_path = Path(cuts_csv)
    raw_root = Path(raw_dir)
    out_root = Path(testset_dir)

    specs = _parse_cuts(cuts_path, raw_root)
    archived_count = _archive_existing_testsets(out_root)

    specs_by_lang: dict[str, list[_CutSpec]] = {lang: [] for lang in SUPPORTED_LANGS}
    for spec in specs:
        specs_by_lang[spec.language].append(spec)

    summary: dict[str, Any] = {"archived_files": archived_count}
    for lang in SUPPORTED_LANGS:
        lang_specs = specs_by_lang[lang]
        lang_dir = out_root / lang
        lang_dir.mkdir(parents=True, exist_ok=True)
        manifest_path = lang_dir / "manifest.csv"

        clip_reports: list[dict[str, Any]] = []
        with manifest_path.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(
                fh,
                fieldnames=CUT_MANIFEST_COLUMNS,
                quoting=csv.QUOTE_MINIMAL,
            )
            writer.writeheader()
            for idx, spec in enumerate(lang_specs, start=1):
                clip_id = f"{lang}_{idx:02d}"
                out_wav = lang_dir / f"{clip_id}.wav"
                convert_through_mulaw(
                    ffmpeg_bin,
                    spec.raw_path,
                    out_wav,
                    start_s=spec.start_s,
                    duration_s=spec.end_s - spec.start_s,
                )
                duration_s, warnings = analyze_wav(out_wav)
                if not spec.expected_text:
                    warnings.append("empty expected_text")
                if warnings:
                    print(f"WARNING [{clip_id}]: {'; '.join(warnings)}")

                writer.writerow(
                    {
                        "clip_id": clip_id,
                        "language": lang,
                        "speaker_id": spec.speaker_id,
                        "gender": spec.gender,
                        "noise_level": spec.noise_level,
                        "expected_text": spec.expected_text,
                        "audio_path": str(out_wav),
                        "split": spec.split,
                    }
                )
                clip_reports.append(
                    {
                        "clip_id": clip_id,
                        "source_file": spec.source_file,
                        "start_s": spec.start_s,
                        "end_s": spec.end_s,
                        "split": spec.split,
                        "wav_file": str(out_wav),
                        "duration_s": round(duration_s, 2),
                        "warnings": warnings,
                    }
                )

        summary[lang] = {
            "clips_found": len(clip_reports),
            "work_clips": sum(1 for c in clip_reports if c["split"] == "work"),
            "locked_clips": sum(1 for c in clip_reports if c["split"] == "locked"),
            "manifest_path": str(manifest_path),
            "clips": clip_reports,
        }

    return summary


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Cut labeled segments from raw recordings into 8kHz PCM16 WAV test sets."
    )
    parser.add_argument("--cuts-csv", default="data/testsets/cuts.csv")
    parser.add_argument("--raw-dir", default="data/recordings/raw")
    parser.add_argument("--testset-dir", default="data/testsets")
    args = parser.parse_args()

    summary = cut_clips(
        cuts_csv=args.cuts_csv,
        raw_dir=args.raw_dir,
        testset_dir=args.testset_dir,
    )
    print(f"Archived full-call files moved to _full_calls/: {summary['archived_files']}")
    for lang in SUPPORTED_LANGS:
        info = summary[lang]
        print(
            f"[{lang}] clips={info['clips_found']} "
            f"(work={info['work_clips']}, locked={info['locked_clips']}) "
            f"manifest={info['manifest_path']}"
        )
        for clip in info["clips"]:
            warn_str = "; ".join(clip["warnings"]) if clip["warnings"] else "ok"
            print(
                f"  - {clip['clip_id']} [{clip['split']}]: "
                f"duration={clip['duration_s']:.2f}s ({warn_str})"
            )


if __name__ == "__main__":
    main()
