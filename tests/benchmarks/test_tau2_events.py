"""The tau2 ``canonical_events`` producer.

The projector is deliberately testable without tau2: it reads the *serialised* episode, which
is the same shape :meth:`EpisodeResult.to_json` writes, so these tests run in the lean
environment too and pin the property the channel rests on -- the stream is a pure function of
the recorded episode.
"""

from __future__ import annotations

from rsimem.benchmarks.tau2.events import ARGS_CLIP, MAX_EVENTS, canonical_events


def _call(identifier: str, name: str, arguments: dict, content: str | None = None) -> dict:
    message = {
        "role": "assistant",
        "content": content,
        "tool_calls": [
            {"id": identifier, "name": name, "arguments": arguments, "requestor": "assistant"}
        ],
        # Noise the projector must drop: real dumps carry these on every message.
        "timestamp": "2026-01-01T00:00:00.000000",
        "is_final_chunk": True,
        "contains_speech": True,
        "usage": {"prompt_tokens": 900, "completion_tokens": 40},
    }
    return message


def _result(identifier: str, content: str, error: bool = False, requestor: str = "assistant") -> dict:
    return {
        "id": identifier,
        "role": "tool",
        "content": content,
        "requestor": requestor,
        "error": error,
        "turn_idx": None,
        "timestamp": "2026-01-01T00:00:01.000000",
    }


def _episode(messages: list[dict], **overrides) -> dict:
    payload = {
        "domain": "retail",
        "task_id": "42",
        "termination_reason": "agent_stop",
        "step_count": 7,
        "num_errors": 1,
        "harness_error": None,
        "messages": messages,
    }
    payload.update(overrides)
    return payload


def test_an_episode_becomes_its_shape_and_not_its_transcript() -> None:
    episode = _episode(
        [
            {"role": "user", "content": "I want to  return\n\norder #W1"},
            _call("c1", "get_order_details", {"order_id": "#W1"}, content="let me look"),
            _result("c1", "order found: delivered"),
            _call("c2", "return_item", {"order_id": "#W1", "item": "boots"}),
            _result("c2", "Error: item not in order", error=True),
            {"role": "user", "content": "then cancel it"},
        ]
    )

    assert canonical_events(episode) == (
        "start domain=retail task=42",
        'user.say text="I want to return order #W1"',
        'agent.say text="let me look"',
        'agent.call tool=get_order_details args={"order_id": "#W1"}',
        'tool.result tool=get_order_details by=assistant ok=true chars=22 text="order found: delivered"',
        'agent.call tool=return_item args={"item": "boots", "order_id": "#W1"}',
        'tool.result tool=return_item by=assistant ok=false chars=24 text="Error: item not in order"',
        'user.say text="then cancel it"',
        "end termination=agent_stop steps=7 errors=1",
    )


def test_the_stream_never_carries_the_score() -> None:
    """``terminal_outcome`` is a different channel, and an ablation has to be able to drop it.

    A stream that quietly included the reward would make "no ``terminal_outcome``" measure
    nothing -- so this pins the absence even when the payload does carry those keys.
    """

    episode = _episode(
        [{"role": "user", "content": "hi"}],
        reward=1.0,
        db_match=True,
        reward_info={"reward": 1.0, "db_check": {"db_match": True}},
    )

    stream = "\n".join(canonical_events(episode))
    assert "reward" not in stream and "db_match" not in stream
    assert "1.0" not in stream


def test_the_same_call_again_is_visible_as_a_repeat() -> None:
    """A loop is one of the commonest tau2 failures and is invisible in a raw transcript."""

    episode = _episode(
        [
            _call("c1", "search_flights", {"origin": "SFO"}),
            _result("c1", "no results"),
            _call("c2", "search_flights", {"origin": "SFO"}),
            _result("c2", "no results"),
        ]
    )

    calls = [line for line in canonical_events(episode) if line.startswith("agent.call")]
    assert calls[0] == 'agent.call tool=search_flights args={"origin": "SFO"}'
    assert calls[1] == 'agent.call tool=search_flights args={"origin": "SFO"} seen=2'


def test_a_multi_tool_message_is_flattened_and_a_user_tool_is_not_guessed() -> None:
    """The user simulator runs its own tools, so the agent never sees the call -- only this."""

    episode = _episode(
        [
            {"role": "tool", "tool_messages": [_result("u1", "ok", requestor="user")]},
            _result("c9", "ok"),
        ]
    )

    events = canonical_events(episode)
    assert "tool.result tool=? by=user ok=true chars=2 text=\"ok\"" in events
    # A result whose call was never in the transcript still gets a line, with no invented name.
    assert "tool.result tool=? by=assistant ok=true chars=2 text=\"ok\"" in events


