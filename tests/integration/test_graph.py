"""Verify the compiled graph with durable checkpoints and controlled boundaries."""

from collections.abc import Sequence
from datetime import date
from pathlib import Path
from threading import Barrier, Event, Lock
from typing import TypedDict

import pytest
from langchain_core.messages import AIMessage, ToolCall
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command
from pydantic import BaseModel, ValidationError

from talent_scout.graph import ScoutState, build_graph
from talent_scout.jobs import AshbySource
from talent_scout.model import BoundModel, ModelError
from talent_scout.schemas import MarketBrief, PlanDecision, Posting, SearchAttempt, SearchQuery, SearchResult
from talent_scout.store import open_checkpointer

_TODAY = date(2026, 12, 12)


class _Source:
    def __init__(self, count: int) -> None:
        self.searches: list[SearchQuery] = []
        self.postings = [
            Posting(
                id=f"posting-{index}",
                title=f"Software Engineer {index}",
                employer="Example Works",
                location="Austin, Texas",
                published_at=_TODAY,
                description="Required experience with Python and PostgreSQL. Capacity planning skills are essential.",
                url=f"https://example.com/jobs/{index}",
                board="example",
            )
            for index in range(count)
        ]

    def search(self, query: SearchQuery) -> SearchResult:
        self.searches.append(query)
        return SearchResult(source="test", postings=self.postings, boards=["example"])


class _Model:
    def __init__(self, *, invalid_call: bool = False, unavailable: bool = False) -> None:
        self.batch_sizes: list[int] = []
        self.invalid_call = invalid_call
        self.unavailable = unavailable
        self.tool_calls = 0

    def bind_tools(self, tools: Sequence[BaseTool]) -> BoundModel:
        assert len(tools) == 1
        assert tools[0].name == "search_jobs"
        return self

    def invoke(self, *, system: str, data: object) -> AIMessage:
        self.tool_calls += 1
        if self.unavailable:
            raise ModelError("model_unavailable")
        args = (
            {"option": "recent", "url": "https://example.invalid"}
            if self.invalid_call
            else {"option": "recent"}
        )
        return AIMessage(content="", tool_calls=[ToolCall(name="search_jobs", args=args, id="choice")])

    def structured[Output: BaseModel](self, schema: type[Output], *, system: str, data: object) -> Output:
        if self.unavailable:
            raise ModelError("model_unavailable")
        assert isinstance(data, list)
        self.batch_sizes.append(len(data))
        return schema.model_validate(
            {
                "observations": [
                    {
                        "posting_index": item["posting_index"],
                        "option_indices": [
                            next(
                                (
                                    o["id"]
                                    for o in item["options"]
                                    if o["skill"].casefold() == "capacity planning"
                                ),
                                999,
                            ),
                            1000,
                        ],
                    }
                    for item in data
                ]
            }
        )


