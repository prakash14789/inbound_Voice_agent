import csv
import math
import struct
import wave
from pathlib import Path

import pytest

from scripts.cut_clips import CUTS_COLUMNS, cut_clips
from scripts.prepare_testset import MANIFEST_COLUMNS


def _write_pcm16_wav(path: Path, samples: list[int], sample_rate: int = 16000) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))


def _tone(seconds: float, sample_rate: int = 16000, amplitude: int = 7000) -> list[int]:
    n = round(seconds * sample_rate)
    return [int(amplitude * math.sin(2 * math.pi * 440 * i / sample_rate)) for i in range(n)]


def test_cut_clips_utf8_hindi_telugu_archives_full_calls_and_preserves_fixtures(
    tmp_path: Path,
) -> None:
    raw_dir = tmp_path / "raw"
    testset_dir = tmp_path / "testsets"
    cuts_csv = testset_dir / "cuts.csv"

    _write_pcm16_wav(raw_dir / "hi_01.wav", _tone(6.0))
    _write_pcm16_wav(raw_dir / "te_01.wav", _tone(5.0))
    _write_pcm16_wav(raw_dir / "hinglish_01.wav", _tone(4.0))
    raw_snapshots = {p.name: p.read_bytes() for p in raw_dir.iterdir()}

    # Pre-existing full-call files and fixture to preserve.
    old_hi_wav = testset_dir / "hi" / "hi_01.wav"
    _write_pcm16_wav(old_hi_wav, _tone(1.0, sample_rate=8000), sample_rate=8000)
    old_hi_bytes = old_hi_wav.read_bytes()
    old_hi_manifest = testset_dir / "hi" / "manifest.csv"
    old_hi_manifest.write_text("clip_id,expected_text\nhi_01,full call\n", encoding="utf-8")

    fixture_wav = testset_dir / "_fixtures" / "stt_short.wav"
    _write_pcm16_wav(fixture_wav, _tone(0.5, sample_rate=8000), sample_rate=8000)
    fixture_bytes = fixture_wav.read_bytes()

    hi_work = "नमस्ते सर, स्वर्गसीमा ऑफिस से बोल रही हूँ।"
    hi_locked = "कीमत एक लाख है, गचीबोवली में।"
    te_work = "నమస్తే అండి, స్వర్గసీమ ఆఫీస్ నుంచి మాట్లాడుతున్నాను."
    hinglish_work = "Hello सर, Shadnagar के पास 150 square yards प्लॉट है।"

    with cuts_csv.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(CUTS_COLUMNS))
        writer.writeheader()
        writer.writerow(
            {
                "source_file": "hi_01.wav",
                "start_s": "0.5",
                "end_s": "2.5",
                "language": "hi",
                "expected_text": hi_work,
                "split": "work",
                "speaker_id": "",
                "gender": "",
                "noise_level": "",
            }
        )
        writer.writerow(
            {
                "source_file": "hi_01.wav",
                "start_s": "3.0",
                "end_s": "4.5",
                "language": "hi",
                "expected_text": hi_locked,
                "split": "locked",
                "speaker_id": "agent01",
                "gender": "f",
                "noise_level": "some",
            }
        )
        writer.writerow(
            {
                "source_file": "te_01.wav",
                "start_s": "1.0",
                "end_s": "3.5",
                "language": "te",
                "expected_text": te_work,
                "split": "work",
                "speaker_id": "cust01",
                "gender": "m",
                "noise_level": "quiet",
            }
        )
        writer.writerow(
            {
                "source_file": "hinglish_01.wav",
                "start_s": "0.25",
                "end_s": "2.25",
                "language": "hinglish",
                "expected_text": hinglish_work,
                "split": "work",
                "speaker_id": "agent02",
                "gender": "f",
                "noise_level": "noisy",
            }
        )

    summary = cut_clips(cuts_csv=cuts_csv, raw_dir=raw_dir, testset_dir=testset_dir)

    # Raw files and fixtures are untouched.
    for name, expected_bytes in raw_snapshots.items():
        assert (raw_dir / name).read_bytes() == expected_bytes
    assert fixture_wav.read_bytes() == fixture_bytes

    # Pre-existing full-call files were archived without deletion.
    assert (testset_dir / "_full_calls" / "hi" / "hi_01.wav").read_bytes() == old_hi_bytes
    assert (testset_dir / "_full_calls" / "hi" / "manifest.csv").exists()

    expected_cols = [*MANIFEST_COLUMNS, "split"]

    with (testset_dir / "hi" / "manifest.csv").open("r", encoding="utf-8", newline="") as fh:
        hi_reader = csv.DictReader(fh)
        assert hi_reader.fieldnames == expected_cols
        hi_rows = list(hi_reader)
    assert len(hi_rows) == 2
    assert hi_rows[0]["clip_id"] == "hi_01"
    assert hi_rows[0]["expected_text"] == hi_work
    assert hi_rows[0]["split"] == "work"
    assert hi_rows[0]["speaker_id"] == "spk01"
    assert hi_rows[0]["gender"] == "unknown"
    assert hi_rows[0]["noise_level"] == "quiet"
    assert hi_rows[1]["clip_id"] == "hi_02"
    assert hi_rows[1]["expected_text"] == hi_locked
    assert hi_rows[1]["split"] == "locked"
    assert hi_rows[1]["speaker_id"] == "agent01"

    with (testset_dir / "te" / "manifest.csv").open("r", encoding="utf-8", newline="") as fh:
        te_rows = list(csv.DictReader(fh))
    assert len(te_rows) == 1
    assert te_rows[0]["clip_id"] == "te_01"
    assert te_rows[0]["expected_text"] == te_work
    assert te_rows[0]["split"] == "work"

    with (testset_dir / "hinglish" / "manifest.csv").open(
        "r", encoding="utf-8", newline=""
    ) as fh:
        hx_rows = list(csv.DictReader(fh))
    assert len(hx_rows) == 1
    assert hx_rows[0]["expected_text"] == hinglish_work

    for wav_rel, expected_dur in [
        ("hi/hi_01.wav", 2.0),
        ("hi/hi_02.wav", 1.5),
        ("te/te_01.wav", 2.5),
        ("hinglish/hinglish_01.wav", 2.0),
    ]:
        wav_path = testset_dir / wav_rel
        assert wav_path.exists()
        with wave.open(str(wav_path), "rb") as wf:
            assert wf.getnchannels() == 1
            assert wf.getsampwidth() == 2
            assert wf.getframerate() == 8000
            dur = wf.getnframes() / wf.getframerate()
            assert abs(dur - expected_dur) < 0.05

    assert summary["hi"]["clips_found"] == 2
    assert summary["hi"]["work_clips"] == 1
    assert summary["hi"]["locked_clips"] == 1


