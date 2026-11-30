import argparse
import asyncio
import csv
import json
import os
import re
import subprocess
import tempfile
import time
import wave
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from adapters.llm.fake import FakeLLM
from adapters.registry import (
    STT_ADAPTERS,
    create_llm,
    create_stt,
    create_transport,
    create_tts,
    create_turn_detector,
)
from adapters.stt.fake import FakeSTT
from adapters.turn.fake import FakeTurnDetector
from core.audio import resample_pcm16
from core.config import load_config
from core.errors import ProviderError
from core.models import LanguageCode, Transcript, TurnEvent, VoiceProfile
from core.orchestrator import Orchestrator
from core.session import Session
from core.trace import TraceWriter
from scripts.prepare_testset import find_ffmpeg

_PUNCT_RE = re.compile(r"[^\w\s]", re.UNICODE)
_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_TELUGU_RE = re.compile(r"[\u0C00-\u0C7F]")
_LATIN_RE = re.compile(r"[A-Za-z]")
_SWARGASEEMA_RE = re.compile(
    r"s[vw]arga?\s*s(?:ee|i)ma|स्वर्ग\s*सीमा?|స్వర్గ\s*సీమ\u0C3E?",
    re.IGNORECASE,
)


def _normalize_text(text: str) -> str:
    cleaned = _PUNCT_RE.sub(" ", text.lower())
    return " ".join(cleaned.split())


def _md_cell(value: object) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ").strip()


def compute_wer(reference: str, hypothesis: str) -> float:
    """Compute word error rate between normalized reference and hypothesis strings."""
    ref_words = _normalize_text(reference).split()
    hyp_words = _normalize_text(hypothesis).split()
    if not ref_words:
        return 0.0 if not hyp_words else 1.0

    prev = list(range(len(hyp_words) + 1))
    for i, r_word in enumerate(ref_words, start=1):
        curr = [i]
        for j, h_word in enumerate(hyp_words, start=1):
            cost = 0 if r_word == h_word else 1
            curr.append(min(curr[j - 1] + 1, prev[j] + 1, prev[j - 1] + cost))
        prev = curr
    return prev[-1] / len(ref_words)


def _describe_scripts(text: str) -> str:
    found: list[str] = []
    if _TELUGU_RE.search(text):
        found.append("Telugu")
    if _DEVANAGARI_RE.search(text):
        found.append("Devanagari")
    if _LATIN_RE.search(text):
        found.append("Roman")
    return "+".join(found) or "non-alphabetic"


def recognised_swargaseema(text: str) -> str:
    """Return whether company name Swargaseema appears in any script."""
    match = _SWARGASEEMA_RE.search(text)
    if match:
        return f"Yes ({match.group(0)})"
    return "No"


def _format_detected_langs(clip: dict[str, Any]) -> str:
    langs = clip.get("detected_languages") or []
    final_lang = clip.get("detected_language")
    if isinstance(langs, list) and len(langs) > 1:
        seq = ", ".join(str(x) for x in langs)
        return f"{final_lang} (seen: {seq})" if final_lang else f"seen: {seq}"
    if final_lang:
        return str(final_lang)
    if isinstance(langs, list) and langs:
        return ", ".join(str(x) for x in langs)
    return "none (None)"


def check_expected_script(language: str, hypothesis: str) -> str | None:
    """Return a mismatch description if hypothesis uses the wrong script for language."""
    if not hypothesis.strip():
        return None
    has_te = bool(_TELUGU_RE.search(hypothesis))
    has_hi = bool(_DEVANAGARI_RE.search(hypothesis))
    has_en = bool(_LATIN_RE.search(hypothesis))

    if language == "te" and not has_te:
        return f"expected Telugu script, got {_describe_scripts(hypothesis)}"
    if language == "hi" and not has_hi:
        return f"expected Devanagari script, got {_describe_scripts(hypothesis)}"
    if language == "hinglish" and (has_hi or has_te or not has_en):
        return f"expected Roman script, got {_describe_scripts(hypothesis)}"
    if language == "en" and (has_hi or has_te or not has_en):
        return f"expected Roman script, got {_describe_scripts(hypothesis)}"
    return None


