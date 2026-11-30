import ast
from pathlib import Path

FORBIDDEN_MODULES = {
    "adapters",
    "anthropic",
    "openai",
    "google",
    "sarvamai",
    "deepgram",
    "cartesia",
    "elevenlabs",
    "requests",
    "httpx",
    "websockets",
    "aiohttp",
}


def find_forbidden_imports(source: str, filename: str) -> list[str]:
    violations: list[str] = []
    tree = ast.parse(source, filename=filename)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".")[0]
                if top in FORBIDDEN_MODULES:
                    violations.append(f"{filename}: import {alias.name}")
        elif isinstance(node, ast.ImportFrom) and node.module:
            top = node.module.split(".")[0]
            if top in FORBIDDEN_MODULES:
                violations.append(f"{filename}: from {node.module} import ...")
    return violations


def test_core_has_no_vendor_or_adapter_imports() -> None:
    core_dir = Path("core")
    violations: list[str] = []

    for py_file in sorted(core_dir.rglob("*.py")):
        violations.extend(
            find_forbidden_imports(py_file.read_text(encoding="utf-8"), str(py_file))
        )

    assert not violations, f"Forbidden imports in core/: {violations}"


def test_import_guard_detects_forbidden_libraries() -> None:
    bad_source = (
        "import aiohttp\n"
        "import httpx\n"
        "import requests\n"
        "import websockets\n"
        "import anthropic\n"
        "import openai\n"
        "import sarvamai\n"
        "from google import genai\n"
        "from adapters.stt.fake import FakeSTT\n"
    )
    violations = find_forbidden_imports(bad_source, "core/bad.py")
    assert len(violations) == 9
