import ast
import re
from pathlib import Path

FORBIDDEN_PATTERNS = [
    re.compile(r"\bsaaras[-_][\w.-]+", re.IGNORECASE),
    re.compile(r"\bbulbul[-_][\w.-]+", re.IGNORECASE),
    re.compile(r"\bgpt-[\w.-]+", re.IGNORECASE),
    re.compile(r"\bclaude-[\w.-]+", re.IGNORECASE),
    re.compile(r"\bgemini-[\w.-]+", re.IGNORECASE),
    re.compile(r"\bnova-[\w.-]+", re.IGNORECASE),
    re.compile(r"\bsonic-[\w.-]+", re.IGNORECASE),
    re.compile(r"\beleven_[\w.-]+", re.IGNORECASE),
    re.compile(r"\bwhisper-[\w.-]+", re.IGNORECASE),
    re.compile(r"\bfake-(stt|tts|llm)-[\w.-]+", re.IGNORECASE),
    re.compile(r"\bfake-speaker\b", re.IGNORECASE),
]

CONFIG_ONLY_NAMES = {"model", "voice_id", "speaker_id"}


def find_hardcoded_model_or_voice_ids(source: str, filename: str) -> list[str]:
    violations: list[str] = []
    for pattern in FORBIDDEN_PATTERNS:
        for match in pattern.findall(source):
            violations.append(f"{filename}: matched {match}")

    tree = ast.parse(source, filename=filename)
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Assign)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
            and node.value.value
        ):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in CONFIG_ONLY_NAMES:
                    violations.append(f"{filename}: {target.id}={node.value.value!r}")
        elif (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.target, ast.Name)
            and node.target.id in CONFIG_ONLY_NAMES
            and isinstance(node.value.value, str)
            and node.value.value
        ):
            violations.append(f"{filename}: {node.target.id}={node.value.value!r}")

    return violations


def test_core_has_no_hardcoded_model_names_or_voice_ids() -> None:
    core_dir = Path("core")
    violations: list[str] = []

    for py_file in sorted(core_dir.rglob("*.py")):
        violations.extend(
            find_hardcoded_model_or_voice_ids(py_file.read_text(encoding="utf-8"), str(py_file))
        )

    assert not violations, f"Hardcoded model/voice identifiers in core/: {violations}"


def test_config_guard_detects_hardcoded_model_and_voice_id() -> None:
    bad_source = 'model = "claude-sonnet-4"\nvoice_id = "anushka-v1"\n'
    violations = find_hardcoded_model_or_voice_ids(bad_source, "core/bad.py")
    assert len(violations) >= 2
