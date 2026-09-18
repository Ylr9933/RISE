"""A transient provider rejection must not discard the prefix it was paid for.

The updater call is the last paid step of a run: the prefix has already executed and been
accepted before it is sent.  It had no retry, so one gateway rejection failed the whole
family after that work was done -- and the run recorded only ``HTTP Error 400: Bad Request``,
which is why establishing that the rejection was transient rather than a malformed request
needed a manual replay of the identical body.

These pin both halves: a resendable failure is resent, and a deterministic one is not --
retrying a 401 or a bad model name would turn a clear configuration error into a slow one.
"""

from __future__ import annotations

import io
import json
import urllib.error
from typing import Any

import pytest

from experiments.adamem.adamem_launcher import (
    UPDATER_ATTEMPTS,
    _is_transient_updater_failure,
    _post_updater_request,
    _reflect_via_openai,
    _updater_failure_detail,
)


class _Response:
    """The subset of an ``http.client.HTTPResponse`` the transport reads."""

    def __init__(self, payload: dict[str, Any]) -> None:
        self._body = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> "_Response":
        return self

    def __exit__(self, *exc: object) -> bool:
        return False


def _ok(payload: dict[str, Any] | None = None) -> _Response:
    return _Response(payload if payload is not None else {"choices": [], "usage": {}})


def _http_error(code: int, body: str = "gateway rejected the request") -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        url="https://example.test/v1/chat/completions",
        code=code,
        msg="Bad Request" if code == 400 else "error",
        hdrs=None,  # type: ignore[arg-type]
        fp=io.BytesIO(body.encode("utf-8")),
    )


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    """Backoff is real behaviour but not something a test should wait for."""

    monkeypatch.setattr("experiments.adamem.adamem_launcher.time.sleep", lambda _s: None)


def _call(monkeypatch: pytest.MonkeyPatch, outcomes: list[object]) -> list[int]:
    """Run the transport against a scripted sequence; return 1-based attempt numbers."""

    seen: list[int] = []

    def fake_urlopen(_transport: object, timeout: float | None = None) -> Any:
        seen.append(len(seen) + 1)
        outcome = outcomes[len(seen) - 1]
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    monkeypatch.setattr("experiments.adamem.adamem_launcher.urllib.request.urlopen", fake_urlopen)
    return seen


# -- what is retried ------------------------------------------------------------------------


@pytest.mark.parametrize("code", [400, 408, 409, 425, 429, 500, 502, 503, 504])
def test_a_resendable_status_is_retried(code: int) -> None:
    assert _is_transient_updater_failure(_http_error(code)) is True


@pytest.mark.parametrize("code", [401, 403, 404, 422])
def test_a_deterministic_status_is_not_retried(code: int) -> None:
    assert _is_transient_updater_failure(_http_error(code)) is False


def test_a_transport_failure_is_retried() -> None:
    assert _is_transient_updater_failure(urllib.error.URLError("connection reset")) is True
    assert _is_transient_updater_failure(TimeoutError("timed out")) is True


# -- the behaviour --------------------------------------------------------------------------


def test_a_gateway_400_is_resent_and_can_succeed(monkeypatch: pytest.MonkeyPatch) -> None:
    """The measured case: the identical request answered 200 when resent unchanged."""

    seen = _call(monkeypatch, [_http_error(400), _ok({"choices": [], "usage": {}})])

    payload = _post_updater_request({}, api_key="k", base_url="https://example.test/v1", model="m")

    assert payload == {"choices": [], "usage": {}}
    assert seen == [1, 2]


def test_a_deterministic_status_raises_without_a_second_attempt(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _call(monkeypatch, [_http_error(401)])

    with pytest.raises(urllib.error.HTTPError):
        _post_updater_request({}, api_key="k", base_url="https://example.test/v1", model="m")

    assert seen == [1], "a 401 must not be retried"


def test_exhausting_the_attempts_names_how_many_were_made(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _call(monkeypatch, [_http_error(503)] * UPDATER_ATTEMPTS)

    with pytest.raises(RuntimeError, match=f"failed after {UPDATER_ATTEMPTS} attempts"):
        _post_updater_request({}, api_key="k", base_url="https://example.test/v1", model="m")

    assert len(seen) == UPDATER_ATTEMPTS


def test_the_provider_body_is_recorded_not_just_the_status() -> None:
    """Without the body a transient gateway rejection and a malformed request look
    identical in the log, which is exactly what made the original failure ambiguous."""

    detail = _updater_failure_detail(_http_error(400, body='{"error":"upstream timeout"}'))

    assert "upstream timeout" in detail


def test_the_reflection_call_uses_the_retrying_transport(monkeypatch: pytest.MonkeyPatch) -> None:
    """The retry must be on the path the launcher actually calls, not beside it."""

    response = {
        "choices": [{"message": {"content": "{}"}}],
        "usage": {"prompt_tokens": 11, "completion_tokens": 2},
    }
    seen = _call(monkeypatch, [_http_error(400), _ok(response)])

    content, usage = _reflect_via_openai(
        {"schema": "probe"},
        api_key="k",
        base_url="https://example.test/v1",
        model="m",
        max_tokens=16,
        temperature=0.0,
    )

    assert content == "{}"
    assert usage["input_tokens"] == 11
    assert usage["output_tokens"] == 2
    assert seen == [1, 2]
