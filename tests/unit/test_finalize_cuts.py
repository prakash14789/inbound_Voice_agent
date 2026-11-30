import csv
import sys
from pathlib import Path

import pytest

from scripts.cut_clips import CUTS_COLUMNS
from scripts.finalize_cuts import finalize_cuts
from scripts.finalize_cuts import main as finalize_main
from scripts.propose_cuts import DRAFTS_COLUMNS


def test_finalize_cuts_only_writes_reviewed_yes_with_nonempty_expected_text(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    draft_csv = tmp_path / "cuts_draft.csv"
    cuts_csv = tmp_path / "cuts.csv"

    hi_text = "नमस्ते सर, स्वर्गसीमा ऑफिस से बोल रही हूँ।"
    te_text = "నమస్తే అండి, స్వర్గసీమ ఆఫీస్ నుంచి మాట్లాడుతున్నాను."

    with draft_csv.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(DRAFTS_COLUMNS))
        writer.writeheader()
        writer.writerow(
            {
                "source_file": "hi_01.mp3",
                "start_s": "1.00",
                "end_s": "5.50",
                "language": "hi",
                "draft_text": "draft hi",
                "expected_text": hi_text,
                "split": "work",
                "speaker_id": "",
                "gender": "",
                "noise_level": "",
                "reviewed": "yes",
            }
        )
        writer.writerow(
            {
                "source_file": "hi_01.mp3",
                "start_s": "7.00",
                "end_s": "11.00",
                "language": "hi",
                "draft_text": "अनदेखा ड्राफ्ट",
                "expected_text": "",
                "split": "locked",
                "speaker_id": "spk01",
                "gender": "unknown",
                "noise_level": "quiet",
                "reviewed": "",
            }
        )
        writer.writerow(
            {
                "source_file": "te_01.mp3",
                "start_s": "12.50",
                "end_s": "18.00",
                "language": "te",
                "draft_text": "draft te",
                "expected_text": te_text,
                "split": "locked",
                "speaker_id": "agent01",
                "gender": "f",
                "noise_level": "some",
                "reviewed": "Yes",
            }
        )
        writer.writerow(
            {
                "source_file": "hinglish_01.mp3",
                "start_s": "2.00",
                "end_s": "6.00",
                "language": "hinglish",
                "draft_text": "draft hx",
                "expected_text": "rejected row",
                "split": "work",
                "speaker_id": "spk01",
                "gender": "unknown",
                "noise_level": "quiet",
                "reviewed": "no",
            }
        )
        writer.writerow(
            {
                "source_file": "hinglish_02.mp3",
                "start_s": "3.00",
                "end_s": "8.00",
                "language": "hinglish",
                "draft_text": "must never auto copy",
                "expected_text": "   ",
                "split": "work",
                "speaker_id": "spk01",
                "gender": "unknown",
                "noise_level": "quiet",
                "reviewed": "yes",
            }
        )

    summary = finalize_cuts(draft_csv=draft_csv, cuts_csv=cuts_csv)
    out = capsys.readouterr().out
    assert "empty expected_text" in out.lower()
    assert summary["total_rows"] == 5
    assert summary["finalized_rows"] == 2
    assert summary["skipped_not_reviewed"] == 2
    assert summary["skipped_empty_expected_text"] == 1

    with cuts_csv.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        assert reader.fieldnames == list(CUTS_COLUMNS)
        rows = list(reader)

    assert len(rows) == 2
    assert rows[0]["source_file"] == "hi_01.mp3"
    assert rows[0]["expected_text"] == hi_text
    assert rows[0]["split"] == "work"
    assert rows[0]["speaker_id"] == "spk01"
    assert rows[0]["gender"] == "unknown"
    assert rows[0]["noise_level"] == "quiet"

    assert rows[1]["source_file"] == "te_01.mp3"
    assert rows[1]["expected_text"] == te_text
    assert rows[1]["split"] == "locked"
    assert rows[1]["speaker_id"] == "agent01"


def test_finalize_cuts_refuses_to_copy_draft_text_automatically(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    draft_csv = tmp_path / "cuts_draft.csv"
    cuts_csv = tmp_path / "cuts.csv"
    draft_csv.write_text(
        ",".join(DRAFTS_COLUMNS)
        + "\n"
        + "hi_01.mp3,0.0,4.0,hi,draft text,,work,spk01,unknown,quiet,yes\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="Refusing to copy draft_text"):
        finalize_cuts(draft_csv=draft_csv, cuts_csv=cuts_csv, copy_draft=True)

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "finalize_cuts.py",
            "--draft-csv",
            str(draft_csv),
            "--cuts-csv",
            str(cuts_csv),
            "--copy-draft",
        ],
    )
    with pytest.raises(SystemExit):
        finalize_main()
    assert not cuts_csv.exists()
