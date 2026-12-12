"""Measure selected skill coverage through the real graph and local model on fixed posting IDs."""

import argparse
import hashlib
import json
from datetime import date
from pathlib import Path

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from pydantic import BaseModel

from talent_scout.config import disable_telemetry
from talent_scout.graph import build_graph
from talent_scout.model import OllamaModel
from talent_scout.schemas import MarketBrief, Posting, SearchQuery, SearchResult, SkillObservation

ROOT = Path(__file__).resolve().parents[1]


class Labels(BaseModel):
    capture_sha256: str
    panels: dict[str, dict[str, list[list[str]]]]


class Capture(BaseModel):
    postings: list[Posting]


class FixedPostings:
    """Feed the same real postings to each revision, independent of its title-retrieval behavior."""

    def __init__(self, postings: list[Posting]) -> None:
        self.postings = postings

    def search(self, query: SearchQuery) -> SearchResult:
        return SearchResult(
            source="fixed-posting-panel",
            boards=sorted({post.board for post in self.postings}),
            postings=self.postings[: query.target],
            match_count=len(self.postings),
        )


def evaluate(
    name: str, panel: dict[str, list[list[str]]], records: dict[str, Posting], model: OllamaModel
) -> dict[str, object]:
    missing = sorted(panel.keys() - records.keys())
    if missing:
        return {"missing_postings": missing, "evaluated": False}
    postings = [records[key] for key in panel]
    graph = build_graph(
        model, FixedPostings(postings), InMemorySaver(), today=lambda: date(2026, 12, 12), target=len(panel)
    )
    config: RunnableConfig = {"configurable": {"thread_id": name}}
    graph.invoke({"request": {"role": "Software Engineer", "location": "San Francisco"}}, config)
    state = graph.invoke(Command(resume={"action": "approve"}), config)
    brief = MarketBrief.model_validate(state["brief"])
    accepted = [m for row in state["observations"] for m in SkillObservation.model_validate(row).skills]
    rows = []
    hits = 0
    for row in brief.evidence:
        found = {mention.skill.casefold() for mention in row.skill_evidence or []}
        selected = [any(alias.casefold() in found for alias in group) for group in panel[row.id]]
        hits += sum(selected)
        rows.append({"id": row.id, "selected": selected, "found": sorted(found)})
    return {
        "evaluated": True,
        "hits": hits,
        "labels": sum(len(groups) for groups in panel.values()),
        "accepted_model_mentions": len(accepted),
        "accepted_quotes_in_range": sum(3 <= len(m.quote.split()) <= 8 for m in accepted),
        "tool_choices": [a.choice for a in brief.run_notes.attempts],
        "assumptions": brief.run_notes.assumptions,
        "postings": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path, help="A normalized Ashby capture; its SHA-256 is reported.")
    parser.add_argument("--model", default="qwen3:4b", help="A staged local Ollama model.")
    args = parser.parse_args()
    disable_telemetry()
    labels = Labels.model_validate_json((ROOT / "evaluation/skill-panels.json").read_bytes())
    source = args.capture.read_bytes()
    digest = hashlib.sha256(source).hexdigest()
    records = {p.id: p for p in Capture.model_validate_json(source).postings}
    model = OllamaModel(args.model, 170)
    print(
        json.dumps(
            {
                "capture_sha256": digest,
                "matches_frozen_capture": digest == labels.capture_sha256,
                "model": model.model,
                "panels": {
                    name: evaluate(name, panel, records, model) for name, panel in labels.panels.items()
                },
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
