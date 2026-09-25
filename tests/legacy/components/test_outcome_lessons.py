"""The lessons method: what it stores, what it injects, and what the updater may see.

The scientific claim this method exists to support is that a memory system's *operator* can
improve only if the updater is shown its own update history.  Everything here is about
making that claim measurable rather than rhetorical:

* the channel set is declared and validated, so an ablation varies a configuration;
* the view is assembled from the channels, so a test can assert that an undeclared channel
  is genuinely absent rather than merely unused;
* a starved channel is refused, because an ablation over a channel nobody produces would
  report the absence of a producer as if it were the absence of information.

The writer is faked throughout -- a real one calls a model, and a test that needs a model
tests the model.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from rsimem.memory_systems.outcome_lessons import (
    DEFAULT_CHANNELS,
    OutcomeLessonMemory,
    outcome_lesson_contribution,
)
from rsimem.memory_systems.outcome_lessons.store import Lesson, LessonStore
from rsimem.memory_systems.outcome_lessons.updater import (
    HttpLessonWriter,
    StarvedChannel,
    UpdateRecord,
    UpdaterView,
    build_prompt,
    validate_channels,
)

FAILURE = {
    "result": "failed",
    "reward": 0.0,
    "database_match": False,
    "termination": "user_stop",
}
TRAJECTORY = {"tools": ["get_booking", "cancel_booking"], "steps": 9, "errors": 1}


class FakeWriter:
    """Writes what it is told to, and remembers every view it was shown."""

    def __init__(self, texts: tuple[str, ...] = ("Check the booking before cancelling.",)) -> None:
        self.texts = texts
        self.views: list[UpdaterView] = []

    def __call__(self, view, existing):
        self.views.append(view)
        return list(self.texts)


def _memory(tmp_path: Path, writer=None, **kwargs) -> OutcomeLessonMemory:
    return OutcomeLessonMemory(
        state_dir=tmp_path / "state", writer=writer or FakeWriter(), **kwargs
    )


# -- the store -------------------------------------------------------------------------


def test_a_lesson_keeps_where_it_came_from() -> None:
    """A lesson whose source episode is unknown cannot be checked, retracted or credited."""

    lesson = Lesson(text="Check the booking first.", source_case="case.1", outcome="failed")
    assert lesson.lesson_id.startswith("lesson.")
    assert lesson.source_case == "case.1"
    with pytest.raises(ValueError, match="needs the case"):
        Lesson(text="x", source_case="", outcome="failed")
    with pytest.raises(ValueError, match="needs text"):
        Lesson(text="  ", source_case="case.1", outcome="failed")


def test_the_same_lesson_written_twice_is_one_lesson(tmp_path: Path) -> None:
    """A store that grows duplicates is a store whose retrieval silently degrades."""

    store = LessonStore(tmp_path / "lessons.jsonl")
    lesson = Lesson(text="Check the booking.", source_case="case.1", outcome="failed")
    assert len(store.append([lesson])) == 1
    assert len(store.append([lesson])) == 0
    assert len(store.load()) == 1


def test_retrieval_prefers_overlap_and_can_be_turned_off(tmp_path: Path) -> None:
    store = LessonStore(tmp_path / "lessons.jsonl")
    store.append([
        Lesson(text="Escalate refunds to a human.", source_case="a", outcome="failed",
               tools=("transfer_to_human_agents",)),
        Lesson(text="Always confirm the passenger name first.", source_case="b", outcome="passed"),
    ])
    hits = store.retrieve(query="refund the booking", tools=("transfer_to_human_agents",), limit=1)
    assert hits and "Escalate" in hits[0].text
    # limit zero is how "stored but never injected" is expressed
    assert store.retrieve(query="refund", limit=0) == ()


# -- the channel switch ----------------------------------------------------------------


def test_an_unknown_channel_is_a_programming_error() -> None:
    with pytest.raises(ValueError, match="unknown feedback channels"):
        validate_channels(["terminal_outcome", "vibes"])


def test_a_channel_without_a_producer_is_refused_rather_than_ignored() -> None:
    """Ablating over it would measure the absence of a producer, not of information."""

    with pytest.raises(StarvedChannel, match="no producer"):
        validate_channels(["counterfactual_replay"])


def test_the_view_contains_only_what_its_channels_allow() -> None:
    """The switch has to be real at the payload, not merely unused by the writer."""

    narrow = UpdaterView(
        case_id="case.1", channels=frozenset({"terminal_outcome"}),
        outcome=FAILURE, trajectory=TRAJECTORY, update_history=(),
    )
    payload = narrow.as_payload()
    assert "outcome" in payload
    assert "trajectory" not in payload and "own_update_history" not in payload

    wide = UpdaterView(
        case_id="case.1",
        channels=frozenset({"terminal_outcome", "trajectory", "update_process_memory"}),
        outcome=FAILURE, trajectory=TRAJECTORY,
        update_history=(UpdateRecord(0, "case.1", "failed", ("lesson.a",)),),
    )
    wide_payload = wide.as_payload()
    assert "trajectory" in wide_payload
    assert wide_payload["own_update_history"][0]["written"] == ["lesson.a"]


def test_the_prompt_shows_the_artifact_but_only_shows_its_own_history_when_declared() -> None:
    """Existing lessons are the thing being edited; the update history is the recursion."""

    existing = (Lesson(text="Check the booking.", source_case="a", outcome="failed"),)
    without = build_prompt(
        UpdaterView(case_id="c", channels=frozenset({"terminal_outcome"}), outcome=FAILURE),
        limit=3, existing=existing,
    )
    payload = json.loads(without.user)
    assert payload["current_lessons"] == ["Check the booking."]
    assert "own_update_history" not in payload

    with_history = build_prompt(
        UpdaterView(
            case_id="c",
            channels=frozenset({"terminal_outcome", "update_process_memory"}),
            outcome=FAILURE,
            update_history=(UpdateRecord(0, "prev", "failed", ("lesson.a",), followed_by_reward=0.0),),
        ),
        limit=3, existing=existing,
    )
    assert json.loads(with_history.user)["own_update_history"][0]["followed_by_reward"] == 0.0


# -- the update loop -------------------------------------------------------------------


def test_an_update_writes_lessons_and_records_that_it_did(tmp_path: Path) -> None:
    writer = FakeWriter(("Confirm the passenger name before acting.",))
    memory = _memory(tmp_path, writer)
    added = memory.observe(case_id="case.1", outcome=FAILURE, trajectory=TRAJECTORY)
    assert len(added) == 1
    assert added[0].source_case == "case.1"
    assert added[0].tools == ("get_booking", "cancel_booking")
    history = memory.update_history()
    assert len(history) == 1 and history[0].written == (added[0].lesson_id,)


def test_the_update_history_accumulates_across_episodes(tmp_path: Path) -> None:
    """It is the input the recursion needs, so it has to survive the process."""

    memory = _memory(tmp_path, FakeWriter(("Lesson one.",)))
    memory.observe(case_id="case.1", outcome=FAILURE)
    memory.observe(case_id="case.2", outcome={**FAILURE, "result": "passed", "reward": 1.0})
    history = memory.update_history()
    assert [record.case_id for record in history] == ["case.1", "case.2"]
    assert [record.update_index for record in history] == [0, 1]


def test_a_writer_that_says_nothing_records_the_update_anyway(tmp_path: Path) -> None:
    """An update that wrote nothing is an observation, not an absence of one."""

    memory = _memory(tmp_path, FakeWriter(()))
    assert memory.observe(case_id="case.1", outcome=FAILURE) == ()
    assert len(memory.update_history()) == 1


def test_the_updater_sees_the_history_only_when_the_channel_is_declared(tmp_path: Path) -> None:
    """The whole experiment in one assertion."""

    blind = FakeWriter(("Lesson from episode one.",))
    memory = _memory(tmp_path / "blind", blind, channels=["terminal_outcome"])
    memory.observe(case_id="case.1", outcome=FAILURE)
    memory.observe(case_id="case.2", outcome=FAILURE)
    assert "own_update_history" not in json.loads(
        build_prompt(blind.views[-1], limit=3, existing=()).user
    )

    aware = FakeWriter(("Lesson from episode one.",))
    memory = _memory(
        tmp_path / "aware", aware,
        channels=["terminal_outcome", "update_process_memory"],
    )
    memory.observe(case_id="case.1", outcome=FAILURE)
    memory.observe(case_id="case.2", outcome=FAILURE)
    payload = json.loads(build_prompt(aware.views[-1], limit=3, existing=()).user)
    assert payload["own_update_history"][0]["case_id"] == "case.1"


def test_updates_survive_a_restart(tmp_path: Path) -> None:
    """An arm's artifact has to outlive the process, or nothing accumulates at all."""

    first = _memory(tmp_path, FakeWriter(("Persisted lesson.",)))
    first.observe(case_id="case.1", outcome=FAILURE)
    second = _memory(tmp_path, FakeWriter(("Second lesson.",)))
    assert [lesson.text for lesson in second.store.load()] == ["Persisted lesson."]
    assert len(second.update_history()) == 1


