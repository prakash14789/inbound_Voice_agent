import argparse
import csv
import math
import re
import shutil
import struct
import subprocess
import tempfile
import wave
from pathlib import Path
from typing import Any

SUPPORTED_LANGS: tuple[str, ...] = ("en", "hi", "hinglish", "te")
RAW_NAME_RE = re.compile(r"^(en|hi|hinglish|te)_(\d{2})\.[^.]+$")
MANIFEST_COLUMNS: list[str] = [
    "clip_id",
    "language",
    "speaker_id",
    "gender",
    "noise_level",
    "expected_text",
    "audio_path",
]


def find_ffmpeg() -> str:
    """Locate the ffmpeg executable or raise RuntimeError with install guidance."""
    path = shutil.which("ffmpeg")
    if path:
        return path
    for candidate in ("/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg"):
        if Path(candidate).exists():
            return candidate
    raise RuntimeError(
        "ffmpeg is not installed or not on PATH. Install with `brew install ffmpeg`."
    )


def analyze_wav(wav_path: Path) -> tuple[float, list[str]]:
    """Inspect a PCM16 WAV file and return duration in seconds plus quality warnings."""
    with wave.open(str(wav_path), "rb") as wf:
        rate = wf.getframerate()
        frames = wf.getnframes()
        pcm = wf.readframes(frames)

    duration_s = (frames / rate) if rate > 0 else 0.0
    warnings: list[str] = []
    if duration_s < 1.0:
        warnings.append(f"shorter than 1 s ({duration_s:.2f}s)")
    if duration_s > 15.0:
        warnings.append(f"longer than 15 s ({duration_s:.2f}s)")

    if not pcm:
        warnings.append("silent clip (no audio frames)")
        return duration_s, warnings

    samples = struct.unpack(f"<{len(pcm) // 2}h", pcm)
    peak = max(abs(s) for s in samples)
    rms = math.sqrt(sum(s * s for s in samples) / len(samples))
    # G.711 mu-law saturates around +-32124, so >= 32000 indicates clipped input.
    clipped_count = sum(1 for s in samples if abs(s) >= 32000)

    if peak == 0 or rms < 50.0:
        warnings.append(f"silent clip (rms={rms:.1f}, peak={peak})")
    if clipped_count >= 5 or (clipped_count / len(samples)) >= 0.001:
        warnings.append(f"clipped (distorted) audio ({clipped_count} samples >= 32000)")

    return duration_s, warnings


def _format_seconds(value: float) -> str:
    formatted = f"{value:.6f}".rstrip("0").rstrip(".")
    return formatted or "0"


def convert_through_mulaw(
    ffmpeg_bin: str,
    raw_file: Path,
    out_wav: Path,
    *,
    start_s: float | None = None,
    duration_s: float | None = None,
) -> None:
    """Convert raw audio (or a time slice) through 8 kHz mono mu-law into 16-bit PCM WAV."""
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_mulaw = Path(tmp_dir) / "tmp.wav"
        pass1_cmd = [ffmpeg_bin, "-y", "-v", "error", "-i", str(raw_file)]
        if start_s is not None:
            pass1_cmd.extend(["-ss", _format_seconds(start_s)])
        if duration_s is not None:
            pass1_cmd.extend(["-t", _format_seconds(duration_s)])
        pass1_cmd.extend(
            [
                "-ar",
                "8000",
                "-ac",
                "1",
                "-c:a",
                "pcm_mulaw",
                "-f",
                "wav",
                str(tmp_mulaw),
            ]
        )
        subprocess.run(pass1_cmd, check=True)
        subprocess.run(
            [
                ffmpeg_bin,
                "-y",
                "-v",
                "error",
                "-i",
                str(tmp_mulaw),
                "-c:a",
                "pcm_s16le",
                str(out_wav),
            ],
            check=True,
        )


_analyze_wav = analyze_wav
_convert_through_mulaw = convert_through_mulaw


