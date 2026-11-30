import csv
import json
import sys
import wave
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from core.models import LanguageCode, Transcript
from scripts.run_eval import (
    check_expected_script,
    compute_domain_term_error_rate,
    compute_wer,
    evaluate_testsets,
    recognised_swargaseema,
    write_modes_comparison_markdown,
    write_smoke_markdown,
)
from scripts.run_eval import (
    main as run_eval_main,
)


def _write_silence_wav(path: Path, sample_rate: int = 8000, samples: int = 800) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * samples)


def test_wer_and_domain_term_error_rate() -> None:
    assert compute_wer("hello what is the offer", "hello what is the offer") == 0.0
    assert compute_wer("one two three four", "one two five four") == 0.25

    terms = ["Swargaseema", "Sandalwood Valley"]
    expected, missed, err_rate = compute_domain_term_error_rate(
        references=[
            "Welcome to Swargaseema Sandalwood Valley plots.",
            "Swargaseema price details please.",
        ],
        hypotheses=[
            "Welcome to Swargaseema Sandal Wood Valley plots.",
            "Swargaseema price details please.",
        ],
        domain_terms=terms,
    )
    assert expected == 3  # Swargaseema x2, Sandalwood Valley x1
    assert missed == 1
    assert err_rate == 1 / 3


async def test_run_eval_writes_report_per_language_and_domain_terms(tmp_path: Path) -> None:
    testsets_dir = tmp_path / "testsets"
    vocab_file = tmp_path / "domain_terms.txt"
    vocab_file.write_text("Swargaseema\noffer\n", encoding="utf-8")

    # FakeSTT defaults to final text "hello, what is the offer?"
    for lang, ref_text in [
        ("en", "hello, what is the offer?"),
        ("hinglish", "hello swargaseema offer"),
    ]:
        clip = testsets_dir / lang / "clip1.wav"
        _write_silence_wav(clip)
        manifest = testsets_dir / lang / "manifest.csv"
        with manifest.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=["audio_path", "transcript"])
            writer.writeheader()
            writer.writerow({"audio_path": "clip1.wav", "transcript": ref_text})

    eval_dir = tmp_path / "evals"
    report_path, report = await evaluate_testsets(
        config_path="config/agent.dev.yaml",
        testset_dir=testsets_dir,
        vocab_file=vocab_file,
        eval_dir=eval_dir,
        provider_override="fake_stt",
        realtime_pace=False,
    )

    assert report_path.exists()
    saved = json.loads(report_path.read_text(encoding="utf-8"))
    assert saved["provider"] == "fake_stt"
    assert set(saved["per_language"].keys()) == {"en", "hinglish"}
    assert saved["per_language"]["en"]["wer"] == 0.0
    assert saved["per_language"]["hinglish"]["wer"] > 0.0
    # Reference has "offer" (en) + "swargaseema" & "offer" (hinglish) = 3 domain terms; hypothesis misses "swargaseema" once -> 1/3
    assert saved["domain_terms_total"] == 3
    assert saved["domain_terms_missed"] == 1
    assert saved["domain_term_error_rate"] == report["domain_term_error_rate"]