# -- injection -------------------------------------------------------------------------


def test_the_wrapper_injects_a_system_message_before_the_user_turn() -> None:
    memory = _memory(Path("/tmp/does-not-matter"))
    memory.store.append([Lesson(text="Check the booking.", source_case="a", outcome="failed")])
    memory.current_case = "case.2"
    seen: list[list] = []

    def turn(user_message, history):
        seen.append(list(history))
        return []

    memory.wrap_turn(turn)("please cancel my flight", [{"role": "user", "content": "earlier"}])
    injected = [entry for entry in seen[0] if entry["role"] == "system"]
    assert len(injected) == 1
    assert "Check the booking." in injected[0]["content"]
    # and the history it was given is untouched ahead of it
    assert seen[0][0] == {"role": "user", "content": "earlier"}
    assert memory.injections[0].lesson_ids


def test_nothing_is_injected_when_the_store_is_empty() -> None:
    memory = _memory(Path("/tmp/does-not-matter-2"))
    seen: list[list] = []
    memory.wrap_turn(lambda message, history: seen.append(list(history)) or [])("hi", [])
    assert seen[0] == []


def test_the_contribution_names_the_channels_it_runs_with() -> None:
    """A results file must say which ablation an arm was, not merely that it had memory."""

    contribution = outcome_lesson_contribution(
        state_dir=Path("/tmp/does-not-matter-3"), writer=FakeWriter(),
        channels=["terminal_outcome", "update_process_memory"],
    )
    assert contribution.method_id == "outcome_lessons[terminal_outcome+update_process_memory]"
    assert callable(contribution.wrap_turn) and callable(contribution.observe)


