import re
from pathlib import Path

FORBIDDEN_PATTERNS = [
    re.compile(r"\bsaaras-[\w-]+", re.IGNORECASE),
    re.compile(r"\bbulbul-[\w-]+", re.IGNORECASE),
    re.compile(r"\bgpt-[\w-]+", re.IGNORECASE),
    re.compile(r"\bclaude-[\w-]+", re.IGNORECASE),
    re.compile(r"\bgemini-[\w-]+", re.IGNORECASE),
    re.compile(r"\bnova-[\w-]+", re.IGNORECASE),
]


def test_core_has_no_hardcoded_model_names_or_voice_ids() -> None:
    core_dir = Path("core")
    violations: list[str] = []

    for py_file in sorted(core_dir.rglob("*.py")):
        text = py_file.read_text(encoding="utf-8")
        for pattern in FORBIDDEN_PATTERNS:
            for match in pattern.findall(text):
                violations.append(f"{py_file}: {match}")

    assert not violations, f"Hardcoded model/voice identifiers in core/: {violations}"