def test_checkpoint_resume_reasks_vague_answers_then_searches(tmp_path: Path) -> None:
    database = tmp_path / "scout.sqlite3"
    config: RunnableConfig = {"configurable": {"thread_id": "same-thread"}}
    source = _Source(1)
    model = _Model()
    with open_checkpointer(database) as checkpoint:
        graph = build_graph(model, source, checkpoint, today=lambda: _TODAY, target=1)
        graph.invoke({"request": {"role": "Engineer", "location": "Texas"}}, config)
        snapshot = graph.get_state(config)
        assert snapshot.next == ("clarify",)
        assert [question["key"] for question in snapshot.interrupts[0].value["questions"]] == [
            "role",
            "location",
        ]
    assert not source.searches

    with open_checkpointer(database) as checkpoint:
        graph = build_graph(model, source, checkpoint, today=lambda: _TODAY, target=1)
        graph.invoke(Command(resume={"role": "Software", "location": "Not sure"}), config)
        snapshot = graph.get_state(config)
        assert [question["key"] for question in snapshot.interrupts[0].value["questions"]] == ["location"]
    assert not source.searches

    with open_checkpointer(database) as checkpoint:
        graph = build_graph(model, source, checkpoint, today=lambda: _TODAY, target=1)
        graph.invoke(Command(resume={"location": "Austin, Texas"}), config)
        snapshot = graph.get_state(config)
        assert snapshot.next == ("review_plan",)
        assert snapshot.interrupts[0].value["kind"] == "plan_approval"
        proposal = SearchQuery.model_validate(snapshot.interrupts[0].value["plan"])
        assert proposal.location == "Austin, Texas"
        assert proposal.titles[0] == "Software Engineer"
        assert model.tool_calls == 0
        assert not source.searches
    with open_checkpointer(database) as checkpoint:
        graph = build_graph(model, source, checkpoint, today=lambda: date(2027, 1, 1), target=1)
        final = graph.invoke(Command(resume={"action": "approve"}), config)
        brief = MarketBrief.model_validate(final["brief"])
        assert graph.get_state(config).next == ()
    assert [record.answer for record in brief.run_notes.clarifications] == [
        "Software",
        "Not sure",
        "Austin, Texas",
    ]
    assert len(source.searches) == 1
    assert source.searches[0].titles == ["Software Engineer"]
    assert source.searches[0].location == "Austin, Texas"
    assert brief.run_notes.attempts[0].choice == "model"
    assert brief.run_notes.approval is not None
    assert brief.run_notes.approval.approved == brief.run_notes.approval.proposed == proposal
    assert brief.run_notes.as_of == _TODAY


def test_sparse_search_broadening_and_untrusted_tool_args(tmp_path: Path) -> None:
    source = _Source(1)
    config: RunnableConfig = {"configurable": {"thread_id": "sparse"}}
    with open_checkpointer(tmp_path / "scout.sqlite3") as checkpoint:
        graph = build_graph(_Model(invalid_call=True), source, checkpoint, today=lambda: _TODAY, target=2)
        graph.invoke({"request": {"role": "Software Engineer", "location": "Austin, Texas"}}, config)
        final = graph.invoke(Command(resume={"action": "approve"}), config)
    brief = MarketBrief.model_validate(final["brief"])
    assert brief.metrics.postings == 1
    assert [attempt.choice for attempt in brief.run_notes.attempts] == ["fallback"] * 3
    assert [attempt.added for attempt in brief.run_notes.attempts] == [1, 0, 0]
    assert [query.days for query in source.searches] == [30, 60, 90]
    assert all(query.location == "Austin, Texas" for query in source.searches)
    assert any("valid search tool call" in note for note in brief.run_notes.assumptions)


def test_large_run_batches_and_drops_ungrounded_skills(tmp_path: Path) -> None:
    source = _Source(205)
    model = _Model()
    config: RunnableConfig = {"configurable": {"thread_id": "large"}}
    with open_checkpointer(tmp_path / "scout.sqlite3") as checkpoint:
        graph = build_graph(model, source, checkpoint, today=lambda: _TODAY, target=205)
        graph.invoke({"request": {"role": "Software Engineer", "location": "Austin, Texas"}}, config)
        result = graph.invoke(Command(resume={"action": "approve"}), config)
    brief = MarketBrief.model_validate(result["brief"])
    assert brief.metrics.postings == 205
    assert sum(model.batch_sizes) == 205
    assert max(model.batch_sizes) == 6
    assert len(source.searches) == 1
    assert {skill.name: skill.count for skill in brief.metrics.skills} == {
        "PostgreSQL": 205,
        "Python": 205,
        "Capacity planning": 205,
    }


def test_unavailable_model_keeps_executing_real_analysis_path(tmp_path: Path) -> None:
    config: RunnableConfig = {"configurable": {"thread_id": "unavailable"}}
    with open_checkpointer(tmp_path / "scout.sqlite3") as checkpoint:
        graph = build_graph(_Model(unavailable=True), _Source(2), checkpoint, today=lambda: _TODAY, target=2)
        graph.invoke({"request": {"role": "Software Engineer", "location": "Austin, Texas"}}, config)
        result = graph.invoke(Command(resume={"action": "approve"}), config)
    brief = MarketBrief.model_validate(result["brief"])
    assert brief.metrics.postings == 2
    assert {skill.name: skill.count for skill in brief.metrics.skills} == {"PostgreSQL": 2, "Python": 2}
    assert any("local model was unavailable" in note for note in brief.run_notes.assumptions)