def prepare_testset(
    *,
    raw_dir: str | Path = "data/recordings/raw",
    scripts_dir: str | Path = "data/testsets/scripts",
    testset_dir: str | Path = "data/testsets",
) -> dict[str, Any]:
    """Convert raw recordings through mu-law to 8kHz mono PCM16 WAVs and write manifest.csv files."""
    ffmpeg_bin = find_ffmpeg()
    raw_root = Path(raw_dir)
    scripts_root = Path(scripts_dir)
    out_root = Path(testset_dir)

    if not raw_root.exists():
        raise FileNotFoundError(f"Raw recordings directory does not exist: {raw_root}")

    clips_by_lang: dict[str, list[tuple[int, Path]]] = {lang: [] for lang in SUPPORTED_LANGS}
    for entry in sorted(raw_root.iterdir()):
        if not entry.is_file():
            continue
        match = RAW_NAME_RE.match(entry.name)
        if not match:
            continue
        lang, num_str = match.group(1), match.group(2)
        num = int(num_str)
        if 1 <= num <= 10:
            clips_by_lang[lang].append((num, entry))

    # Validate script line counts before converting any files.
    scripts_by_lang: dict[str, list[str]] = {}
    for lang in SUPPORTED_LANGS:
        clips = sorted(clips_by_lang[lang], key=lambda item: item[0])
        clips_by_lang[lang] = clips
        script_path = scripts_root / f"{lang}.txt"
        lines = (
            [
                line.strip()
                for line in script_path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            if script_path.exists()
            else []
        )
        if len(lines) != len(clips):
            raise ValueError(
                f"{lang}: found {len(clips)} clips in {raw_root}, "
                f"but {len(lines)} script lines in {script_path}"
            )
        scripts_by_lang[lang] = lines

    summary: dict[str, Any] = {}
    for lang in SUPPORTED_LANGS:
        clips = clips_by_lang[lang]
        lines = scripts_by_lang[lang]
        found_nums = {num for num, _ in clips}
        missing_nums = [f"{n:02d}" for n in range(1, 11) if n not in found_nums]

        lang_out_dir = out_root / lang
        lang_out_dir.mkdir(parents=True, exist_ok=True)
        manifest_path = lang_out_dir / "manifest.csv"

        clip_reports: list[dict[str, Any]] = []
        with manifest_path.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(
                fh,
                fieldnames=MANIFEST_COLUMNS,
                quoting=csv.QUOTE_MINIMAL,
            )
            writer.writeheader()
            for (num, raw_path), expected_text in zip(clips, lines, strict=True):
                clip_id = f"{lang}_{num:02d}"
                out_wav = lang_out_dir / f"{clip_id}.wav"
                _convert_through_mulaw(ffmpeg_bin, raw_path, out_wav)
                duration_s, warnings = _analyze_wav(out_wav)
                rel_audio = str(out_wav)
                writer.writerow(
                    {
                        "clip_id": clip_id,
                        "language": lang,
                        "speaker_id": "spk01",
                        "gender": "unknown",
                        "noise_level": "quiet",
                        "expected_text": expected_text,
                        "audio_path": rel_audio,
                    }
                )
                clip_reports.append(
                    {
                        "clip_id": clip_id,
                        "raw_file": str(raw_path),
                        "wav_file": str(out_wav),
                        "duration_s": round(duration_s, 2),
                        "warnings": warnings,
                    }
                )

        summary[lang] = {
            "clips_found": len(clips),
            "missing_numbers": missing_nums,
            "manifest_path": str(manifest_path),
            "clips": clip_reports,
        }

    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare 8kHz mu-law-roundtripped WAV test sets.")
    parser.add_argument("--raw-dir", default="data/recordings/raw")
    parser.add_argument("--scripts-dir", default="data/testsets/scripts")
    parser.add_argument("--testset-dir", default="data/testsets")
    args = parser.parse_args()

    summary = prepare_testset(
        raw_dir=args.raw_dir,
        scripts_dir=args.scripts_dir,
        testset_dir=args.testset_dir,
    )
    for lang in SUPPORTED_LANGS:
        info = summary[lang]
        print(
            f"[{lang}] clips_found={info['clips_found']} "
            f"missing={','.join(info['missing_numbers']) or 'none'} "
            f"manifest={info['manifest_path']}"
        )
        for clip in info["clips"]:
            warn_str = "; ".join(clip["warnings"]) if clip["warnings"] else "ok"
            print(f"  - {clip['clip_id']}: duration={clip['duration_s']:.2f}s ({warn_str})")


if __name__ == "__main__":
    main()