def test_the_default_channels_are_the_blind_end_of_the_axis() -> None:
    assert DEFAULT_CHANNELS == ("terminal_outcome",)


# -- the real writer, without a network -------------------------------------------------


def test_the_http_writer_parses_a_reply_and_tolerates_a_fence(monkeypatch) -> None:
    from rsimem.memory_systems.outcome_lessons import updater as updater_module

    class Response:
        def __init__(self, body): self._body = body
        def read(self): return json.dumps(self._body).encode()
        def __enter__(self): return self
        def __exit__(self, *exc): return False

    body = {"choices": [{"message": {"content": '```json\n{"lessons": ["One.", "Two."]}\n```'}}]}
    monkeypatch.setattr(updater_module.urllib.request, "urlopen", lambda *a, **k: Response(body))
    writer = HttpLessonWriter(base_url="http://x", api_key="k", model="m", limit=2)
    view = UpdaterView(case_id="c", channels=frozenset({"terminal_outcome"}), outcome=FAILURE)
    assert writer(view, ()) == ("One.", "Two.")
    assert writer.last_prompt_digest


def test_an_unreadable_reply_raises_rather_than_reading_as_nothing_written() -> None:
    """This assertion used to be the opposite, and that was the bug.

    Tolerating a malformed reply is how a run whose updater never answered at all recorded
    "no lessons written" for four episodes with nothing anywhere saying so.
    """

    from rsimem.memory_systems.outcome_lessons.updater import LessonWriteError, _parse_lessons

    with pytest.raises(LessonWriteError, match="not JSON"):
        _parse_lessons("I could not comply.", limit=3)
    with pytest.raises(LessonWriteError, match="no 'lessons' list"):
        _parse_lessons('{"lessons": "not a list"}', limit=3)
    # a well-formed empty answer is not a failure: the episode taught nothing general
    assert _parse_lessons('{"lessons": []}', limit=3) == ()
    assert _parse_lessons('{"lessons": ["ok", "", 7]}', limit=3) == ("ok",)


# -- credit: what an update was worth ---------------------------------------------------


