import pytest

from adapters.registry import TURN_ADAPTERS
from core.models import Transcript, TurnEvent
from tests.contract.conftest import require_provider_key


@pytest.mark.parametrize("provider_name,adapter_cls", sorted(TURN_ADAPTERS.items()))
@pytest.mark.parametrize("backchannel", ["haan", "hmm", "ok", "avunu", "sare"])
def test_turn_backchannel_returns_backchannel(
    provider_name: str,
    adapter_cls: type,
    backchannel: str,
) -> None:
    require_provider_key(provider_name)
    detector = adapter_cls()

    event = detector.on_partial(
        Transcript(text=backchannel, is_final=False, confidence=0.9, language="hinglish", words=[]),
        agent_speaking=True,
    )
    assert event == TurnEvent.BACKCHANNEL


@pytest.mark.parametrize("provider_name,adapter_cls", sorted(TURN_ADAPTERS.items()))
@pytest.mark.parametrize(
    "interruption",
    ["wait what is the price", "ek minute plot size kya hai"],
)
def test_turn_real_words_while_agent_speaks_returns_real_interruption(
    provider_name: str,
    adapter_cls: type,
    interruption: str,
) -> None:
    require_provider_key(provider_name)
    detector = adapter_cls()

    event = detector.on_partial(
        Transcript(text=interruption, is_final=False, confidence=0.9, language="hinglish", words=[]),
        agent_speaking=True,
    )
    assert event == TurnEvent.REAL_INTERRUPTION
