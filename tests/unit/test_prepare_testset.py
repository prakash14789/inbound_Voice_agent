import csv
import math
import struct
import wave
from pathlib import Path

import pytest

from scripts.prepare_testset import MANIFEST_COLUMNS, prepare_testset


def _write_pcm16_wav(path: Path, samples: list[int], sample_rate: int = 16000) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))


def test_prepare_testset_manifest_roundtrip_utf8_hindi_and_telugu(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    scripts_dir = tmp_path / "scripts"
    testset_dir = tmp_path / "testsets"
    scripts_dir.mkdir(parents=True, exist_ok=True)

    tone = [int(8000 * math.sin(2 * math.pi * 440 * i / 16000)) for i in range(16000 * 2)]
    _write_pcm16_wav(raw_dir / "hi_01.wav", tone)
    _write_pcm16_wav(raw_dir / "te_01.wav", tone)
    _write_pcm16_wav(raw_dir / "hinglish_01.wav", tone)

    hi_line = "नमस्ते सर, स्वर्गसीमा ऑफिस से बोल रही हूँ।"
    te_line = "నమస్తే అండి, స్వర్గసీమ ఆఫీస్ నుంచి మాట్లాడుతున్నాను."
    hinglish_line = "Hello sir, Shadnagar ke paas plot hai, 150 square yards."

    (scripts_dir / "en.txt").write_text("", encoding="utf-8")
    (scripts_dir / "hi.txt").write_text(hi_line + "\n", encoding="utf-8")
    (scripts_dir / "te.txt").write_text(te_line + "\n", encoding="utf-8")
    (scripts_dir / "hinglish.txt").write_text(hinglish_line + "\n", encoding="utf-8")

    summary = prepare_testset(raw_dir=raw_dir, scripts_dir=scripts_dir, testset_dir=testset_dir)
    assert summary["hi"]["clips_found"] == 1
    assert summary["te"]["clips_found"] == 1
    assert summary["hinglish"]["clips_found"] == 1
    assert summary["en"]["clips_found"] == 0

    for lang, expected in [("hi", hi_line), ("te", te_line), ("hinglish", hinglish_line)]:
        manifest_path = testset_dir / lang / "manifest.csv"
        assert manifest_path.exists()
        with manifest_path.open("r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            assert reader.fieldnames == MANIFEST_COLUMNS
            rows = list(reader)
        assert len(rows) == 1
        row = rows[0]
        assert row["clip_id"] == f"{lang}_01"
        assert row["language"] == lang
        assert row["speaker_id"] == "spk01"
        assert row["gender"] == "unknown"
        assert row["noise_level"] == "quiet"
        assert row["expected_text"] == expected
        out_wav = testset_dir / lang / f"{lang}_01.wav"
        assert out_wav.exists()
        with wave.open(str(out_wav), "rb") as wf:
            assert wf.getnchannels() == 1
            assert wf.getsampwidth() == 2
            assert wf.getframerate() == 8000


def test_prepare_testset_stops_when_script_lines_mismatch_clips(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    scripts_dir = tmp_path / "scripts"
    testset_dir = tmp_path / "testsets"
    scripts_dir.mkdir(parents=True, exist_ok=True)

    tone = [int(6000 * math.sin(2 * math.pi * 440 * i / 8000)) for i in range(16000)]
    _write_pcm16_wav(raw_dir / "hi_01.wav", tone, sample_rate=8000)
    _write_pcm16_wav(raw_dir / "hi_02.wav", tone, sample_rate=8000)
    (scripts_dir / "hi.txt").write_text("केवल एक लाइन\n", encoding="utf-8")

    with pytest.raises(ValueError, match="hi.*2 clips.*1 script lines"):
        prepare_testset(raw_dir=raw_dir, scripts_dir=scripts_dir, testset_dir=testset_dir)


def test_prepare_testset_warns_short_long_silent_and_clipped_audio(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    scripts_dir = tmp_path / "scripts"
    testset_dir = tmp_path / "testsets"
    scripts_dir.mkdir(parents=True, exist_ok=True)

    # Clip 01: 0.5s silence (<1s and silent)
    _write_pcm16_wav(raw_dir / "en_01.wav", [0] * 4000, sample_rate=8000)
    # Clip 02: 16s normal tone (>15s)
    long_tone = [int(5000 * math.sin(2 * math.pi * 440 * i / 8000)) for i in range(8000 * 16)]
    _write_pcm16_wav(raw_dir / "en_02.wav", long_tone, sample_rate=8000)
    # Clip 03: 1.5s clipped square wave
    clipped = [32767 if (i % 20) < 10 else -32768 for i in range(8000 + 4000)]
    _write_pcm16_wav(raw_dir / "en_03.wav", clipped, sample_rate=8000)

    (scripts_dir / "en.txt").write_text("one\ntwo\nthree\n", encoding="utf-8")
    summary = prepare_testset(raw_dir=raw_dir, scripts_dir=scripts_dir, testset_dir=testset_dir)

    warnings_by_clip = {c["clip_id"]: c["warnings"] for c in summary["en"]["clips"]}
    assert any("shorter than 1 s" in w for w in warnings_by_clip["en_01"])
    assert any("silent" in w for w in warnings_by_clip["en_01"])
    assert any("longer than 15 s" in w for w in warnings_by_clip["en_02"])
    assert any("clipped" in w for w in warnings_by_clip["en_03"])
    assert summary["en"]["missing_numbers"] == ["04", "05", "06", "07", "08", "09", "10"]