def test_an_update_is_credited_when_its_lesson_reaches_the_next_episode(tmp_path: Path) -> None:
    """The L1 arm exists to read this: without it the updater only knows what it did,
    never whether it helped."""

    memory = _memory(tmp_path, FakeWriter(("Check the booking before cancelling.",)),
                     channels=["terminal_outcome", "update_process_memory"])
    memory.observe(case_id="case.1", outcome=FAILURE)
    assert memory.update_history()[0].followed_by_reward is None

    # episode 2 is answered with the lesson from episode 1
    memory.current_case = "case.2"
    seen: list = []
    memory.wrap_turn(lambda message, history: seen.append(list(history)) or [])("cancel my flight", [])
    memory.observe(case_id="case.2", outcome={**FAILURE, "reward": 0.0})

    history = memory.update_history()
    assert history[0].followed_by_reward == 0.0
    assert history[-1].followed_by_reward is None  # its own turn has not come yet


def test_an_update_is_not_credited_for_an_episode_it_never_reached(tmp_path: Path) -> None:
    """Crediting it would teach the updater from a comparison it never ran."""

    memory = _memory(tmp_path, FakeWriter(("Check the booking.",)))
    memory.observe(case_id="case.1", outcome=FAILURE)
    memory.observe(case_id="case.2", outcome={**FAILURE, "reward": 1.0})  # nothing injected
    assert memory.update_history()[0].followed_by_reward is None


def test_credit_survives_a_restart_and_is_not_written_twice(tmp_path: Path) -> None:
    memory = _memory(tmp_path, FakeWriter(("Lesson A.",)))
    memory.observe(case_id="case.1", outcome=FAILURE)
    memory.current_case = "case.2"
    memory.wrap_turn(lambda message, history: [])("x", [])
    memory.observe(case_id="case.2", outcome={**FAILURE, "reward": 0.0})
    memory.observe(case_id="case.2", outcome={**FAILURE, "reward": 1.0})

    restarted = _memory(tmp_path, FakeWriter(("Lesson B.",)))
    credited = [r for r in restarted.update_history() if r.followed_by_reward is not None]
    assert len(credited) == 1 and credited[0].followed_by_reward == 0.0


def test_the_credited_update_is_visible_to_the_updater_only_under_its_channel(tmp_path: Path) -> None:
    writer = FakeWriter(("Check the booking.",))
    memory = _memory(tmp_path, writer, channels=["terminal_outcome", "update_process_memory"])
    memory.observe(case_id="case.1", outcome=FAILURE)
    memory.current_case = "case.2"
    memory.wrap_turn(lambda message, history: [])("x", [])
    memory.observe(case_id="case.2", outcome={**FAILURE, "reward": 0.0})

    payload = json.loads(
        build_prompt(writer.views[-1], limit=3, existing=memory.store.load()).user
    )
    assert payload["own_update_history"][0]["followed_by_reward"] == 0.0


def test_lessons_carry_the_tools_the_episode_used() -> None:
    """Retrieval keys on them; a count cannot tell cancelling from looking up the weather."""

    from rsimem.campaign.tau2_arm import EpisodeRecord

    record = EpisodeRecord(
        arm="a", method="m", learning=True, domain="airline", case_id="c", agent_model="x",
        agent_endpoint="e", user_model="u", user_endpoint="e", judge_model="j",
        reasoning_effort="low", updater_model="", termination="user_stop", reward=1.0, db_match=True,
        harness_error=None, score_error=None, method_error=None,
        agent_tokens=None, agent_cost_usd=None, api_calls=0,
        step_count=3, num_errors=0, tool_calls=2,
        tools=("get_booking", "cancel_booking"), messages=6, wall_seconds=1.0,
    )
    contribution = outcome_lesson_contribution(
        state_dir=Path("/tmp/does-not-matter-4"), writer=FakeWriter()
    )
    contribution.observe(record)
    stored = LessonStore(Path("/tmp/does-not-matter-4") / "lessons.jsonl").load()
    assert stored and stored[0].tools == ("get_booking", "cancel_booking")


