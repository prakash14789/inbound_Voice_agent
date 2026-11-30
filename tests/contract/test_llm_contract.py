import re

import pytest

from adapters.registry import LLM_ADAPTERS
from tests.contract.conftest import require_provider_key

MARKDOWN_PATTERNS = [
    re.compile(r"\*\*|\_\_|`"),
    re.compile(r"^#{1,6}\s", re.MULTILINE),
    re.compile(r"^\s*[-*+]\s", re.MULTILINE),
    re.compile(r"^\s*\d+\.\s", re.MULTILINE),
    re.compile(r"\[[^\]]+\]\([^)]+\)"),
]


@pytest.mark.parametrize("provider_name,adapter_cls", sorted(LLM_ADAPTERS.items()))
async def test_llm_reply_streams_plain_text_without_markdown(
    provider_name: str,
    adapter_cls: type,
) -> None:
    require_provider_key(provider_name)
    llm = adapter_cls()

    tokens = [
        token
        async for token in llm.reply(
            turn_id="turn-1",
            system="Answer briefly in plain spoken text without markdown.",
            facts={"status": "available"},
            history=[{"role": "user", "content": "What is the current offer?"}],
        )
    ]
    assert len(tokens) > 1
    full_text = "".join(tokens).strip()
    assert full_text

    for pattern in MARKDOWN_PATTERNS:
        assert not pattern.search(full_text), f"Unexpected markdown in LLM reply: {full_text!r}"


@pytest.mark.parametrize("provider_name,adapter_cls", sorted(LLM_ADAPTERS.items()))
async def test_llm_cancel_stops_stream(
    provider_name: str,
    adapter_cls: type,
) -> None:
    require_provider_key(provider_name)
    llm = adapter_cls()

    stream = aiter(
        llm.reply(
            turn_id="turn-cancel",
            system="Answer briefly in plain spoken text.",
            facts={"status": "available"},
            history=[{"role": "user", "content": "Tell me about the current offer."}],
        )
    )
    first_token = await anext(stream)
    assert first_token

    await llm.cancel("turn-cancel")
    remaining = [token async for token in stream]
    assert len(remaining) == 0
