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
    for index, good in [(0, 2), (1, 0)]:
        payload = {"observations": [{"posting_index": index, "option_indices": [good, "2", False, -1]}]}
        responses.append(json.dumps({"message": {"content": json.dumps(payload)}}).encode())
    result = OllamaModel("qwen3:4b").structured(_BatchOutput, system="Extract", data=[])
    assert len(requests) == 2 and result.recovered
    assert {row.posting_index: row.option_indices for row in result.observations} == {0: [2], 1: [0]}
    assert requests[0]["format"] == _BatchOutput.model_json_schema()
    fields = _BatchOutput.model_json_schema()["$defs"]["_ProposedObservation"]["properties"]
    assert fields["option_indices"]["items"]["type"] == "integer"
    assert fields["option_indices"]["maxItems"] == 5
    assert set(fields) == {"posting_index", "option_indices"}


def test_indexed_answers_bind_to_local_option_and_exact_positive_source(
    transport: tuple[list[bytes], list[dict[str, object]]],
) -> None:
    from talent_scout.graph import _batch_data, _BatchOutput, _ground_skills
    from talent_scout.schemas import Posting

    texts = [
        "Qualifications:\nDevelop forecasting models using Python.\nNo experience with Rust is required.",
        "Requirements:\nConduct financial audits using PostgreSQL.",
    ]
    posts = [
        Posting(
            id=f"source-{i}",
            title="Audit analyst",
            board="example",
            employer="Example",
            location="Boston",
            url="https://example.test/role",
            description=text,
        )
        for i, text in enumerate(texts)
    ]
    docs = _batch_data(posts)
    ref = next(o["id"] for o in docs[0]["options"] if o["skill"] == "Python")
    ref2 = next(o["id"] for o in docs[1]["options"] if o["skill"] == "PostgreSQL")
    assert all("rust" != o["skill"].casefold() for o in docs[0]["options"])
    rows = [
        {"posting_index": 0, "option_indices": [ref, ref, 999]},
        {"posting_index": 1, "option_indices": [ref2]},
        {"posting_index": 999, "option_indices": [ref]},
    ]
    responses, requests = transport
    responses.append(json.dumps({"message": {"content": json.dumps({"observations": rows})}}).encode())
    result = OllamaModel("qwen3:4b").structured(_BatchOutput, system="Select", data=docs)
    assert len(requests) == 1
    observations = _ground_skills(result.observations, posts, docs)
    assert [(r.posting_id, [m.skill for m in r.skills]) for r in observations] == [
        ("source-0", ["Python"]),
        ("source-1", ["PostgreSQL"]),
    ]
    for index, row in enumerate(observations):
        assert row.skills[0].quote in texts[index]
        assert 3 <= len(row.skills[0].quote.split()) <= 8
    # Mutating the source evidence map cannot manufacture a true source reference.
    docs[0]["options"][ref]["evidence"] = "Unrelated words from a different posting."
    assert [r.posting_id for r in _ground_skills(result.observations, posts, docs)] == ["source-1"]