def test_the_event_channel_reaches_the_updater_and_is_the_runs_rendering(tmp_path: Path) -> None:
    """`canonical_events` was long refused here because nothing produced it.

    A producer now exists (``rsimem.benchmarks.tau2.events``), so the refusal is lifted -- and
    the claim it was refused for has to be shown instead of asserted: what the run recorded on
    the episode must arrive in the updater's prompt, unedited.  A method that could rewrite the
    stream would be measuring its own rendering rather than the information it was handed.
    """

    from rsimem.campaign.tau2_arm import EpisodeRecord

    events = (
        "start domain=airline task=7",
        'agent.call tool=get_booking args={"booking_id": "B1"}',
        "end termination=agent_stop steps=4 errors=0",
    )
    record = EpisodeRecord(
        arm="a", method="m", learning=True, domain="airline", case_id="c", agent_model="x",
        agent_endpoint="e", user_model="u", user_endpoint="e", judge_model="j",
        reasoning_effort="low", updater_model="", termination="agent_stop", reward=0.0,
        db_match=False, harness_error=None, score_error=None, method_error=None,
        agent_tokens=None, agent_cost_usd=None, api_calls=0,
        step_count=4, num_errors=0, tool_calls=1, tools=("get_booking",), messages=4,
        wall_seconds=1.0, canonical_events=events,
    )
    state_dir = tmp_path / "events"
    writer = FakeWriter()
    contribution = outcome_lesson_contribution(
        state_dir=state_dir, writer=writer,
        channels=["terminal_outcome", "canonical_events"],
    )
    contribution.observe(record)

    payload = json.loads(build_prompt(writer.views[-1], limit=3, existing=()).user)
    assert payload["canonical_events"] == list(events)
    # ...and only because the channel was declared: the switch has to be real both ways.
    silent = FakeWriter()
    outcome_lesson_contribution(
        state_dir=tmp_path / "silent", writer=silent,
        channels=["terminal_outcome"],
    ).observe(record)
    assert "canonical_events" not in json.loads(
        build_prompt(silent.views[-1], limit=3, existing=()).user
    )


def test_a_channel_nobody_produces_is_still_refused() -> None:
    """The refusal is a real check, not a comment: it still fires where no producer exists."""

    with pytest.raises(StarvedChannel, match="counterfactual_replay"):
        validate_channels(["terminal_outcome", "canonical_events", "counterfactual_replay"])


def test_the_channels_that_are_produced_are_the_ones_an_arm_can_fill() -> None:
    """One test per claim, so the table cannot drift from the code again."""

    for channel in ("terminal_outcome", "trajectory", "canonical_events", "provenance_joins",
                    "update_process_memory", "resource_telemetry"):
        assert validate_channels([channel]) == frozenset({channel})


# -- the trajectory channel: the episode, not a summary of it ---------------------------


def _turns(memory: OutcomeLessonMemory, case_id: str, exchanges):
    """Drive the wrapper the way the host does: per turn, with the case already set."""

    memory.current_case = case_id
    wrapped = memory.wrap_turn(lambda message, history: exchanges.pop(0))
    out = []
    for message, _ in list(exchanges):
        out.append(wrapped(message, []))
    return out


def test_the_transcript_carries_what_was_said_not_only_which_tools_ran() -> None:
    """The lesson worth writing is about what the agent said wrong, and a tool list
    cannot show that."""

    memory = _memory(Path("/tmp/does-not-matter-5"))
    memory.current_case = "case.1"
    wrapped = memory.wrap_turn(lambda message, history: [
        {"role": "assistant", "content": "", "tool_calls": [
            {"function": {"name": "cancel_reservation", "arguments": '{"reservation_id": "X"}'}}]},
        {"role": "tool", "content": '{"ok": true}'},
        {"role": "assistant", "content": "Done, I cancelled it."},
    ])
    wrapped("please cancel my flight", [])
    transcript = memory.transcript_view("case.1")
    assert [entry["role"] for entry in transcript["messages"]] == [
        "user", "assistant", "tool", "assistant",
    ]
    assert transcript["messages"][0]["content"] == "please cancel my flight"
    assert transcript["messages"][1]["tool_calls"][0]["name"] == "cancel_reservation"
    assert transcript["messages"][-1]["content"] == "Done, I cancelled it."
    assert transcript["truncated"] is False


def test_the_transcript_accumulates_across_the_turns_of_one_episode() -> None:
    memory = _memory(Path("/tmp/does-not-matter-6"))
    memory.current_case = "case.1"
    wrapped = memory.wrap_turn(lambda message, history: [{"role": "assistant", "content": "ok"}])
    wrapped("first", [])
    wrapped("second", [])
    assert [entry["content"] for entry in memory.transcript_view("case.1")["messages"]
            if entry["role"] == "user"] == ["first", "second"]


