import ast
from pathlib import Path

FORBIDDEN_MODULES = {
    "adapters",
    "anthropic",
    "openai",
    "google",
    "sarvamai",
    "deepgram",
    "requests",
    "httpx",
    "websockets",
}


def test_core_has_no_vendor_or_adapter_imports() -> None:
    core_dir = Path("core")
    violations: list[str] = []

    for py_file in sorted(core_dir.rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    if top in FORBIDDEN_MODULES:
                        violations.append(f"{py_file}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                top = node.module.split(".")[0]
                if top in FORBIDDEN_MODULES:
                    violations.append(f"{py_file}: from {node.module} import ...")

    assert not violations, f"Forbidden imports in core/: {violations}"
