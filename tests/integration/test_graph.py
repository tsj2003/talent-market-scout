"""Verify the compiled graph with durable checkpoints and controlled boundaries."""

from collections.abc import Sequence
from datetime import date
from pathlib import Path

from langchain_core.messages import AIMessage, ToolCall
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool
from langgraph.types import Command
from pydantic import BaseModel

from talent_scout.graph import build_graph
from talent_scout.model import BoundModel, ModelError
from talent_scout.schemas import MarketBrief, Posting, SearchQuery, SearchResult
from talent_scout.store import open_checkpointer

_TODAY = date(2026, 12, 12)


class _Source:
    def __init__(self, count: int) -> None:
        self.searches: list[SearchQuery] = []
        self.postings = [
            Posting(
                id=f"posting-{index}",
                title="Software Engineer",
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

    def bind_tools(self, tools: Sequence[BaseTool]) -> BoundModel:
        assert len(tools) == 1
        assert tools[0].name == "search_jobs"
        return self

    def invoke(self, *, system: str, data: object) -> AIMessage:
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
                        "posting_id": item["id"],
                        "skills": [
                            {"skill": "Postgres", "quote": "Python and PostgreSQL"},
                            {"skill": "Python", "quote": "Python and PostgreSQL"},
                            {"skill": "Capacity planning", "quote": "Capacity planning skills are essential"},
                            {"skill": "Rust", "quote": "Five years of Rust"},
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
        final = graph.invoke(Command(resume={"location": "Austin, Texas"}), config)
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


def test_sparse_search_broadening_and_untrusted_tool_args(tmp_path: Path) -> None:
    source = _Source(1)
    config: RunnableConfig = {"configurable": {"thread_id": "sparse"}}
    with open_checkpointer(tmp_path / "scout.sqlite3") as checkpoint:
        graph = build_graph(_Model(invalid_call=True), source, checkpoint, today=lambda: _TODAY, target=2)
        final = graph.invoke({"request": {"role": "Software Engineer", "location": "Austin, Texas"}}, config)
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
        result = graph.invoke({"request": {"role": "Software Engineer", "location": "Austin, Texas"}}, config)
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
        result = graph.invoke({"request": {"role": "Software Engineer", "location": "Austin, Texas"}}, config)
    brief = MarketBrief.model_validate(result["brief"])
    assert brief.metrics.postings == 2
    assert {skill.name: skill.count for skill in brief.metrics.skills} == {"PostgreSQL": 2, "Python": 2}
    assert any("local model was unavailable" in note for note in brief.run_notes.assumptions)