def test_review_rejects_invalid_edits_then_executes_approved_plan(tmp_path: Path) -> None:
    source = _Source(1)
    model = _Model(invalid_call=True)
    config: RunnableConfig = {"configurable": {"thread_id": "edits"}}
    with open_checkpointer(tmp_path / "scout.sqlite3") as checkpoint:
        graph = build_graph(model, source, checkpoint, today=lambda: _TODAY)
        graph.invoke({"request": {"role": "Software Engineer", "location": "Austin, Texas"}}, config)
        invalid_edits: list[dict[str, object]] = [
            {"as_of": "2000-01-01"},
            {"days": 0},
            {"target": 501},
            {"titles": []},
            {},
        ]
        for edits in invalid_edits:
            graph.invoke(Command(resume={"action": "edit", "edits": edits}), config)
            interrupted = graph.get_state(config).interrupts[0].value
            assert interrupted["kind"] == "plan_approval"
            assert interrupted["error"]
            assert interrupted["plan"]["days"] == 30
            assert source.searches == []
            assert model.tool_calls == 0
        decision = PlanDecision.model_validate(
            {
                "action": "edit",
                "edits": {
                    "titles": ["Platform Engineer", "Cloud Engineer"],
                    "location": "Toronto",
                    "work_mode": "hybrid",
                    "seniority": "Lead contact sample@example.com",
                    "days": 125,
                    "target": 3,
                },
            }
        )
        payload = decision.model_dump(mode="json", exclude_none=True)
        result = graph.invoke(Command(resume=payload), config)
    brief = MarketBrief.model_validate(result["brief"])
    approval = brief.run_notes.approval
    assert approval and approval.action == "edit"
    assert approval.proposed.titles[0] == "Software Engineer"
    assert approval.approved == source.searches[0]
    assert approval.approved.seniority == "Lead contact [redacted]"
    assert [query.days for query in source.searches] == [125, 155, 180]
    assert all(
        query.as_of == _TODAY and query.location == "Toronto" and query.target == 3
        for query in source.searches
    )
    assert all(
        query.titles == ["Platform Engineer", "Cloud Engineer"] and query.work_mode == "hybrid"
        for query in source.searches
    )
    assert brief.request.role == "Platform Engineer"
    assert brief.request.location == "Toronto"
    assert "Platform Engineer in Toronto" in brief.summary
    assert "sample@example.com" not in brief.model_dump_json()
    old_record = brief.model_dump(mode="json")
    del old_record["run_notes"]["approval"]
    assert MarketBrief.model_validate(old_record).run_notes.approval is None


class _OverlappingModel(_Model):
    def __init__(self) -> None:
        super().__init__()
        self.ready = Barrier(3, timeout=5)
        self.last_finished = Event()
        self.lock = Lock()
        self.active = 0
        self.peak = 0

    def structured[Output: BaseModel](self, schema: type[Output], *, system: str, data: object) -> Output:
        assert isinstance(data, list)
        first = data[0]["title"]
        with self.lock:
            self.active += 1
            self.peak = max(self.peak, self.active)
        try:
            self.ready.wait()
            if first == "Software Engineer 6":
                raise ModelError("invalid_model_output")
            if first == "Software Engineer 0":
                assert self.last_finished.wait(5)
            result = super().structured(schema, system=system, data=data)
            if first == "Software Engineer 12":
                self.last_finished.set()
            return result
        finally:
            with self.lock:
                self.active -= 1


