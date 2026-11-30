import argparse
import csv
from pathlib import Path
from typing import Any

from scripts.cut_clips import CUTS_COLUMNS, VALID_SPLITS
from scripts.prepare_testset import SUPPORTED_LANGS

REQUIRED_DRAFT_COLUMNS: tuple[str, ...] = (
    "source_file",
    "start_s",
    "end_s",
    "language",
    "draft_text",
    "expected_text",
    "split",
    "reviewed",
)


def finalize_cuts(
    *,
    draft_csv: str | Path = "data/testsets/cuts_draft.csv",
    cuts_csv: str | Path = "data/testsets/cuts.csv",
    copy_draft: bool = False,
) -> dict[str, Any]:
    """Write cuts.csv only from reviewed=='yes' rows with non-empty expected_text."""
    if copy_draft:
        raise ValueError(
            "Refusing to copy draft_text into expected_text automatically; "
            "expected_text must be verified and filled manually."
        )

    draft_path = Path(draft_csv)
    if not draft_path.exists():
        raise FileNotFoundError(f"Draft cuts CSV does not exist: {draft_path}")

    out_path = Path(cuts_csv)
    final_rows: list[dict[str, str]] = []
    per_language: dict[str, dict[str, int]] = {}
    total_rows = 0
    skipped_not_reviewed = 0
    skipped_empty_expected_text = 0

    with draft_path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        fieldnames = reader.fieldnames or []
        missing_cols = [col for col in REQUIRED_DRAFT_COLUMNS if col not in fieldnames]
        if missing_cols:
            raise ValueError(
                f"{draft_path}: missing required columns {', '.join(missing_cols)}"
            )

        for row_num, row in enumerate(reader, start=2):
            if not any((v or "").strip() for v in row.values()):
                continue
            total_rows += 1

            reviewed = (row.get("reviewed") or "").strip().lower()
            if reviewed != "yes":
                skipped_not_reviewed += 1
                continue

            expected_text = (row.get("expected_text") or "").strip()
            if not expected_text:
                skipped_empty_expected_text += 1
                print(
                    f"WARNING [row {row_num}]: reviewed='yes' but empty expected_text; "
                    "skipping (never copying draft_text)."
                )
                continue

            source_file = (row.get("source_file") or "").strip()
            if not source_file:
                raise ValueError(f"Row {row_num}: missing source_file")

            try:
                start_s = float((row.get("start_s") or "").strip())
                end_s = float((row.get("end_s") or "").strip())
            except ValueError as exc:
                raise ValueError(f"Row {row_num}: invalid start_s/end_s timestamps") from exc
            if start_s < 0 or end_s <= start_s:
                raise ValueError(
                    f"Row {row_num}: invalid time range start_s={start_s}, end_s={end_s}"
                )

            language = (row.get("language") or "").strip().lower()
            if language not in SUPPORTED_LANGS:
                raise ValueError(f"Row {row_num}: unsupported language {language!r}")

            split = (row.get("split") or "").strip().lower()
            if split not in VALID_SPLITS:
                raise ValueError(f"Row {row_num}: invalid split {split!r}")

            speaker_id = (row.get("speaker_id") or "").strip() or "spk01"
            gender = (row.get("gender") or "").strip() or "unknown"
            noise_level = (row.get("noise_level") or "").strip() or "quiet"

            final_rows.append(
                {
                    "source_file": source_file,
                    "start_s": (row.get("start_s") or "").strip(),
                    "end_s": (row.get("end_s") or "").strip(),
                    "language": language,
                    "expected_text": expected_text,
                    "split": split,
                    "speaker_id": speaker_id,
                    "gender": gender,
                    "noise_level": noise_level,
                }
            )
            stats = per_language.setdefault(language, {"total": 0, "work": 0, "locked": 0})
            stats["total"] += 1
            stats[split] += 1

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(CUTS_COLUMNS), quoting=csv.QUOTE_MINIMAL)
        writer.writeheader()
        writer.writerows(final_rows)

    return {
        "draft_csv": str(draft_path),
        "cuts_csv": str(out_path),
        "total_rows": total_rows,
        "finalized_rows": len(final_rows),
        "skipped_not_reviewed": skipped_not_reviewed,
        "skipped_empty_expected_text": skipped_empty_expected_text,
        "per_language": per_language,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Finalize reviewed cuts_draft.csv rows into data/testsets/cuts.csv."
    )
    parser.add_argument("--draft-csv", default="data/testsets/cuts_draft.csv")
    parser.add_argument("--cuts-csv", default="data/testsets/cuts.csv")
    parser.add_argument(
        "--copy-draft",
        "--auto-fill",
        action="store_true",
        dest="copy_draft",
        help="Unsupported: refused because expected_text must be verified manually.",
    )
    args = parser.parse_args()

    if args.copy_draft:
        parser.error(
            "Refusing to copy draft_text into expected_text automatically; "
            "fill expected_text manually."
        )

    summary = finalize_cuts(draft_csv=args.draft_csv, cuts_csv=args.cuts_csv)
    print(f"Finalized cuts written to {summary['cuts_csv']}")
    print(
        f"rows={summary['finalized_rows']}/{summary['total_rows']} "
        f"(skipped unreviewed={summary['skipped_not_reviewed']}, "
        f"skipped empty expected_text={summary['skipped_empty_expected_text']})"
    )
    for lang, stats in sorted(summary["per_language"].items()):
        print(f"  - [{lang}] total={stats['total']} (work={stats['work']}, locked={stats['locked']})")


if __name__ == "__main__":
    main()