def test_cut_clips_warns_short_long_silent_clipped_and_empty_text(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    testset_dir = tmp_path / "testsets"
    cuts_csv = testset_dir / "cuts.csv"
    testset_dir.mkdir(parents=True, exist_ok=True)

    # 1s silence + 16.5s normal tone + 2s clipped square wave
    samples = (
        [0] * 16000
        + _tone(16.5, amplitude=5000)
        + [32767 if (i % 20) < 10 else -32768 for i in range(16000 * 2)]
    )
    _write_pcm16_wav(raw_dir / "en_01.wav", samples, sample_rate=16000)

    with cuts_csv.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(CUTS_COLUMNS[:6]))
        writer.writeheader()
        writer.writerow(
            {
                "source_file": "en_01.wav",
                "start_s": "0.0",
                "end_s": "0.5",
                "language": "en",
                "expected_text": "",
                "split": "work",
            }
        )
        writer.writerow(
            {
                "source_file": "en_01.wav",
                "start_s": "1.0",
                "end_s": "17.2",
                "language": "en",
                "expected_text": "long normal clip",
                "split": "work",
            }
        )
        writer.writerow(
            {
                "source_file": "en_01.wav",
                "start_s": "17.6",
                "end_s": "19.2",
                "language": "en",
                "expected_text": "loud clip",
                "split": "locked",
            }
        )

    summary = cut_clips(cuts_csv=cuts_csv, raw_dir=raw_dir, testset_dir=testset_dir)
    warns = {c["clip_id"]: c["warnings"] for c in summary["en"]["clips"]}
    assert any("shorter than 1 s" in w for w in warns["en_01"])
    assert any("silent" in w for w in warns["en_01"])
    assert any("empty expected_text" in w for w in warns["en_01"])
    assert any("longer than 15 s" in w for w in warns["en_02"])
    assert any("clipped" in w for w in warns["en_03"])


def test_cut_clips_validates_split_and_time_bounds(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    testset_dir = tmp_path / "testsets"
    cuts_csv = testset_dir / "cuts.csv"
    testset_dir.mkdir(parents=True, exist_ok=True)
    _write_pcm16_wav(raw_dir / "hi_01.wav", _tone(3.0))

    existing_wav = testset_dir / "hi" / "hi_01.wav"
    _write_pcm16_wav(existing_wav, _tone(1.0, sample_rate=8000), sample_rate=8000)

    cuts_csv.write_text(
        "source_file,start_s,end_s,language,expected_text,split\n"
        "hi_01.wav,2.0,1.0,hi,hello,work\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="end_s"):
        cut_clips(cuts_csv=cuts_csv, raw_dir=raw_dir, testset_dir=testset_dir)
    assert existing_wav.exists()

    cuts_csv.write_text(
        "source_file,start_s,end_s,language,expected_text,split\n"
        "hi_01.wav,0.0,1.5,hi,hello,invalid_split\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="split"):
        cut_clips(cuts_csv=cuts_csv, raw_dir=raw_dir, testset_dir=testset_dir)
    assert existing_wav.exists()
