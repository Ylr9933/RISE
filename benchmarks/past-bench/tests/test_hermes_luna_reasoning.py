from __future__ import annotations

import sys
from pathlib import Path


HERMES_ROOT = Path(__file__).resolve().parents[1] / "agents" / "hermes-agent"
if str(HERMES_ROOT) not in sys.path:
    sys.path.insert(0, str(HERMES_ROOT))

from run_agent import AIAgent, _transient_retry_limit


def test_transient_retry_limit_is_configurable_and_bounded(monkeypatch) -> None:
    monkeypatch.delenv("HERMES_MAX_RETRIES", raising=False)
    assert _transient_retry_limit() == 3
    monkeypatch.setenv("HERMES_MAX_RETRIES", "6")
    assert _transient_retry_limit() == 6
    monkeypatch.setenv("HERMES_MAX_RETRIES", "99")
    assert _transient_retry_limit() == 10
    monkeypatch.setenv("HERMES_MAX_RETRIES", "not-an-int")
    assert _transient_retry_limit() == 3


def test_luna_chat_request_explicitly_disables_reasoning() -> None:
    agent = AIAgent(
        model="gpt-5.6-luna", api_key="test", base_url="https://example.test/v1",
        reasoning_config={"enabled": False}, max_tokens=64, temperature=0.0,
    )
    kwargs = agent._build_api_kwargs([{"role": "user", "content": "hello"}])
    assert kwargs["extra_body"]["reasoning_effort"] == "none"


def test_the_campaign_model_also_gets_the_gateway_override() -> None:
    """Terra is served by the same route, so it needs the same field."""
    agent = AIAgent(
        model="gpt-5.6-terra", api_key="test", base_url="https://example.test/v1",
        reasoning_config={"enabled": False}, max_tokens=64, temperature=0.0,
    )
    kwargs = agent._build_api_kwargs([{"role": "user", "content": "hello"}])
    assert kwargs["extra_body"]["reasoning_effort"] == "none"


def test_other_models_do_not_receive_the_gateway_override() -> None:
    agent = AIAgent(
        model="gpt-5.4", api_key="test", base_url="https://example.test/v1",
        reasoning_config={"enabled": False}, max_tokens=64, temperature=0.0,
    )
    kwargs = agent._build_api_kwargs([{"role": "user", "content": "hello"}])
    assert "extra_body" not in kwargs or "reasoning_effort" not in kwargs["extra_body"]
