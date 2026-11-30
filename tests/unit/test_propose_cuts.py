import csv
import math
import struct
import wave
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from core.models import LanguageCode, Transcript
from scripts.propose_cuts import DRAFTS_COLUMNS, propose_cuts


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


def _silence(seconds: float, sample_rate: int = 16000) -> list[int]:
    return [0] * round(seconds * sample_rate)


async def test_propose_cuts_silencedetect_exports_previews_transcribes_and_splits_70_30(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    raw_dir = tmp_path / "raw"
    review_dir = tmp_path / "testsets" / "_review"
    draft_csv = tmp_path / "testsets" / "cuts_draft.csv"

    # hi_01: 2.0s speech (skipped <3s) + 3 speech stretches in [3s, 12s]
    hi_samples = (
        _tone(2.0)
        + _silence(1.0)
        + _tone(4.0)
        + _silence(1.0)
        + _tone(5.0)
        + _silence(1.0)
        + _tone(3.5)
        + _silence(0.5)
    )
    # te_01: 3 speech stretches in [3s, 12s]
    te_samples = (
        _tone(4.5)
        + _silence(1.0)
        + _tone(4.0)
        + _silence(1.0)
        + _tone(3.5)
        + _silence(0.5)
    )
    _write_pcm16_wav(raw_dir / "hi_01.wav", hi_samples)
    _write_pcm16_wav(raw_dir / "te_01.wav", te_samples)
    raw_snapshots = {p.name: p.read_bytes() for p in raw_dir.iterdir()}

    opened_hints: list[tuple[str, LanguageCode | None]] = []

    class _ScriptedSTT:
        version = "saaras:v4"

        def __init__(self) -> None:
            self._lang: LanguageCode | None = None

        async def open(
            self, call_id: str, vocab: list[str], lang_hint: LanguageCode | None
        ) -> None:
            self._lang = lang_hint
            opened_hints.append((call_id, lang_hint))

        async def send_audio(self, pcm: bytes) -> None:
            return None

        async def end_audio(self) -> None:
            return None

        async def results(self) -> AsyncIterator[Transcript]:
            if self._lang == "hi":
                yield Transcript("नमस्ते सर, स्वर्गसीमा ऑफिस", True, 0.95, "hi", [])
            else:
                yield Transcript("నమస్తే అండి, స్వర్గసీమ ఆఫీస్", True, 0.95, "te", [])

        async def close(self) -> None:
            return None

    monkeypatch.setattr("scripts.propose_cuts.create_stt", lambda cfg: _ScriptedSTT())

    summary = await propose_cuts(
        raw_dir=raw_dir,
        review_dir=review_dir,
        cuts_draft_csv=draft_csv,
        config_path="config/agent.v1.yaml",
    )

    assert summary["per_file"] == {"hi_01.wav": 3, "te_01.wav": 3}
    assert summary["total_segments"] == 6

    # Raw files must remain unmodified.
    for name, expected_bytes in raw_snapshots.items():
        assert (raw_dir / name).read_bytes() == expected_bytes

    assert draft_csv.exists()
    with draft_csv.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        assert reader.fieldnames == list(DRAFTS_COLUMNS)
        rows = list(reader)
    assert len(rows) == 6

    for row in rows:
        dur = float(row["end_s"]) - float(row["start_s"])
        assert 3.0 <= dur <= 12.0
        assert row["expected_text"] == ""
        assert row["reviewed"] == ""
        assert row["split"] in ("work", "locked")
        assert row["speaker_id"] == "spk01"
        assert row["gender"] == "unknown"
        assert row["noise_level"] == "quiet"
        stem = Path(row["source_file"]).stem
        preview_wav = review_dir / f"{stem}_{row['start_s']}-{row['end_s']}.wav"
        assert preview_wav.exists()
        with wave.open(str(preview_wav), "rb") as wf:
            assert wf.getnchannels() == 1
            assert wf.getsampwidth() == 2
            assert wf.getframerate() == 8000

    hi_rows = [r for r in rows if r["language"] == "hi"]
    te_rows = [r for r in rows if r["language"] == "te"]
    assert all(r["draft_text"] == "नमस्ते सर, स्वर्गसीमा ऑफिस" for r in hi_rows)
    assert all(r["draft_text"] == "నమస్తే అండి, స్వర్గసీమ ఆఫీస్" for r in te_rows)
    # About 70/30 split per language (2 work, 1 locked out of 3).
    assert sum(1 for r in hi_rows if r["split"] == "work") == 2
    assert sum(1 for r in te_rows if r["split"] == "work") == 2

    first_splits = [(r["source_file"], r["start_s"], r["end_s"], r["split"]) for r in rows]

    # Re-running with existing draft preserves the fixed seed / existing split assignment.
    await propose_cuts(
        raw_dir=raw_dir,
        review_dir=review_dir,
        cuts_draft_csv=draft_csv,
        config_path="config/agent.v1.yaml",
    )
    with draft_csv.open("r", encoding="utf-8", newline="") as fh:
        second_rows = list(csv.DictReader(fh))
    second_splits = [
        (r["source_file"], r["start_s"], r["end_s"], r["split"]) for r in second_rows
    ]
    assert second_splits == first_splits


async def test_propose_cuts_splits_continuous_stretch_longer_than_12s(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    raw_dir = tmp_path / "raw"
    review_dir = tmp_path / "testsets" / "_review"
    draft_csv = tmp_path / "testsets" / "cuts_draft.csv"

    # Start a >12s stretch after t=14s with internal 0.3s pauses, plus a 14s continuous stretch.
    samples = (
        _silence(14.0)
        + _tone(5.0)
        + _silence(0.3)
        + _tone(5.0)
        + _silence(0.3)
        + _tone(5.0)
        + _silence(1.0)
        + _tone(14.0)
    )
    total_dur = len(samples) / 16000.0
    _write_pcm16_wav(raw_dir / "hinglish_01.wav", samples)

    class _EmptySTT:
        version = "saaras:v4"

        async def open(
            self, call_id: str, vocab: list[str], lang_hint: LanguageCode | None
        ) -> None:
            return None

        async def send_audio(self, pcm: bytes) -> None:
            return None

        async def end_audio(self) -> None:
            return None

        async def results(self) -> AsyncIterator[Transcript]:
            yield Transcript("hello shadnagar", True, 0.9, "hinglish", [])

        async def close(self) -> None:
            return None

    monkeypatch.setattr("scripts.propose_cuts.create_stt", lambda cfg: _EmptySTT())

    summary = await propose_cuts(
        raw_dir=raw_dir,
        review_dir=review_dir,
        cuts_draft_csv=draft_csv,
        config_path="config/agent.v1.yaml",
    )
    assert summary["per_file"]["hinglish_01.wav"] >= 4
    with draft_csv.open("r", encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    for row in rows:
        start_s = float(row["start_s"])
        end_s = float(row["end_s"])
        dur = end_s - start_s
        assert 0.0 <= start_s < end_s <= total_dur
        assert 3.0 <= dur <= 12.0