def test_a_new_case_starts_a_new_transcript() -> None:
    """Otherwise one episode's conversation would be shown to the updater as another's."""

    memory = _memory(Path("/tmp/does-not-matter-7"))
    memory.current_case = "case.1"
    memory.wrap_turn(lambda message, history: [{"role": "assistant", "content": "one"}])("a", [])
    memory.current_case = "case.2"
    memory.wrap_turn(lambda message, history: [{"role": "assistant", "content": "two"}])("b", [])
    assert memory.transcript_view("case.1")["messages"][-1]["content"] == "one"
    assert memory.transcript_view("case.2")["messages"][-1]["content"] == "two"


def test_the_transcript_is_capped_and_says_so() -> None:
    from rsimem.memory_systems.outcome_lessons import MAX_TRANSCRIPT_MESSAGES

    memory = _memory(Path("/tmp/does-not-matter-8"))
    memory.current_case = "case.1"
    wrapped = memory.wrap_turn(lambda message, history: [{"role": "assistant", "content": "x"}])
    for index in range(MAX_TRANSCRIPT_MESSAGES):
        wrapped(f"turn {index}", [])
    view = memory.transcript_view("case.1")
    assert view["truncated"] is True
    assert len(view["messages"]) < view["messages_total"]


def test_a_long_message_is_clipped_and_says_by_how_much() -> None:
    memory = _memory(Path("/tmp/does-not-matter-9"))
    memory.current_case = "case.1"
    memory.wrap_turn(lambda message, history: [{"role": "assistant", "content": "y" * 5000}])("x", [])
    entry = memory.transcript_view("case.1")["messages"][-1]
    assert entry["content"].endswith("chars]") and len(entry["content"]) < 5000


def test_the_transcript_reaches_the_updater_only_under_its_channel(tmp_path: Path) -> None:
    """The channel is the switch; a run that did not declare it must not receive it."""

    for channels, expected in (
        (["terminal_outcome"], False),
        (["terminal_outcome", "trajectory"], True),
    ):
        writer = FakeWriter(("A lesson.",))
        memory = _memory(tmp_path / "+".join(channels), writer, channels=channels)
        memory.current_case = "case.1"
        memory.wrap_turn(
            lambda message, history: [{"role": "assistant", "content": "I cancelled it."}]
        )("cancel please", [])
        memory.observe(
            case_id="case.1", outcome=FAILURE,
            trajectory={"tools": ["cancel_reservation"], "steps": 3, "errors": 0},
        )
        payload = json.loads(
            build_prompt(writer.views[-1], limit=3, existing=()).user
        )
        assert ("messages" in payload.get("trajectory", {})) is expected


def test_the_conversation_never_reaches_the_results_row() -> None:
    """The record is a results artifact; the method may read the conversation, the file
    anyone might share may not hold it."""

    from rsimem.campaign.tau2_arm import EpisodeRecord

    record = EpisodeRecord(
        arm="a", method="m", learning=True, domain="airline", case_id="c",
        agent_model="x", agent_endpoint="e", user_model="u", user_endpoint="e",
        judge_model="j", reasoning_effort="low", updater_model="", termination="user_stop",
        reward=1.0,
        db_match=True, harness_error=None, score_error=None, method_error=None,
        agent_tokens=None, agent_cost_usd=None, api_calls=0,
        step_count=3, num_errors=0,
        tool_calls=1, tools=("cancel_reservation",), messages=4, wall_seconds=1.0,
    )
    assert "transcript" not in json.dumps(record.to_json())
    assert "messages" not in {key for key in record.to_json() if key != "messages"}


# -- the lifecycle, in the neutral vocabulary ------------------------------------------


class RecordingObserver:
    def __init__(self) -> None:
        self.events = []

    def record(self, event) -> None:
        self.events.append(event)

    def kinds(self) -> list[str]:
        return [event.kind.value for event in self.events]


def test_retrieval_and_injection_are_observable() -> None:
    observer = RecordingObserver()
    memory = _memory(Path("/tmp/does-not-matter-10"), observer=observer)
    memory.store.append([Lesson(text="Check the booking.", source_case="a", outcome="failed")])
    memory.current_case = "case.1"
    memory.wrap_turn(lambda message, history: [{"role": "assistant", "content": "ok"}])(
        "cancel my flight", []
    )
    assert observer.kinds() == ["query", "retrieved", "injected"]
    injected = observer.events[-1]
    assert injected.content_chars > 0 and injected.artifact_ids