def test_send_workers_overlap_and_reduce_in_source_order_after_partial_failure(tmp_path: Path) -> None:
    source = _Source(18)
    model = _OverlappingModel()
    config: RunnableConfig = {"configurable": {"thread_id": "fan-out"}}
    with open_checkpointer(tmp_path / "scout.sqlite3") as checkpoint:
        graph = build_graph(model, source, checkpoint, today=lambda: _TODAY, target=18)
        graph.invoke({"request": {"role": "Software Engineer", "location": "Austin, Texas"}}, config)
        final = graph.invoke(Command(resume={"action": "approve"}), config)
        workers = [task.name for snapshot in graph.get_state_history(config) for task in snapshot.tasks]
        assert workers.count("analyse_batch") == 3
        assert workers.count("analyse") == workers.count("merge_analysis") == workers.count("brief") == 1
    assert model.peak == 3
    assert [item["posting_id"] for item in final["observations"]] == [
        f"posting-{index}" for index in (*range(6), *range(12, 18))
    ]
    brief = MarketBrief.model_validate(final["brief"])
    assert brief.metrics.postings == 18
    assert {skill.name: skill.count for skill in brief.metrics.skills} == {
        "Python": 18,
        "PostgreSQL": 18,
        "Capacity planning": 12,
    }
    assert sum("analysis output could not be validated" in note for note in brief.run_notes.assumptions) == 1


def test_empty_source_at_window_limit_writes_brief_without_sending_empty_batch(tmp_path: Path) -> None:
    source = _Source(0)
    model = _Model(invalid_call=True)
    config: RunnableConfig = {"configurable": {"thread_id": "empty"}}
    with open_checkpointer(tmp_path / "scout.sqlite3") as checkpoint:
        graph = build_graph(model, source, checkpoint, today=lambda: _TODAY)
        graph.invoke({"request": {"role": "Software Engineer", "location": "Austin, Texas"}}, config)
        result = graph.invoke(Command(resume={"action": "edit", "edits": {"days": 180}}), config)
    brief = MarketBrief.model_validate(result["brief"])
    assert brief.metrics.postings == 0
    assert brief.evidence == []
    assert len(source.searches) == 1
    assert model.batch_sizes == []


class _LegacyState(TypedDict):
    request: dict[str, object]
    clarifications: list[dict[str, object]]
    plan: dict[str, object]
    attempts: list[dict[str, object]]
    postings: list[dict[str, object]]
    assumptions: list[str]


@pytest.mark.parametrize(("pending", "fetched"), [("fetch", False), ("fetch", True), ("analyse", True)])
def test_recover_checkpoint_from_before_approval_and_send(
    tmp_path: Path, pending: str, fetched: bool
) -> None:
    database = tmp_path / "legacy.sqlite3"
    config: RunnableConfig = {"configurable": {"thread_id": "existing-thread"}}
    source, model = _Source(1), _Model()
    plan = SearchQuery(
        titles=["Software Engineer"], location="Austin, Texas", target=2, days=30, as_of=_TODAY
    )
    attempt = SearchAttempt(
        attempt=1, query=plan, source="test", boards=["example"], matched=1, added=1, choice="model"
    )
    old_state: _LegacyState = {
        "request": {"role": plan.titles[0], "location": plan.location},
        "clarifications": [],
        "plan": plan.model_dump(mode="json"),
        "attempts": [attempt.model_dump(mode="json")] if fetched else [],
        "postings": [source.postings[0].model_dump(mode="json")] if fetched else [],
        "assumptions": [],
    }
    with open_checkpointer(database) as checkpoint:
        previous: StateGraph[_LegacyState, None, _LegacyState, _LegacyState] = StateGraph(_LegacyState)
        previous.add_node(pending, lambda state: state)
        previous.add_edge(START, pending)
        previous.add_edge(pending, END)
        legacy = previous.compile(checkpointer=checkpoint, interrupt_before=[pending])
        legacy.invoke(old_state, config)
        assert legacy.get_state(config).next == (pending,)
    with open_checkpointer(database) as checkpoint:
        graph = build_graph(model, source, checkpoint)
        result = graph.invoke(None, config)
        assert source.searches == []
        if not fetched:
            assert graph.get_state(config).interrupts[0].value["kind"] == "plan_approval"
            assert model.tool_calls == 0
            result = graph.invoke(Command(resume={"action": "edit", "edits": {"target": 1}}), config)
            assert len(source.searches) == 1
        assert graph.get_state(config).next == ()
        brief = MarketBrief.model_validate(result["brief"])
    assert (brief.run_notes.approval is None) == fetched
    assert brief.metrics.postings == 1
    assert model.batch_sizes == [1]
    assert "Capacity planning" in {skill.name for skill in brief.metrics.skills}