def test_script_mismatch_detection_and_smoke_markdown(tmp_path: Path) -> None:
    assert check_expected_script("te", "హలో నమస్తే") is None
    assert check_expected_script("hi", "नमस्ते सर") is None
    assert check_expected_script("hinglish", "namaste sir offer kya hai") is None

    mismatch = check_expected_script("hinglish", "नमस्ते सर offer")
    assert mismatch is not None
    assert "Devanagari" in mismatch

    mismatch_te = check_expected_script("te", "hello namaste")
    assert mismatch_te is not None
    assert "Telugu" in mismatch_te

    report = {
        "provider": "sarvam_saaras",
        "model": "saaras:v4",
        "timestamp": "2026-11-30T08:00:00+00:00",
        "per_language": {
            "hinglish": {
                "clips": 1,
                "scored_clips": 0,
                "wer": None,
                "script_mismatches": 1,
                "domain_term_error_rate": 0.0,
                "avg_first_partial_ms": 120.0,
                "avg_final_ms": 450.0,
            }
        },
        "clips": [
            {
                "clip_id": "hinglish_01",
                "language": "hinglish",
                "duration_s": 63.07,
                "qualitative": True,
                "detected_language": "hi",
                "reference": "namaste sir",
                "hypothesis": "नमस्ते sir",
                "wer": None,
                "script_mismatch": "expected Roman script, got Devanagari",
                "first_partial_ms": 120.0,
                "final_ms": 450.0,
                "error": None,
            }
        ],
    }
    md_path = write_smoke_markdown(report, eval_dir=tmp_path / "evals", date_str="2026-11-30")
    assert md_path == tmp_path / "evals" / "2026-11-30" / "stt_smoke.md"
    content = md_path.read_text(encoding="utf-8")
    assert "hinglish_01" in content
    assert "qualitative, no score" in content
    assert "expected Roman script, got Devanagari" in content
    assert "| hinglish |" in content


async def test_run_eval_marks_clips_over_15s_as_qualitative_no_score(tmp_path: Path) -> None:
    testsets_dir = tmp_path / "testsets"
    vocab_file = tmp_path / "domain_terms.txt"
    vocab_file.write_text("Swargaseema\n", encoding="utf-8")

    # 16-second clip -> > 15s -> must NOT compute WER, must trim with ffmpeg -t 30 and mark qualitative
    clip = testsets_dir / "hinglish" / "hinglish_01.wav"
    _write_silence_wav(clip, sample_rate=8000, samples=8000 * 16)
    manifest = testsets_dir / "hinglish" / "manifest.csv"
    with manifest.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["clip_id", "language", "expected_text", "audio_path"])
        writer.writeheader()
        writer.writerow(
            {
                "clip_id": "hinglish_01",
                "language": "hinglish",
                "expected_text": "short summary line",
                "audio_path": str(clip),
            }
        )

    _, report = await evaluate_testsets(
        config_path="config/agent.dev.yaml",
        testset_dir=testsets_dir,
        vocab_file=vocab_file,
        eval_dir=tmp_path / "evals",
        provider_override="fake_stt",
        realtime_pace=False,
    )

    clip_rep = report["clips"][0]
    assert clip_rep["qualitative"] is True
    assert clip_rep["wer"] is None
    assert report["per_language"]["hinglish"]["scored_clips"] == 0
    assert report["per_language"]["hinglish"]["wer"] is None
    md_text = Path(report["smoke_markdown_path"]).read_text(encoding="utf-8")
    assert "qualitative, no score" in md_text