def test_a_long_episode_elides_its_middle_and_keeps_both_ends() -> None:
    """The transcript channel drops the *beginning*; this one must not, and must say what it cut."""

    messages = [{"role": "user", "content": "the request"}]
    messages += [_call(f"c{i}", "noop", {"i": i}) for i in range(MAX_EVENTS)]
    episode = _episode(messages)

    events = canonical_events(episode)
    assert len(events) <= MAX_EVENTS
    assert events[0] == "start domain=retail task=42"
    assert events[1] == 'user.say text="the request"'
    assert events[-1] == "end termination=agent_stop steps=7 errors=1"
    elided = [line for line in events if line.startswith("events.elided")]
    assert len(elided) == 1 and int(elided[0].split("=")[1]) > 0


def test_truncation_is_visible_rather_than_silent() -> None:
    long_text = "x" * 400
    episode = _episode([{"role": "user", "content": long_text}])

    line = canonical_events(episode)[1]
    assert "...(+" in line
    assert line.count("x") < len(long_text)


def test_arguments_are_sorted_and_clipped() -> None:
    episode = _episode([_call("c1", "update", {"b": "2", "a": "1", "long": "y" * 400})])

    line = [one for one in canonical_events(episode) if one.startswith("agent.call")][0]
    assert line.startswith('agent.call tool=update args={"a": "1", "b": "2"')
    assert len(line) < ARGS_CLIP + 80


def test_the_producer_is_total_so_a_derailed_episode_still_yields_a_stream() -> None:
    """Totality is the contract: a producer that can fail is starvation waiting to happen."""

    for junk in (
        None,
        [],
        "not an episode",
        {},
        {"messages": "not a list"},
        {"messages": [None, 42, "x", {"role": None}, {"role": "assistant", "tool_calls": "no"}]},
        {"messages": [{"role": "tool", "tool_messages": [None, {"content": None}]}]},
        {"messages": [{"role": "assistant", "tool_calls": [{"name": None, "arguments": object()}]}]},
        {"messages": [{"role": "assistant", "tool_calls": [{"arguments": {"a": object()}}]}]},
    ):
        events = canonical_events(junk)  # type: ignore[arg-type]
        assert isinstance(events, tuple) and events
        assert events[-1].startswith("end termination=") or events[-1].startswith("unreadable")


def test_an_unreadable_episode_says_so_rather_than_looking_empty() -> None:
    assert canonical_events(None) == ("unreadable episode of type NoneType",)  # type: ignore[arg-type]


def test_a_tool_that_refused_without_raising_is_recorded_as_a_failure() -> None:
    """`banking_knowledge` answers `Error: Tool ... has not been unlocked` with error=False.

    Recuris' postmortem on the same domain calls such a receipt one "that must never ground a
    DONE".  Here the consequence would be quieter: the error budget would not count it and this
    stream would say `ok=true`, so a run whose every action was refused would read as clean.
    """

    episode = _episode(
        [
            _call("c1", "search_knowledge_base", {"query": "rewards"}),
            {
                "id": "c1",
                "role": "tool",
                "content": "Error: Unknown agent tool 'search_knowledge_base'.",
                "requestor": "assistant",
                "error": False,
            },
        ]
    )

    line = [one for one in canonical_events(episode) if one.startswith("tool.result")][0]
    assert "ok=false" in line


def test_a_result_that_merely_mentions_an_error_is_not_a_failure() -> None:
    """The rule is the prefix, not the word: a document about errors is not an error."""

    episode = _episode(
        [
            _call("c1", "KB_search", {"query": "disputes"}),
            {
                "id": "c1",
                "role": "tool",
                "content": "You have the right to dispute any Error on your account.",
                "requestor": "assistant",
                "error": False,
            },
        ]
    )

    line = [one for one in canonical_events(episode) if one.startswith("tool.result")][0]
    assert "ok=true" in line


def test_the_prefetch_marker_is_the_one_the_tool_port_writes() -> None:
    """Two modules agree on this string; a rename in one would silently zero the analysis.

    `knowledge_report.py` splits an episode's recall into "the agent found it" and "the method
    handed it to him" by this marker, and a mismatch would read as "the memory prefetched
    nothing" rather than as a broken analysis.
    """

    import re
    from pathlib import Path

    port = Path("src/rsimem/hosts/hermes/hermes_tau2_toolset.py").read_text(encoding="utf-8")
    report = Path("experiments/tau2/knowledge_report.py").read_text(encoding="utf-8")
    declared = re.search(r'PREFETCH_HEADER = "([^"]+)"', port)
    assert declared is not None
    assert f'PREFETCH_HEADER = "{declared.group(1)}"' in report