def test_resumed_discipline_preserves_level_and_occupation_through_execution(tmp_path: Path) -> None:
    config: RunnableConfig = {"configurable": {"thread_id": "level-and-discipline"}}
    database = tmp_path / "scout.sqlite3"
    source = _Source(1)
    model = _Model()
    with open_checkpointer(database) as checkpoint:
        graph = build_graph(model, source, checkpoint, today=lambda: _TODAY, target=1)
        graph.invoke({"request": {"role": "Sr. Engineer", "location": "a city in Texas"}}, config)
        graph.invoke(Command(resume={"role": "Not sure", "location": "No preference"}), config)
        assert graph.get_state(config).next == ("clarify",)
    with open_checkpointer(database) as checkpoint:
        graph = build_graph(model, source, checkpoint, today=lambda: _TODAY, target=1)
        graph.invoke(Command(resume={"role": "Software", "location": "statewide"}), config)
        proposal = SearchQuery.model_validate(graph.get_state(config).interrupts[0].value["plan"])
        assert (proposal.titles[0], proposal.seniority, proposal.location) == (
            "Software Engineer",
            "senior",
            "Texas",
        )
        assert not source.searches
    with open_checkpointer(database) as checkpoint:
        graph = build_graph(model, source, checkpoint, today=lambda: _TODAY, target=1)
        completed = graph.invoke(Command(resume={"action": "approve"}), config)
    final = MarketBrief.model_validate(completed["brief"])
    assert [entry.answer for entry in final.run_notes.clarifications] == [
        "Not sure",
        "No preference",
        "Software",
        "statewide",
    ]
    assert len(source.searches) == 1
    assert source.searches[0].titles == ["Software Engineer"]
    assert source.searches[0].seniority == final.request.seniority == "senior"


@pytest.mark.parametrize("role", ["ML Engineer", "Machine Learning Engineer"])
def test_sparse_recent_search_includes_approved_synonyms(tmp_path: Path, role: str) -> None:
    titles = ("ML Engineer", "Machine Learning Engineer", "Machine Learning Scientist", "Engineer")
    rows = [
        {
            "title": title,
            "isListed": True,
            "jobUrl": f"https://jobs.ashbyhq.com/ramp/role-{index}",
            "location": "Austin",
            "publishedAt": "2026-12-10T00:00:00Z",
        }
        for index, title in enumerate(titles)
    ]
    source = AshbySource(("ramp",), fetch=lambda _board, _timeout: {"apiVersion": "1", "jobs": rows})
    config: RunnableConfig = {"configurable": {"thread_id": "aliases"}}
    with open_checkpointer(tmp_path / "scout.sqlite3") as checkpoint:
        graph = build_graph(_Model(), source, checkpoint, today=lambda: _TODAY, target=2)
        graph.invoke({"request": {"role": role, "location": "Austin"}}, config)
        completed = graph.invoke(Command(resume={"action": "approve"}), config)
    final = MarketBrief.model_validate(completed["brief"])
    assert {item.title for item in final.evidence} == set(titles[:2])
    assert [attempt.added for attempt in final.run_notes.attempts] == [1, 1]
    first, second = final.run_notes.attempts
    assert first.query.titles == [role]
    assert set(second.query.titles) == set(titles[:2])