async def test_eval_mode_override_auto_lang_clips_and_modes_markdown(tmp_path: Path) -> None:
    testsets_dir = tmp_path / "testsets"
    vocab_file = tmp_path / "domain_terms.txt"
    vocab_file.write_text("Swargaseema\n", encoding="utf-8")

    for lang, clip_id in [("hinglish", "hinglish_01"), ("hinglish", "hinglish_02"), ("te", "te_03")]:
        clip = testsets_dir / lang / f"{clip_id}.wav"
        _write_silence_wav(clip)
        manifest = testsets_dir / lang / "manifest.csv"
        write_header = not manifest.exists()
        with manifest.open("a", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=["clip_id", "language", "expected_text", "audio_path"])
            if write_header:
                writer.writeheader()
            writer.writerow(
                {
                    "clip_id": clip_id,
                    "language": lang,
                    "expected_text": "Swargaseema",
                    "audio_path": str(clip),
                }
            )

    _, rep = await evaluate_testsets(
        config_path="config/agent.dev.yaml",
        testset_dir=testsets_dir,
        vocab_file=vocab_file,
        eval_dir=tmp_path / "evals",
        provider_override="fake_stt",
        mode_override="translit",
        auto_lang=True,
        clip_ids=["hinglish_01", "te_03"],
        write_smoke=False,
        realtime_pace=False,
        tag="test",
    )
    assert rep["mode"] == "translit"
    assert rep["auto_lang"] is True
    assert [c["clip_id"] for c in rep["clips"]] == ["hinglish_01", "te_03"]
    assert not (tmp_path / "evals" / "2026-11-30" / "stt_smoke.md").exists()

    assert recognised_swargaseema("స్వర్గసీమ office") == "Yes (స్వర్గసీమ)"
    assert recognised_swargaseema("स्वर्गसीमा office") == "Yes (स्वर्गसीमा)"
    assert recognised_swargaseema("Swargaseema office") == "Yes (Swargaseema)"
    assert recognised_swargaseema("Swargseema office") == "Yes (Swargseema)"
    assert recognised_swargaseema("hello world") == "No"

    md_path = write_modes_comparison_markdown(
        baseline=rep,
        translit=rep,
        auto_lid=rep,
        eval_dir=tmp_path / "evals",
        date_str="2026-11-30",
    )
    assert md_path == tmp_path / "evals" / "2026-11-30" / "stt_modes.md"
    text = md_path.read_text(encoding="utf-8")
    assert "hinglish_01" in text
    assert "te_03" in text
    assert "detected language" in text.lower()