def test_an_update_is_observable_and_a_failed_one_is_too(tmp_path: Path) -> None:
    observer = RecordingObserver()
    memory = _memory(tmp_path, FakeWriter(("A lesson.",)), observer=observer)
    memory.observe(case_id="case.1", outcome=FAILURE)
    assert observer.kinds() == ["mutation_committed"]

    class Broken:
        def __call__(self, view, existing):
            raise RuntimeError("upstream refused")

    failing = _memory(tmp_path / "failing", Broken(), observer=observer)
    with pytest.raises(RuntimeError):
        failing.observe(case_id="case.2", outcome=FAILURE)
    assert observer.kinds()[-1] == "mutation_rejected"
    assert observer.events[-1].reason_code == "RuntimeError"


def test_the_events_are_content_free() -> None:
    """An id, a length and a decision -- never the lesson text, which is method memory."""

    import json as _json

    observer = RecordingObserver()
    memory = _memory(Path("/tmp/does-not-matter-11"), observer=observer)
    memory.store.append(
        [Lesson(text="Always verify the passenger name.", source_case="a", outcome="failed")]
    )
    memory.current_case = "case.1"
    memory.wrap_turn(lambda message, history: [])("cancel my flight", [])
    rendered = _json.dumps([event.attributes for event in observer.events], default=str)
    assert "verify the passenger" not in rendered
    assert "cancel my flight" not in rendered


def test_a_method_without_an_observer_still_works() -> None:
    """The ledger is optional evidence, not a dependency of the method."""

    memory = _memory(Path("/tmp/does-not-matter-12"))
    memory.store.append([Lesson(text="A lesson.", source_case="a", outcome="failed")])
    memory.current_case = "case.1"
    memory.wrap_turn(lambda message, history: [])("x", [])
    assert memory.observe(case_id="case.1", outcome=FAILURE) is not None


def test_the_contribution_builds_one_observer_per_episode() -> None:
    """The ledger's identity is per episode, so the factory is called per case."""

    seen: list[str] = []

    def factory(case_id):
        seen.append(case_id)
        return RecordingObserver()

    contribution = outcome_lesson_contribution(
        state_dir=Path("/tmp/does-not-matter-13"), writer=FakeWriter(), observer_factory=factory
    )
    contribution.wrap_turn(lambda message, history: [], "case.1")
    contribution.wrap_turn(lambda message, history: [], "case.2")
    assert seen == ["case.1", "case.2"]


# -- the operator that only exists because the updater can see its own history ----------


def _arm_with_history(tmp_path: Path, channels, *, injections: int = 3, observer=None):
    """An arm that has injected one lesson into several episodes, all of them failures.

    The fake writer also writes a lesson per update, so the store is never only the seeded
    one -- which is realistic and is why the assertions below name the seeded lesson rather
    than the whole retrieval result.
    """

    memory = _memory(tmp_path, FakeWriter(("A lesson worth doubting.",)), channels=channels)
    if observer is not None:
        memory.observer = observer
    lesson = Lesson(text="A lesson worth doubting.", source_case="seed", outcome="failed")
    memory.store.append([lesson])
    for index in range(injections):
        case = f"case.{index}"
        memory.current_case = case
        seen: list = []
        memory.wrap_turn(lambda message, history: seen.append(history) or [])("do the thing", [])
        memory.observe(case_id=case, outcome={**FAILURE, "reward": 0.0})
    return memory, lesson


def test_a_lesson_that_never_helped_is_retired_when_the_channels_allow_it(tmp_path: Path) -> None:
    memory, lesson = _arm_with_history(
        tmp_path, ["terminal_outcome", "trajectory", "provenance_joins", "update_process_memory"]
    )
    assert lesson.lesson_id in memory.retired_lesson_ids()
    still_retrieved = {item.lesson_id for item in memory.injectable(query="do the thing")}
    assert lesson.lesson_id not in still_retrieved


def test_the_same_lesson_is_kept_when_the_channels_do_not_allow_it(tmp_path: Path) -> None:
    """The ablation in one assertion: without provenance and its own history the method has
    nothing to judge a lesson on, so it does not judge one."""

    memory, lesson = _arm_with_history(tmp_path, ["terminal_outcome", "trajectory"])
    assert memory.can_retire() is False
    assert memory.retired_lesson_ids() == frozenset()
    assert lesson.lesson_id in {item.lesson_id for item in memory.injectable(query="do the thing")}


