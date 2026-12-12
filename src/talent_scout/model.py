"""Bounded, loopback-only access to a local Ollama chat model."""

import json
import re
from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from http.client import HTTPConnection, HTTPException
from typing import Protocol, Self, TypeVar, cast

from langchain_core.messages import AIMessage, ToolCall
from langchain_core.tools import BaseTool
from langchain_core.utils.function_calling import convert_to_openai_tool
from pydantic import BaseModel, Field, ValidationError

Output = TypeVar("Output", bound=BaseModel)
_MAX_RESPONSE_BYTES = 1024 * 1024
_LOCAL_NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}(?::[a-zA-Z0-9][a-zA-Z0-9._-]{0,79})?")


class RecoverableResponse(BaseModel, ABC):
    """A structured batch whose independently valid observations can survive a malformed sibling."""

    @classmethod
    @abstractmethod
    def recover(cls, responses: Sequence[str]) -> Self | None: ...


class ModelError(RuntimeError):
    """Report a stable error without embedding model or request content."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class BoundModel(Protocol):
    def invoke(self, *, system: str, data: object) -> AIMessage: ...


class ChatModel(Protocol):
    def bind_tools(self, tools: Sequence[BaseTool]) -> BoundModel: ...

    def structured(self, schema: type[Output], *, system: str, data: object) -> Output: ...


class _Function(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    arguments: dict[str, object]


class _Call(BaseModel):
    function: _Function


class _Message(BaseModel):
    content: str = Field(default="", max_length=120_000)
    tool_calls: list[_Call] = Field(default_factory=list, max_length=4)


class _ChatResponse(BaseModel):
    message: _Message


@dataclass(frozen=True, slots=True)
class _OllamaBinding:
    model: "OllamaModel"
    tools: tuple[Mapping[str, object], ...]

    def invoke(self, *, system: str, data: object) -> AIMessage:
        schemas: list[dict[str, object]] = []
        for tool in self.tools:
            function = cast(dict[str, object], tool["function"])
            schemas.append(
                {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "enum": [function["name"]]},
                        "arguments": function["parameters"],
                    },
                    "required": ["name", "arguments"],
                    "additionalProperties": False,
                }
            )
        format_schema = schemas[0] if len(schemas) == 1 else {"oneOf": schemas}
        message = self.model._chat(
            system + " Return a compact JSON object with name and arguments. /no_think",
            data,
            {"tools": list(self.tools), "format": format_schema},
            num_predict=128,
        )
        functions = [call.function for call in message.tool_calls]
        if not functions and message.content:
            try:
                functions.append(_Function.model_validate_json(message.content, strict=True))
            except ValidationError:
                return AIMessage(content="")
        return AIMessage(
            content="",
            tool_calls=[
                ToolCall(name=function.name, args=function.arguments, id=f"ollama-{index}")
                for index, function in enumerate(functions)
            ],
        )


@dataclass(frozen=True, slots=True)
class OllamaModel:
    """Use only the fixed local API and local model tags."""

    model: str
    timeout: float = 35.0

    def __post_init__(self) -> None:
        if not _LOCAL_NAME.fullmatch(self.model) or re.search(
            r"(?:^|[.:-])cloud(?:$|[.:-])", self.model, re.IGNORECASE
        ):
            raise ValueError("Ollama requires a local model tag.")
        if not 0 < self.timeout <= 180:
            raise ValueError("Ollama timeout must be in (0, 180] seconds.")

    def bind_tools(self, tools: Sequence[BaseTool]) -> BoundModel:
        if not tools:
            raise ValueError("Bind at least one tool.")
        return _OllamaBinding(self, tuple(convert_to_openai_tool(tool) for tool in tools))

    def structured(self, schema: type[Output], *, system: str, data: object) -> Output:
        prompt = system + " Return compact JSON only. /no_think"
        # Indexed option choices are short even for a full six-posting batch.
        token_limit = 600 if issubclass(schema, RecoverableResponse) else 950
        rejected: list[str] = []
        for _ in range(2):
            try:
                response = self._chat(
                    prompt, data, {"format": schema.model_json_schema()}, num_predict=token_limit
                )
                result = schema.model_validate_json(response.content, strict=True)
                if rejected and issubclass(schema, RecoverableResponse):
                    recovered = schema.recover([response.content, *rejected])
                    if isinstance(recovered, schema):
                        return recovered
                return result
            except ValidationError:
                rejected.append(response.content)
                prompt = (
                    system
                    + " Repair the previous invalid output. Return only JSON conforming to the schema. /no_think"
                )
            except ModelError as error:
                if error.code != "invalid_model_output":
                    if rejected:
                        break
                    raise
                prompt = system + " Return only JSON conforming to the schema. /no_think"
        if rejected and issubclass(schema, RecoverableResponse):
            recovered = schema.recover(rejected)
            if isinstance(recovered, schema):
                return recovered
        raise ModelError("invalid_model_output")

    def _chat(
        self,
        system: str,
        data: object,
        mode: Mapping[str, object],
        *,
        num_predict: int,
    ) -> _Message:
        payload = json.dumps(
            {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system},
                    {
                        "role": "user",
                        "content": json.dumps(
                            data, ensure_ascii=False, allow_nan=False, separators=(",", ":")
                        ),
                    },
                ],
                "stream": False,
                "think": False,
                "options": {"temperature": 0, "num_ctx": 4096, "num_predict": num_predict},
                **mode,
            },
            ensure_ascii=False,
        ).encode("utf-8")
        conn = HTTPConnection("127.0.0.1", 11434, timeout=self.timeout)
        try:
            conn.request("POST", "/api/chat", body=payload, headers={"Content-Type": "application/json"})
            response = conn.getresponse()
            if response.status != 200:
                raise ModelError("model_unavailable")
            body = response.read(_MAX_RESPONSE_BYTES + 1)
        except (OSError, HTTPException):
            raise ModelError("model_unavailable") from None
        finally:
            conn.close()
        if len(body) > _MAX_RESPONSE_BYTES:
            raise ModelError("invalid_model_output")
        try:
            return _ChatResponse.model_validate_json(body, strict=True).message
        except ValidationError:
            raise ModelError("invalid_model_output") from None
