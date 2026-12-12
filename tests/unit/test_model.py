"""Exercise the actual model transport contract without a running model server."""

import json

import pytest
from langchain_core.tools import tool
from pydantic import BaseModel

from talent_scout import model as model_module
from talent_scout.model import ModelError, OllamaModel


class _Result(BaseModel):
    count: int


class _Response:
    status = 200

    def __init__(self, body: bytes) -> None:
        self.body = body

    def read(self, size: int) -> bytes:
        return self.body[:size]


@pytest.fixture
def transport(monkeypatch: pytest.MonkeyPatch) -> tuple[list[bytes], list[dict[str, object]]]:
    responses: list[bytes] = []
    requests: list[dict[str, object]] = []

    class _Connection:
        def __init__(self, host: str, port: int, *, timeout: float) -> None:
            assert (host, port) == ("127.0.0.1", 11434)
            assert timeout > 0

        def request(self, method: str, path: str, *, body: bytes, headers: dict[str, str]) -> None:
            assert (method, path) == ("POST", "/api/chat")
            assert headers == {"Content-Type": "application/json"}
            requests.append(json.loads(body))

        def getresponse(self) -> _Response:
            return _Response(responses.pop(0))

        def close(self) -> None:
            return None

    monkeypatch.setattr(model_module, "HTTPConnection", _Connection)
    return responses, requests


def test_bound_langchain_tool_call(transport: tuple[list[bytes], list[dict[str, object]]]) -> None:
    responses, requests = transport
    responses.append(
        b'{"message":{"tool_calls":[{"function":{"name":"jobs","arguments":{"option":"recent"}}}]}}'
    )

    @tool("jobs")
    def search(option: str) -> str:
        """Search for jobs using a predefined option."""
        return option

    reply = OllamaModel("qwen3:4b").bind_tools([search]).invoke(system="Choose a search.", data=["recent"])
    assert reply.tool_calls[0]["args"] == {"option": "recent"}
    assert reply.tool_calls[0]["name"] == "jobs"
    tools = requests[0]["tools"]
    assert isinstance(tools, list)
    assert tools[0]["function"]["name"] == "jobs"
    assert tools[0]["function"]["parameters"]["properties"]["option"]["type"] == "string"


def test_structured_ollama_json_retries_with_schema(
    transport: tuple[list[bytes], list[dict[str, object]]],
) -> None:
    responses, requests = transport
    responses.extend(
        [b'{"message":{"content":"{\\"count\\":\\"wrong\\"}"}}', b'{"message":{"content":"{\\"count\\":3}"}}']
    )
    result = OllamaModel("qwen3:4b").structured(_Result, system="Count", data=[1, 2, 3])
    assert result.count == 3
    assert len(requests) == 2
    assert requests[0]["format"] == _Result.model_json_schema()


def test_structured_ollama_limits_malformed_retries(
    transport: tuple[list[bytes], list[dict[str, object]]],
) -> None:
    responses, requests = transport
    responses.extend([b'{"unexpected":true}', b'{"message":{"content":"not JSON"}}'])
    with pytest.raises(ModelError, match="^invalid_model_output$"):
        OllamaModel("qwen3:4b").structured(_Result, system="Count", data=[])
    assert len(requests) == 2


@pytest.mark.parametrize(
    "model_name", ["https://example.invalid/model", "qwen3-vl:235b-cloud", "gemini:cloud"]
)
def test_model_rejects_nonlocal_identifiers(model_name: str) -> None:
    with pytest.raises(ValueError, match="local model tag"):
        OllamaModel(model_name)


def test_bound_model_json_envelope_uses_the_bound_tool_schema(
    transport: tuple[list[bytes], list[dict[str, object]]],
) -> None:
    responses, requests = transport
    responses.append(
        json.dumps(
            {"message": {"content": json.dumps({"name": "jobs", "arguments": {"option": "coverage"}})}}
        ).encode()
    )

    @tool("jobs")
    def search(option: str) -> str:
        """Search through one approved option."""
        return option

    binding = OllamaModel("qwen3:4b").bind_tools([search])
    result = binding.invoke(system="Choose one option", data=["coverage"])
    assert result.tool_calls[0]["name"] == search.name
    assert result.tool_calls[0]["args"] == {"option": "coverage"}
    format_schema = requests[0]["format"]
    assert isinstance(format_schema, dict)
    assert format_schema["properties"]["name"]["enum"] == ["jobs"]
    assert format_schema["properties"]["arguments"]["required"] == ["option"]


def test_retry_preserves_valid_sibling_observations_from_both_attempts(
    transport: tuple[list[bytes], list[dict[str, object]]],
) -> None:
    from talent_scout.graph import _BatchOutput

    responses, requests = transport
    failed = {"skill": "Inference", "quote": "one two three four five six seven eight nine ten"}
    for pid, good in [
        ("first", {"skill": "Python", "quote": "Develop models using Python."}),
        ("second", {"skill": "Rust", "quote": "Develop services using Rust."}),
    ]:
        payload = {"observations": [{"posting_id": pid, "skills": [good, failed]}]}
        responses.append(json.dumps({"message": {"content": json.dumps(payload)}}).encode())
    result = OllamaModel("qwen3:4b").structured(_BatchOutput, system="Extract", data=[])
    assert len(requests) == 2 and result.recovered
    assert {row.posting_id: [item.skill for item in row.skills] for row in result.observations} == {
        "first": ["Python"],
        "second": ["Rust"],
    }


def test_malformed_attempt_recovers_short_citation_from_that_posting_only(
    transport: tuple[list[bytes], list[dict[str, object]]],
) -> None:
    from talent_scout.graph import _BatchOutput, _ground_skills

    text = "Qualifications:\nDemonstrate fluency in Portuguese when interpreting court proceedings."
    docs = [{"id": "listing", "description": text}, {"id": "other", "description": "Manage external audits."}]
    responses, requests = transport
    rows = [
        {"posting_id": pid, "skills": [{"skill": "Portuguese fluency", "quote": "in Portuguese"}]}
        for pid in ("listing", "other")
    ]
    responses.extend(
        [
            json.dumps({"message": {"content": json.dumps({"observations": rows})}}).encode(),
            b'{"message":{"content":"bad"}}',
        ]
    )
    result = OllamaModel("qwen3:4b").structured(_BatchOutput, system="Extract", data=docs)
    assert result.recovered and len(requests) == 2
    assert [r.posting_id for r in result.observations] == ["listing"]
    grounded = _ground_skills(result.observations, {"listing": text, "other": "Manage external audits."})
    assert grounded[0].skills[0].skill == "Portuguese fluency"
    assert grounded[0].skills[0].quote in text and 3 <= len(grounded[0].skills[0].quote.split()) <= 8