def test_a_lesson_that_helped_once_is_not_retired(tmp_path: Path) -> None:
    """One success is evidence; a single failure is not."""

    memory = _memory(
        tmp_path, FakeWriter(("A lesson.",)),
        channels=["terminal_outcome", "provenance_joins", "update_process_memory"],
    )
    lesson = Lesson(text="A lesson.", source_case="seed", outcome="failed")
    memory.store.append([lesson])
    for index, reward in enumerate((0.0, 1.0, 0.0, 0.0)):
        case = f"case.{index}"
        memory.current_case = case
        memory.wrap_turn(lambda message, history: [])("x", [])
        memory.observe(case_id=case, outcome={**FAILURE, "reward": reward})
    assert memory.retired_lesson_ids() == frozenset()


def test_a_lesson_injected_too_few_times_is_not_retired(tmp_path: Path) -> None:
    """A single failure says more about the episode than about the lesson."""

    memory, _ = _arm_with_history(
        tmp_path, ["terminal_outcome", "provenance_joins", "update_process_memory"],
        injections=2,
    )
    assert memory.retired_lesson_ids() == frozenset()


def test_retirement_survives_a_restart_and_does_not_repeat(tmp_path: Path) -> None:
    channels = ["terminal_outcome", "provenance_joins", "update_process_memory"]
    memory, lesson = _arm_with_history(tmp_path, channels)
    first = memory.retire_ineffective()
    restarted = _memory(tmp_path, FakeWriter(("x",)), channels=channels)
    assert restarted.retired_lesson_ids() == frozenset({lesson.lesson_id})
    assert restarted.retire_ineffective() == ()  # already retired, not retired again


def test_retirement_is_visible_in_the_ledger(tmp_path: Path) -> None:
    observer = RecordingObserver()
    channels = ["terminal_outcome", "provenance_joins", "update_process_memory"]
    memory, _ = _arm_with_history(tmp_path, channels, observer=observer)
    retirements = [
        event for event in observer.events
        if (event.attributes or {}).get("operation") == "retire"
    ]
    assert retirements and retirements[0].artifact_ids


# -- retrieval diversity: the fix for redundancy lexical identity cannot see --------------


def test_the_top_k_are_not_five_ways_of_saying_one_thing(tmp_path: Path) -> None:
    """An updater asked the same question thirty times writes thirty paraphrases, and the
    top five by score are often one insight.  This is measured, not assumed: word overlap
    between real paraphrases came out at 0.2, so no lexical threshold can separate them."""

    store = LessonStore(tmp_path / "lessons.jsonl")
    store.append([
        Lesson(text="Check the booking date before cancelling.", source_case="case.a", outcome="failed"),
        Lesson(text="Verify the booking date before you cancel.", source_case="case.a", outcome="failed"),
        Lesson(text="Look up the booking date first when cancelling.", source_case="case.a", outcome="failed"),
        Lesson(text="Confirm the passenger name before acting.", source_case="case.b", outcome="failed"),
    ])
    hits = store.retrieve(query="cancel the booking", tools=(), limit=2)
    assert len(hits) == 2
    # one per source episode, rather than the two highest-scoring paraphrases of one insight
    assert {lesson.source_case for lesson in hits} == {"case.a", "case.b"}


def test_diversity_does_not_cost_recall_when_episodes_are_scarce(tmp_path: Path) -> None:
    """Fewer distinct episodes than asked for: fill the rest rather than return fewer."""

    store = LessonStore(tmp_path / "lessons.jsonl")
    store.append([
        Lesson(text="Check the booking date.", source_case="case.a", outcome="failed"),
        Lesson(text="Check the booking reference too.", source_case="case.a", outcome="failed"),
    ])
    assert len(store.retrieve(query="booking", tools=(), limit=2)) == 2


def test_diversity_is_a_ranking_not_a_filter(tmp_path: Path) -> None:
    """Nothing is withheld from the store; only the order of what reaches the model changes."""

    store = LessonStore(tmp_path / "lessons.jsonl")
    store.append([
        Lesson(text="Alpha booking rule.", source_case="a", outcome="failed"),
        Lesson(text="Beta booking rule.", source_case="b", outcome="failed"),
    ])
    assert len(store.load()) == 2
    assert len(store.retrieve(query="booking", limit=1)) == 1
