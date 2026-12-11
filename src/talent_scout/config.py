"""Load validated local settings without evaluating shell or dotenv code."""

import os
from pathlib import Path
from typing import Literal

from pydantic import Field

from .schemas import Contract


class Settings(Contract):
    data_dir: Path = Path("data")
    snapshot: Path = Path("data/ashby.json")
    jobs_mode: Literal["snapshot", "live"] = "snapshot"
    model: str = "qwen3:4b"
    target: int = Field(default=30, ge=1, le=500)
    port: int = Field(default=8765, ge=1024, le=65535)
    public_origin: str | None = None
    model_timeout: float = Field(default=75, gt=0, le=180)
    boards: str = ""

    @classmethod
    def load(cls, dotenv: Path = Path(".env")) -> "Settings":
        file_values: dict[str, str] = {}
        if dotenv.is_file():
            with dotenv.open(encoding="utf-8") as handle:
                content = handle.read(16_385)
            if len(content) > 16_384:
                raise ValueError("The .env file exceeds 16 KiB.")
            for line in content.splitlines():
                key, found, value = line.strip().partition("=")
                if found and key.startswith("SCOUT_"):
                    file_values[key] = value.strip()
        values: dict[str, str] = {}
        for field in cls.model_fields:
            variable = f"SCOUT_{field.upper()}"
            if setting := os.environ.get(variable, file_values.get(variable)):
                values[field] = setting
        return cls.model_validate(values)

    def board_ids(self, defaults: tuple[str, ...]) -> tuple[str, ...]:
        if not self.boards:
            return defaults
        return tuple(part.strip() for part in self.boards.split(","))


def disable_telemetry() -> None:
    """Keep inherited LangChain and LangSmith tracing settings out of this process."""
    flags = ("LANGSMITH_TRACING", "LANGCHAIN_TRACING", "LANGCHAIN_TRACING_V2", "LANGSMITH_OTEL_ENABLED")
    for name in flags:
        os.environ[name] = "false"