async def test_run_eval_split_work_skips_locked_and_locked_warns_signoff(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    testsets_dir = tmp_path / "testsets"
    vocab_file = tmp_path / "domain_terms.txt"
    vocab_file.write_text("Swargaseema\nस्वर्गसीमा\nస్వర్గసీమ\n", encoding="utf-8")

    hi_work = "नमस्ते सर, स्वर्गसीमा ऑफिस"
    hi_locked = "कीमत उन्नीस लाख है"
    te_work = "హలో సర్ నమస్తే"
    te_locked = "స్వర్గసీమ ఆఫీస్ నుంచి మాట్లాడుతున్నాను"

    rows_by_lang = {
        "hi": [
            ("hi_01", hi_work, "work"),
            ("hi_02", hi_locked, "locked"),
        ],
        "te": [
            ("te_01", te_work, "work"),
            ("te_02", te_locked, "locked"),
        ],
    }

    for lang, items in rows_by_lang.items():
        manifest = testsets_dir / lang / "manifest.csv"
        manifest.parent.mkdir(parents=True, exist_ok=True)
        with manifest.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(
                fh,
                fieldnames=[
                    "clip_id",
                    "language",
                    "speaker_id",
                    "gender",
                    "noise_level",
                    "expected_text",
                    "audio_path",
                    "split",
                ],
            )
            writer.writeheader()
            for clip_id, text_val, split_val in items:
                wav = testsets_dir / lang / f"{clip_id}.wav"
                _write_silence_wav(wav, sample_rate=8000, samples=8000 * 2)
                writer.writerow(
                    {
                        "clip_id": clip_id,
                        "language": lang,
                        "speaker_id": "spk01",
                        "gender": "unknown",
                        "noise_level": "quiet",
                        "expected_text": text_val,
                        "audio_path": str(wav),
                        "split": split_val,
                    }
                )

    transcripts_by_call = {
        "eval-hi_01": (hi_work, "hi"),
        "eval-hi_02": (hi_locked, "hi"),
        "eval-te_01": (te_work, "te"),
        "eval-te_02": (te_locked, "te"),
    }
    opened_calls: list[str] = []

    class _ScriptedSTT:
        version = "scripted-1"

        def __init__(self) -> None:
            self._call_id = ""

        async def open(
            self,
            call_id: str,
            vocab: list[str],
            lang_hint: LanguageCode | None,
        ) -> None:
            self._call_id = call_id
            opened_calls.append(call_id)

        async def send_audio(self, pcm: bytes) -> None:
            return None

        async def end_audio(self) -> None:
            return None

        async def results(self) -> AsyncIterator[Transcript]:
            reply_text, lang = transcripts_by_call[self._call_id]
            yield Transcript(reply_text, True, 0.99, lang, [])

        async def close(self) -> None:
            return None

    monkeypatch.setattr("scripts.run_eval.create_stt", lambda cfg: _ScriptedSTT())

    # Default split (omitted -> work): locked clips must NOT be transcribed or scored.
    _, work_report = await evaluate_testsets(
        config_path="config/agent.dev.yaml",
        testset_dir=testsets_dir,
        vocab_file=vocab_file,
        eval_dir=tmp_path / "evals",
        provider_override="fake_stt",
        realtime_pace=False,
    )
    out_work = capsys.readouterr().out
    assert "sign-off" not in out_work.lower()
    assert opened_calls == ["eval-hi_01", "eval-te_01"]
    assert work_report["split"] == "work"
    assert work_report["warning"] is None
    assert [c["clip_id"] for c in work_report["clips"]] == ["hi_01", "te_01"]
    assert work_report["clips"][0]["reference"] == hi_work
    assert work_report["clips"][1]["reference"] == te_work
    assert work_report["per_language"]["hi"]["scored_clips"] == 1
    assert work_report["per_language"]["hi"]["wer"] == 0.0
    assert work_report["per_language"]["te"]["scored_clips"] == 1
    assert work_report["per_language"]["te"]["wer"] == 0.0

    # Explicit split="locked": runs ONLY locked clips and prints sign-off warning.
    opened_calls.clear()
    _, locked_report = await evaluate_testsets(
        config_path="config/agent.dev.yaml",
        testset_dir=testsets_dir,
        vocab_file=vocab_file,
        eval_dir=tmp_path / "evals",
        provider_override="fake_stt",
        split="locked",
        realtime_pace=False,
    )
    out_locked = capsys.readouterr().out
    assert "locked" in out_locked.lower()
    assert "sign-off" in out_locked.lower()
    assert opened_calls == ["eval-hi_02", "eval-te_02"]
    assert locked_report["split"] == "locked"
    assert locked_report["per_language"]["hi"]["scored_clips"] == 1
    assert locked_report["per_language"]["hi"]["wer"] == 0.0
    assert locked_report["per_language"]["te"]["scored_clips"] == 1
    assert locked_report["per_language"]["te"]["wer"] == 0.0
    smoke_md = Path(locked_report["smoke_markdown_path"]).read_text(encoding="utf-8")
    assert hi_locked in smoke_md
    assert te_locked in smoke_md
    assert hi_work not in smoke_md
    assert "sign-off" in smoke_md.lower()


def test_run_eval_cli_split_locked_prints_warning(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    testsets_dir = tmp_path / "testsets"
    vocab_file = tmp_path / "domain_terms.txt"
    vocab_file.write_text("Swargaseema\n", encoding="utf-8")

    wav = testsets_dir / "hi" / "hi_01.wav"
    _write_silence_wav(wav, sample_rate=8000, samples=1600)
    manifest = testsets_dir / "hi" / "manifest.csv"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    with manifest.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["clip_id", "language", "expected_text", "audio_path", "split"])
        writer.writeheader()
        writer.writerow(
            {
                "clip_id": "hi_01",
                "language": "hi",
                "expected_text": "नमस्ते सर",
                "audio_path": str(wav),
                "split": "locked",
            }
        )

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_eval.py",
            "--config",
            "config/agent.dev.yaml",
            "--testset-dir",
            str(testsets_dir),
            "--vocab",
            str(vocab_file),
            "--eval-dir",
            str(tmp_path / "evals"),
            "--provider",
            "fake_stt",
            "--split",
            "locked",
        ],
    )
    run_eval_main()
    out = capsys.readouterr().out
    assert "locked" in out.lower()
    assert "sign-off" in out.lower()