def load_domain_terms(vocab_file: str | Path) -> list[str]:
    """Load non-empty domain terms from vocab/domain_terms.txt."""
    path = Path(vocab_file)
    if not path.exists():
        return []
    return [
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def compute_domain_term_error_rate(
    references: list[str],
    hypotheses: list[str],
    domain_terms: list[str],
) -> tuple[int, int, float]:
    """Return (expected_occurrences, missed_occurrences, error_rate) across domain terms."""
    norm_terms = [t for t in (_normalize_text(term) for term in domain_terms) if t]
    expected_total = 0
    missed_total = 0

    for ref, hyp in zip(references, hypotheses, strict=True):
        norm_ref = f" {_normalize_text(ref)} "
        norm_hyp = f" {_normalize_text(hyp)} "
        for term in norm_terms:
            needle = f" {term} "
            ref_count = norm_ref.count(needle)
            if ref_count == 0:
                continue
            hyp_count = norm_hyp.count(needle)
            expected_total += ref_count
            if hyp_count < ref_count:
                missed_total += ref_count - hyp_count

    rate = (missed_total / expected_total) if expected_total > 0 else 0.0
    return expected_total, missed_total, rate


def _wav_duration_s(wav_path: Path) -> float:
    with wave.open(str(wav_path), "rb") as wf:
        rate = wf.getframerate()
        return (wf.getnframes() / rate) if rate > 0 else 0.0


def _read_wav_pcm16(wav_path: Path, target_rate: int, *, max_seconds: int | None = None) -> bytes:
    if max_seconds is not None:
        ffmpeg_bin = find_ffmpeg()
        with tempfile.TemporaryDirectory() as tmp_dir:
            trimmed = Path(tmp_dir) / "trimmed.wav"
            subprocess.run(
                [
                    ffmpeg_bin,
                    "-y",
                    "-v",
                    "error",
                    "-t",
                    str(max_seconds),
                    "-i",
                    str(wav_path),
                    "-ar",
                    str(target_rate),
                    "-ac",
                    "1",
                    "-c:a",
                    "pcm_s16le",
                    str(trimmed),
                ],
                check=True,
            )
            with wave.open(str(trimmed), "rb") as wf:
                return wf.readframes(wf.getnframes())

    with wave.open(str(wav_path), "rb") as wf:
        if wf.getnchannels() != 1 or wf.getsampwidth() != 2:
            raise ValueError(f"Expected mono 16-bit PCM WAV at {wav_path}")
        src_rate = wf.getframerate()
        pcm = wf.readframes(wf.getnframes())
    return resample_pcm16(pcm, src_rate=src_rate, dst_rate=target_rate)


def _discover_manifests(testset_dir: Path) -> list[tuple[str, Path]]:
    manifests: list[tuple[str, Path]] = []
    if not testset_dir.exists():
        return manifests
    for child in sorted(testset_dir.iterdir()):
        manifest = child / "manifest.csv"
        if child.is_dir() and manifest.exists():
            manifests.append((child.name, manifest))
    return manifests


def _avg(values: list[float | None]) -> float | None:
    present = [v for v in values if v is not None]
    return round(sum(present) / len(present), 2) if present else None


async def _run_stt_clip(
    *,
    stt: Any,
    call_id: str,
    vocab: list[str],
    lang_hint: LanguageCode | None,
    pcm: bytes,
    sample_rate: int,
    chunk_ms: int,
    realtime_pace: bool,
) -> tuple[str, str | None, list[str], float | None, float | None, str | None]:
    """Stream PCM16 audio through STT, call end_audio(), and collect transcripts and timings."""
    first_partial_ms: float | None = None
    final_ms: float | None = None
    detected_language: str | None = None
    detected_languages: list[str] = []
    clip_error: str | None = None
    finals: list[str] = []
    partials: list[str] = []

    chunk_bytes = max(2, int(sample_rate * (chunk_ms / 1000.0)) * 2)
    pace_s = (chunk_ms / 1000.0) if realtime_pace else 0.0

    try:
        await stt.open(call_id=call_id, vocab=vocab, lang_hint=lang_hint)
        t0 = time.perf_counter()

        async def _stream_audio() -> None:
            for offset in range(0, len(pcm), chunk_bytes):
                await stt.send_audio(pcm[offset : offset + chunk_bytes])
                if pace_s > 0.0:
                    await asyncio.sleep(pace_s)
            await stt.end_audio()

        async def _collect_results() -> None:
            nonlocal first_partial_ms, final_ms, detected_language
            async for tr in stt.results():
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                if tr.language is not None:
                    detected_language = tr.language
                    if tr.language not in detected_languages:
                        detected_languages.append(tr.language)
                if tr.is_final:
                    finals.append(tr.text)
                    final_ms = elapsed_ms
                else:
                    partials.append(tr.text)
                    if first_partial_ms is None:
                        first_partial_ms = elapsed_ms

        await asyncio.gather(_stream_audio(), _collect_results())
    except ProviderError as exc:
        clip_error = f"{type(exc).__name__}: {exc}"
    finally:
        await stt.close()

    hypothesis = " ".join(finals).strip() or (partials[-1] if partials else "")
    return (
        hypothesis,
        detected_language,
        detected_languages,
        first_partial_ms,
        final_ms,
        clip_error,
    )


def write_smoke_markdown(
    report: dict[str, Any],
    *,
    eval_dir: str | Path = "evals",
    date_str: str | None = None,
) -> Path:
    """Write evals/<date>/stt_smoke.md with per-clip results and per-language summary."""
    day = date_str or datetime.now(UTC).strftime("%Y-%m-%d")
    out_path = Path(eval_dir) / day / "stt_smoke.md"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    lines = [
        f"# STT Smoke Evaluation ({day})",
        "",
        f"- **Provider**: `{report['provider']}`",
        f"- **Model**: `{report['model']}`",
        f"- **Split**: `{report.get('split', 'work')}`",
        f"- **Timestamp**: `{report['timestamp']}`",
    ]
    if report.get("warning"):
        lines.extend(["", f"> **Warning**: {report['warning']}"])
    lines.extend(
        [
            "",
            "## Per-Language Summary",
            "",
            "| Language | Clips | Scored | Avg WER | Script Mismatches | Domain Term Err | Avg First Partial (ms) | Avg Final (ms) |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )

    for lang, stats in report["per_language"].items():
        wer_str = f"{stats['wer']:.4f}" if stats.get("wer") is not None else "n/a"
        fp_str = (
            f"{stats['avg_first_partial_ms']:.2f}"
            if stats.get("avg_first_partial_ms") is not None
            else "n/a"
        )
        fn_str = f"{stats['avg_final_ms']:.2f}" if stats.get("avg_final_ms") is not None else "n/a"
        lines.append(
            f"| {lang} | {stats['clips']} | {stats.get('scored_clips', stats['clips'])} | "
            f"{wer_str} | {stats.get('script_mismatches', 0)} | "
            f"{stats.get('domain_term_error_rate', 0.0):.4f} | {fp_str} | {fn_str} |"
        )

    lines.extend(
        [
            "",
            "## Per-Clip Results",
            "",
            "| Clip ID | Language | Detected Lang | Script Check | Score / WER | First Partial (ms) | Final (ms) | Error | Expected Text | Transcript |",
            "| --- | --- | --- | --- | --- | ---: | ---: | --- | --- | --- |",
        ]
    )

    for clip in report["clips"]:
        script_cell = (
            f"WRONG ({clip['script_mismatch']})"
            if clip.get("script_mismatch")
            else ("ok" if clip.get("hypothesis") else "empty")
        )
        if clip.get("qualitative"):
            wer_cell = "qualitative, no score"
        elif clip.get("script_mismatch"):
            wer_cell = "script mismatch"
        elif clip.get("wer") is not None:
            wer_cell = f"{clip['wer']:.4f}"
        else:
            wer_cell = "n/a"
        fp_cell = f"{clip['first_partial_ms']:.2f}" if clip.get("first_partial_ms") is not None else "n/a"
        fn_cell = f"{clip['final_ms']:.2f}" if clip.get("final_ms") is not None else "n/a"
        det_cell = str(clip.get("detected_language") or "n/a")
        err_cell = _md_cell(clip.get("error") or "none")
        exp_clean = _md_cell(clip.get("reference", ""))
        hyp_clean = _md_cell(clip.get("hypothesis", ""))
        lines.append(
            f"| {clip.get('clip_id', '')} | {clip['language']} | {det_cell} | {script_cell} | "
            f"{wer_cell} | {fp_cell} | {fn_cell} | {err_cell} | {exp_clean} | {hyp_clean} |"
        )

    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_path


def _ordered_clip_ids(*reports: dict[str, Any]) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()
    for rep in reports:
        for clip in rep.get("clips", []):
            cid = str(clip.get("clip_id", ""))
            if cid and cid not in seen:
                seen.add(cid)
                ordered.append(cid)
    return ordered


def _clip_summary_fields(
    clip: dict[str, Any] | None, *, not_run_label: str
) -> tuple[str, str, str, str, str, str]:
    if clip is None:
        return not_run_label, "—", "—", "—", "—", "—"
    hyp = str(clip.get("hypothesis", ""))
    script = _describe_scripts(hyp) if hyp else "empty"
    swarga = recognised_swargaseema(hyp) if hyp else "No"
    det = _format_detected_langs(clip)
    fp = f"{clip['first_partial_ms']:.2f}" if clip.get("first_partial_ms") is not None else "n/a"
    fn = f"{clip['final_ms']:.2f}" if clip.get("final_ms") is not None else "n/a"
    err = str(clip.get("error") or "none")
    return hyp or "(empty)", script, swarga, det, f"{fp} / {fn}", err


def write_modes_comparison_markdown(
    *,
    baseline: dict[str, Any],
    translit: dict[str, Any],
    auto_lid: dict[str, Any],
    eval_dir: str | Path = "evals",
    date_str: str | None = None,
) -> Path:
    """Write evals/<date>/stt_modes.md comparing baseline, translit, and auto-LID runs."""
    day = date_str or datetime.now(UTC).strftime("%Y-%m-%d")
    out_path = Path(eval_dir) / day / "stt_modes.md"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    run_specs = [
        (
            "C (Baseline)",
            f"mode={baseline.get('mode', 'codemix')}, explicit language_code",
            {str(c.get("clip_id", "")): c for c in baseline.get("clips", [])},
            "not run",
        ),
        (
            "A (Translit)",
            f"mode={translit.get('mode', 'translit')}, explicit language_code",
            {str(c.get("clip_id", "")): c for c in translit.get("clips", [])},
            "not run (hinglish only)",
        ),
        (
            "B (Auto LID)",
            f"mode={auto_lid.get('mode', 'codemix')}, language_code=auto",
            {str(c.get("clip_id", "")): c for c in auto_lid.get("clips", [])},
            "not run (hinglish_01 & te_03 only)",
        ),
    ]
    all_ids = _ordered_clip_ids(baseline, translit, auto_lid)

    lines = [
        f"# STT Modes Comparison ({day})",
        "",
        (
            "- **Provider / Model**: "
            f"`{baseline.get('provider')}` / `{baseline.get('model')}`"
        ),
        (
            "- **Run C (Baseline)**: "
            f"`mode={baseline.get('mode', 'codemix')}`, explicit `language_code` per clip "
            "(`hi-IN` for `hi`/`hinglish`, `te-IN` for `te`)"
        ),
        (
            "- **Run A (`translit`)**: "
            f"`mode={translit.get('mode', 'translit')}`, explicit `language_code=hi-IN` "
            "(`hinglish` clips only)"
        ),
        (
            "- **Run B (Auto LID)**: "
            f"`mode={auto_lid.get('mode', 'codemix')}`, `language_code=auto` "
            "(`te_03` and `hinglish_01`)"
        ),
        "",
        "## Side-by-Side Overview",
        "",
        (
            "| Clip ID | Lang | C (Baseline) Script / Swargaseema | "
            "A (translit) Script / Swargaseema | B (auto LID) Script / Swargaseema | "
            "Detected Language (C / A / B) |"
        ),
        "| --- | --- | --- | --- | --- | --- |",
    ]

    for cid in all_ids:
        ref_clip = next((m[cid] for _, _, m, _ in run_specs if cid in m), {})
        lang = ref_clip.get("language", "")
        overview_cells: list[str] = []
        det_cells: list[str] = []
        for _, _, mapping, not_run_label in run_specs:
            clip = mapping.get(cid)
            if clip is None:
                overview_cells.append(not_run_label)
                det_cells.append("n/a")
            else:
                _, script, swarga, det, _, _ = _clip_summary_fields(clip, not_run_label=not_run_label)
                overview_cells.append(f"{script} / {swarga}")
                det_cells.append(det)
        lines.append(
            f"| {cid} | {lang} | {_md_cell(overview_cells[0])} | {_md_cell(overview_cells[1])} | "
            f"{_md_cell(overview_cells[2])} | {_md_cell(' / '.join(det_cells))} |"
        )

    lines.extend(["", "## Per-Clip Transcripts Side-by-Side", ""])
    for cid in all_ids:
        ref_clip = next((m[cid] for _, _, m, _ in run_specs if cid in m), {})
        lang = ref_clip.get("language", "")
        duration_s = ref_clip.get("duration_s", "")
        lines.extend(
            [
                f"### {cid} ({lang}, {duration_s}s)",
                "",
                (
                    "| Run | Params | Script | Swargaseema | Detected Language | "
                    "First Partial / Final (ms) | Error | Transcript |"
                ),
                "| --- | --- | --- | --- | --- | --- | --- | --- |",
            ]
        )
        for label, params, mapping, not_run_label in run_specs:
            hyp, script, swarga, det, timing, err = _clip_summary_fields(
                mapping.get(cid), not_run_label=not_run_label
            )
            lines.append(
                f"| {label} | `{params}` | {_md_cell(script)} | {_md_cell(swarga)} | "
                f"{_md_cell(det)} | {timing} | {_md_cell(err)} | {_md_cell(hyp)} |"
            )
        lines.append("")

    c_obs = ", ".join(
        f"{c.get('clip_id')}={_format_detected_langs(c)}" for c in baseline.get("clips", [])
    )
    a_obs = ", ".join(
        f"{c.get('clip_id')}={_format_detected_langs(c)}" for c in translit.get("clips", [])
    )
    b_obs = ", ".join(
        f"{c.get('clip_id')}={_format_detected_langs(c)}" for c in auto_lid.get("clips", [])
    )
    lines.extend(
        [
            "## Note on the `'detected language'` Field",
            "",
            (
                "- **C (`mode=codemix` with explicit `language_code`)**: Per Sarvam Realtime docs, "
                "`language` and `language_confidence` are only emitted in auto-detection mode. With "
                "explicit `language_code` (`hi-IN` or `te-IN`), the server omits `language` and "
                "`SarvamSTT` echoes the caller-supplied `lang_hint` as `Transcript.language`. "
                f"Observed: {c_obs or 'none'}."
            ),
            (
                "- **A (`mode=translit` with explicit `language_code=hi-IN`)**: `mode` changes final "
                "transcript formatting (Romanization on `transcript.final`), not language detection. "
                "Because `language_code=hi-IN` is still sent explicitly, the server omits `language` "
                f"and `SarvamSTT` returns `lang_hint` (`hinglish`). Observed: {a_obs or 'none'}."
            ),
            (
                "- **B (`language_code=auto`, `lang_hint=None`)**: Passing `language_code=auto` causes "
                "Sarvam to detect the spoken language dynamically and emit `language` on partials/finals "
                "(mapped by `SarvamSTT` to `en`, `hi`, `te`, or `None` if unmapped/omitted). Code-switched "
                "clips can emit multiple languages across messages, and `auto` cannot label `hinglish` "
                f"separately from `hi`/`en`. Observed: {b_obs or 'none'}."
            ),
        ]
    )

    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_path


async def evaluate_testsets(
    *,
    config_path: str | Path = "config/agent.dev.yaml",
    testset_dir: str | Path = "data/testsets",
    vocab_file: str | Path = "vocab/domain_terms.txt",
    eval_dir: str | Path = "evals",
    provider_override: str | None = None,
    mode_override: str | None = None,
    auto_lang: bool = False,
    clip_ids: list[str] | None = None,
    split: str = "work",
    write_smoke: bool = True,
    realtime_pace: bool = True,
    langs: list[str] | None = None,
    tag: str | None = None,
) -> tuple[Path, dict[str, Any]]:
    """Replay data/testsets/<lang>/manifest.csv through a registered STT adapter and write report."""
    if split not in ("work", "locked"):
        raise ValueError(f"Invalid split {split!r}: expected 'work' or 'locked'")

    warning_msg: str | None = None
    if split == "locked":
        warning_msg = (
            "WARNING: Evaluating 'locked' split — the locked set is reserved for sign-off only."
        )
        print(warning_msg)

    cfg = load_config(config_path)
    if provider_override is not None:
        cfg.stt.provider = provider_override
    if mode_override is not None:
        cfg.stt.mode = mode_override
    if cfg.stt.provider not in STT_ADAPTERS:
        raise KeyError(f"Unknown STT provider: {cfg.stt.provider!r}")

    domain_terms = load_domain_terms(vocab_file)
    manifests = _discover_manifests(Path(testset_dir))
    if langs is not None:
        allowed = set(langs)
        manifests = [(lang, path) for lang, path in manifests if lang in allowed]
    if not manifests:
        raise FileNotFoundError(f"No manifest.csv files found under {testset_dir}")

    clip_filter = set(clip_ids) if clip_ids is not None else None
    per_language: dict[str, dict[str, Any]] = {}
    all_refs: list[str] = []
    all_hyps: list[str] = []
    all_scored_wers: list[float] = []
    clip_reports: list[dict[str, Any]] = []

    for lang_name, manifest_path in manifests:
        lang_refs: list[str] = []
        lang_hyps: list[str] = []
        lang_scored_wers: list[float] = []
        lang_partial_delays: list[float | None] = []
        lang_final_delays: list[float | None] = []
        lang_mismatches = 0
        manifest_clip_count = 0

        with manifest_path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            for idx, row in enumerate(reader, start=1):
                raw_audio = row.get("audio_path") or row.get("file") or row.get("path") or ""
                reference = (
                    row.get("expected_text")
                    or row.get("transcript")
                    or row.get("reference")
                    or row.get("text")
                    or ""
                )
                row_lang = (row.get("language") or lang_name).strip()
                clip_id = (row.get("clip_id") or f"{row_lang}_{idx:02d}").strip()
                row_split = (row.get("split") or "").strip().lower()
                if row_split and row_split not in ("work", "locked"):
                    raise ValueError(
                        f"Clip {clip_id}: invalid split {row_split!r} in {manifest_path}"
                    )
                if split == "locked":
                    if row_split != "locked":
                        continue
                elif row_split == "locked":
                    continue
                if clip_filter is not None and clip_id not in clip_filter:
                    continue
                manifest_clip_count += 1
                lang_hint: LanguageCode | None = (
                    None
                    if auto_lang
                    else (
                        row_lang  # type: ignore[assignment]
                        if row_lang in ("en", "hi", "hinglish", "te")
                        else None
                    )
                )

                audio_path = Path(raw_audio)
                if not audio_path.exists() and not audio_path.is_absolute():
                    rel_to_manifest = manifest_path.parent / audio_path
                    if rel_to_manifest.exists():
                        audio_path = rel_to_manifest

                duration_s = _wav_duration_s(audio_path)
                qualitative = duration_s > 15.0
                pcm = _read_wav_pcm16(
                    audio_path,
                    target_rate=cfg.audio.stt_sample_rate,
                    max_seconds=30 if qualitative else None,
                )
                stt = create_stt(cfg)
                (
                    hypothesis,
                    detected_language,
                    detected_languages,
                    first_partial_ms,
                    final_ms,
                    clip_error,
                ) = await _run_stt_clip(
                    stt=stt,
                    call_id=f"eval-{clip_id}",
                    vocab=domain_terms,
                    lang_hint=lang_hint,
                    pcm=pcm,
                    sample_rate=cfg.audio.stt_sample_rate,
                    chunk_ms=cfg.audio.chunk_ms,
                    realtime_pace=realtime_pace,
                )

                script_mismatch = check_expected_script(row_lang, hypothesis)
                if script_mismatch is not None:
                    lang_mismatches += 1

                clip_wer: float | None
                if qualitative or script_mismatch is not None or clip_error is not None:
                    clip_wer = None
                else:
                    clip_wer = round(compute_wer(reference, hypothesis), 4)
                    lang_scored_wers.append(clip_wer)
                    all_scored_wers.append(clip_wer)
                    lang_refs.append(reference)
                    lang_hyps.append(hypothesis)
                    all_refs.append(reference)
                    all_hyps.append(hypothesis)

                lang_partial_delays.append(first_partial_ms)
                lang_final_delays.append(final_ms)
                clip_reports.append(
                    {
                        "clip_id": clip_id,
                        "language": row_lang,
                        "split": row_split or "work",
                        "duration_s": round(duration_s, 2),
                        "qualitative": qualitative,
                        "audio_path": str(audio_path),
                        "reference": reference,
                        "hypothesis": hypothesis,
                        "script": _describe_scripts(hypothesis) if hypothesis else "empty",
                        "swargaseema": recognised_swargaseema(hypothesis),
                        "detected_language": detected_language,
                        "detected_languages": detected_languages,
                        "wer": clip_wer,
                        "script_mismatch": script_mismatch,
                        "first_partial_ms": first_partial_ms,
                        "final_ms": final_ms,
                        "error": clip_error,
                    }
                )

        if manifest_clip_count == 0:
            continue
        lang_wer = (
            round(sum(lang_scored_wers) / len(lang_scored_wers), 4)
            if lang_scored_wers
            else (None if manifest_clip_count else 0.0)
        )
        t_exp, t_miss, t_rate = compute_domain_term_error_rate(lang_refs, lang_hyps, domain_terms)
        per_language[lang_name] = {
            "clips": manifest_clip_count,
            "scored_clips": len(lang_scored_wers),
            "wer": lang_wer,
            "script_mismatches": lang_mismatches,
            "domain_terms_total": t_exp,
            "domain_terms_missed": t_miss,
            "domain_term_error_rate": round(t_rate, 4),
            "avg_first_partial_ms": _avg(lang_partial_delays),
            "avg_final_ms": _avg(lang_final_delays),
        }

    overall_wer = (
        round(sum(all_scored_wers) / len(all_scored_wers), 4)
        if all_scored_wers
        else (None if all_refs else 0.0)
    )
    total_exp, total_miss, total_term_err = compute_domain_term_error_rate(
        all_refs, all_hyps, domain_terms
    )

    report: dict[str, Any] = {
        "provider": cfg.stt.provider,
        "model": cfg.stt.model,
        "mode": cfg.stt.mode,
        "auto_lang": auto_lang,
        "split": split,
        "warning": warning_msg,
        "timestamp": datetime.now(UTC).isoformat(),
        "overall_wer": overall_wer,
        "domain_terms_total": total_exp,
        "domain_terms_missed": total_miss,
        "domain_term_error_rate": round(total_term_err, 4),
        "per_language": per_language,
        "clips": clip_reports,
    }

    eval_out = Path(eval_dir)
    eval_out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    safe_tag = re.sub(r"[^A-Za-z0-9_-]+", "_", tag).strip("_") if tag else ""
    tag_part = f"_{safe_tag}" if safe_tag else ""
    report_path = eval_out / f"stt_eval_{cfg.stt.provider}{tag_part}_{stamp}.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    if write_smoke:
        smoke_path = write_smoke_markdown(report, eval_dir=eval_out)
        report["smoke_markdown_path"] = str(smoke_path)
    return report_path, report


async def run_fake_call(config_path: str, call_id: str) -> str:
    """Run a scripted 5-turn call using config/agent.dev.yaml and return the trace path."""
    cfg = load_config(config_path)
    voice_profile = VoiceProfile(
        provider=cfg.tts.provider,
        model=cfg.tts.model,
        speaker_id=cfg.tts.speaker_id,
        language=cfg.tts.language,
        sample_rate=cfg.tts.sample_rate,
        pace=cfg.tts.pace,
        pitch=cfg.tts.pitch,
        loudness=cfg.tts.loudness,
    )

    stt = create_stt(cfg)
    turn_detector = create_turn_detector(cfg)
    llm = create_llm(cfg)
    tts = create_tts(cfg)
    transport = create_transport(cfg)

    if isinstance(stt, FakeSTT):
        stt = FakeSTT(
            transcripts=[
                Transcript("Hello, Swargaseema?", True, 0.96, "en", []),
                Transcript("Offer kya chal raha hai?", True, 0.93, "hinglish", []),
                Transcript("Plot price kitna hai?", True, 0.91, "hinglish", []),
                Transcript("Site visit kab kar sakte hain?", True, 0.94, "hi", []),
                Transcript("Dhanyavaad, call back kar dijiye.", True, 0.97, "hi", []),
            ]
        )
    if isinstance(turn_detector, FakeTurnDetector):
        turn_detector = FakeTurnDetector(events=[TurnEvent.END_OF_TURN] * 5)
    if isinstance(llm, FakeLLM):
        llm = FakeLLM(
            responses=[
                "Namaste! Welcome to Swargaseema. How can I help you today?",
                "Let me check our active offers from verified records.",
                "Let me share the current plot pricing details with you.",
                "We can schedule a site visit on your preferred date.",
                "Thank you for calling Swargaseema. We will arrange a callback.",
            ]
        )

    tracer = TraceWriter()
    session = Session(call_id=call_id, voice_profile=voice_profile)
    orchestrator = Orchestrator(
        stt=stt,
        turn_detector=turn_detector,
        llm=llm,
        tts=tts,
        tracer=tracer,
    )
    await orchestrator.run_call(session, transport.receive_audio())
    return str(tracer.path_for(call_id))


def _load_dotenv(path: Path = Path(".env")) -> None:
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key and value:
            os.environ.setdefault(key, value)


def main() -> None:
    _load_dotenv()
    parser = argparse.ArgumentParser(description="Evaluate STT test sets or run a scripted call.")
    parser.add_argument("--config", default="config/agent.dev.yaml")
    parser.add_argument("--call-id", default="fake-call-001")
    parser.add_argument("--eval", action="store_true", help="Run STT evaluation on data/testsets.")
    parser.add_argument("--testset-dir", default="data/testsets")
    parser.add_argument("--vocab", default="vocab/domain_terms.txt")
    parser.add_argument("--eval-dir", default="evals")
    parser.add_argument("--provider", default=None, help="Override STT provider name from config.")
    parser.add_argument(
        "--mode",
        default=None,
        help="Override stt.mode from config (e.g. codemix, translit).",
    )
    parser.add_argument(
        "--auto-lang",
        action="store_true",
        help="Pass lang_hint=None so adapter uses automatic language detection.",
    )
    parser.add_argument(
        "--clips",
        nargs="+",
        default=None,
        help="Optional clip IDs to evaluate (e.g. --clips hinglish_01 te_03).",
    )
    parser.add_argument(
        "--no-smoke",
        action="store_true",
        help="Do not write or overwrite evals/<date>/stt_smoke.md.",
    )
    parser.add_argument(
        "--tag",
        default=None,
        help="Optional tag included in the eval JSON filename.",
    )
    parser.add_argument(
        "--langs",
        nargs="+",
        default=None,
        help="Optional language subdirectories to evaluate (e.g. --langs hi hinglish te).",
    )
    parser.add_argument(
        "--split",
        choices=["work", "locked"],
        default="work",
        help="Dataset split to evaluate (default: work). Pass locked only for sign-off.",
    )
    parser.add_argument(
        "--compare-modes",
        nargs=3,
        metavar=("BASELINE_JSON", "TRANSLIT_JSON", "AUTO_LID_JSON"),
        default=None,
        help="Write evals/<date>/stt_modes.md from three saved eval JSON reports.",
    )
    args = parser.parse_args()

    if args.compare_modes:
        baseline_rep = json.loads(Path(args.compare_modes[0]).read_text(encoding="utf-8"))
        translit_rep = json.loads(Path(args.compare_modes[1]).read_text(encoding="utf-8"))
        auto_lid_rep = json.loads(Path(args.compare_modes[2]).read_text(encoding="utf-8"))
        md_path = write_modes_comparison_markdown(
            baseline=baseline_rep,
            translit=translit_rep,
            auto_lid=auto_lid_rep,
            eval_dir=args.eval_dir,
        )
        print(f"Modes comparison written to {md_path}")
        return

    if (
        args.eval
        or args.provider is not None
        or args.mode is not None
        or args.auto_lang
        or args.split != "work"
    ):
        report_path, report = asyncio.run(
            evaluate_testsets(
                config_path=args.config,
                testset_dir=args.testset_dir,
                vocab_file=args.vocab,
                eval_dir=args.eval_dir,
                provider_override=args.provider,
                mode_override=args.mode,
                auto_lang=args.auto_lang,
                clip_ids=args.clips,
                split=args.split,
                write_smoke=not args.no_smoke,
                langs=args.langs,
                tag=args.tag,
            )
        )
        print(f"Eval report written to {report_path}")
        if report.get("smoke_markdown_path"):
            print(f"Smoke summary written to {report['smoke_markdown_path']}")
        print(
            json.dumps(
                {k: v for k, v in report.items() if k != "clips"},
                indent=2,
                ensure_ascii=False,
            )
        )
    else:
        trace_path = asyncio.run(run_fake_call(args.config, args.call_id))
        print(f"Trace written to {trace_path}")


if __name__ == "__main__":
    main()