def test_state_exposes_nested_domain_contracts_and_rejects_invalid_checkpoint_records() -> None:
    schema = ScoutState.model_json_schema()
    properties = schema["properties"]
    assert properties["request"]["$ref"] == "#/$defs/HiringRequest"
    assert properties["postings"]["items"]["$ref"] == "#/$defs/Posting"
    assert properties["attempts"]["items"]["$ref"] == "#/$defs/SearchAttempt"
    assert properties["batch_results"]["additionalProperties"]["$ref"] == "#/$defs/_BatchResult"
    with pytest.raises(ValidationError) as caught:
        ScoutState.model_validate(
            {"request": {}, "batch_results": {"0": {"observations": [{}], "caveat": None}}}
        )
    assert ("batch_results", "0", "observations", 0, "posting_id") in {
        e["loc"] for e in caught.value.errors()
    }


@pytest.mark.parametrize("recover_missing", [True, False])
def test_indexed_retry_is_scoped_and_reports_verified_posting_coverage(
    tmp_path: Path, recover_missing: bool
) -> None:
    class SelectedModel(_Model):
        def __init__(self) -> None:
            super().__init__()
            self.requests: list[list[str]] = []

        def structured[Output: BaseModel](self, schema: type[Output], *, system: str, data: object) -> Output:
            assert isinstance(data, list)
            self.requests.append([r["title"] for r in data])
            doc = data[0]
            option = next(o for o in doc["options"] if o["skill"].casefold() == "capacity planning")
            option_id = option["id"] if len(self.requests) == 1 or recover_missing else 1000
            return schema.model_validate(
                {"observations": [{"posting_index": 0, "option_indices": [option_id]}]}
            )

    model = SelectedModel()
    source = _Source(2)
    config: RunnableConfig = {"configurable": {"thread_id": "selection-coverage"}}
    with open_checkpointer(tmp_path / "coverage.sqlite3") as checkpoint:
        graph = build_graph(model, source, checkpoint, today=lambda: _TODAY, target=2)
        graph.invoke({"request": {"role": "Software Engineer", "location": "Austin, Texas"}}, config)
        state = graph.invoke(Command(resume={"action": "approve"}), config)
    brief = MarketBrief.model_validate(state["brief"])
    assert model.requests == [["Software Engineer 0", "Software Engineer 1"], ["Software Engineer 1"]]
    covered = 2 if recover_missing else 1
    assert len(state["observations"]) == covered
    assert [r["posting_id"] for r in state["observations"]] == [f"posting-{i}" for i in range(covered)]
    assert all(
        row["skills"][0]["quote"] in source.postings[i].description
        for i, row in enumerate(state["observations"])
    )
    assert any(
        f"verified {covered} distinct selections across {covered} of 2" in note
        for note in brief.run_notes.assumptions
    )
    assert {i.name: i.count for i in brief.metrics.skills}["Capacity planning"] == covered


def test_unchosen_open_vocabulary_option_never_becomes_a_counted_model_skill(tmp_path: Path) -> None:
    class SelectOnlyPython(_Model):
        def structured[Output: BaseModel](self, schema: type[Output], *, system: str, data: object) -> Output:
            assert isinstance(data, list) and len(data) == 1
            options = {o["skill"].casefold(): o["id"] for o in data[0]["options"]}
            assert "capacity planning" in options
            return schema.model_validate(
                {"observations": [{"posting_index": 0, "option_indices": [options["python"]]}]}
            )

    config: RunnableConfig = {"configurable": {"thread_id": "rank-options"}}
    with open_checkpointer(tmp_path / "rank-options.sqlite3") as checkpoint:
        graph = build_graph(SelectOnlyPython(), _Source(1), checkpoint, today=lambda: _TODAY, target=1)
        graph.invoke({"request": {"role": "Software Engineer", "location": "Austin, Texas"}}, config)
        state = graph.invoke(Command(resume={"action": "approve"}), config)
    assert [item["skill"] for item in state["observations"][0]["skills"]] == ["Python"]
    brief = MarketBrief.model_validate(state["brief"])
    assert {i.name for i in brief.metrics.skills} == {"Python", "PostgreSQL"}
