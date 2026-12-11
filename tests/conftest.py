"""Run the real local API and graph with invented provider records in tests."""

from collections.abc import Iterator, Sequence
from datetime import date, timedelta
from pathlib import Path
from threading import Thread
from typing import TypeVar

import pytest
from langchain_core.messages import AIMessage, ToolCall
from langchain_core.tools import BaseTool
from pydantic import BaseModel

from talent_scout.config import disable_telemetry
from talent_scout.model import BoundModel, ModelError
from talent_scout.schemas import Posting, Salary, SearchQuery, SearchResult
from talent_scout.server import ScoutServer
from talent_scout.service import Service

Output = TypeVar("Output", bound=BaseModel)
REFERENCE = date(2026, 12, 12)
disable_telemetry()


class LocalTestModel:
    def bind_tools(self, tools: Sequence[BaseTool]) -> BoundModel:
        assert {tool.name for tool in tools} == {"search_jobs"}
        return self

    def invoke(self, *, system: str, data: object) -> AIMessage:
        call = ToolCall(name="search_jobs", id="local-test-tool", args={"option": "coverage"})
        return AIMessage(content="", tool_calls=[call])

    def structured(self, schema: type[Output], *, system: str, data: object) -> Output:
        if "observations" in schema.model_fields:
            return schema.model_validate({"observations": []})
        raise ModelError("invalid_model_output")


class LocalTestSource:
    def search(self, query: SearchQuery) -> SearchResult:
        posts = [
            Posting(
                id=f"local-job-{index}",
                title="Software Engineer",
                employer=f"Example Employer {index % 4 + 1}",
                location=query.location,
                published_at=REFERENCE - timedelta(days=index),
                workplace="onsite",
                url=f"https://example.test/postings/{index}",
                description="Build production APIs in Python and Postgres.",
                salaries=[
                    Salary(minimum=120_000 + index * 100, maximum=170_000, currency="USD", period="year")
                ],
                board=f"test-board-{index % 4 + 1}",
            )
            for index in range(14 if query.location == "San Francisco" else 7)
            if index < query.days
        ]
        return SearchResult(
            source="test-fixture",
            postings=posts[: query.target],
            match_count=len(posts),
            boards=["test-board-1", "test-board-2", "test-board-3", "test-board-4"],
        )


@pytest.fixture
def service(tmp_path: Path) -> Iterator[Service]:
    service = Service(
        tmp_path / "local-data", LocalTestModel(), LocalTestSource, today=lambda: REFERENCE, target=12
    )
    try:
        yield service
    finally:
        service.close()


@pytest.fixture
def app_url(service: Service) -> Iterator[str]:
    http = ScoutServer(service, 0)
    thread = Thread(target=http.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{http.server_port}"
    finally:
        http.shutdown()
        http.server_close()
        thread.join(timeout=5)
