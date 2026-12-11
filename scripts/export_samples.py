"""Run two public-posting scenarios against a local Scout and export their briefs."""

import argparse
import json
from pathlib import Path
from time import monotonic, sleep
from typing import Any, cast
from urllib.request import Request, urlopen

from talent_scout.render import brief_markdown
from talent_scout.schemas import MarketBrief

_ROOT = Path(__file__).resolve().parents[1]


def get_json(url: str, body: dict[str, object] | None = None) -> dict[str, Any]:
    data = json.dumps(body).encode() if body is not None else None
    request = Request(url, data=data, headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=10) as response:
        return cast(dict[str, Any], json.load(response))


def settle(api: str, run: dict[str, Any], timeout: float) -> dict[str, Any]:
    deadline = monotonic() + timeout
    while run["status"] == "running" and monotonic() < deadline:
        sleep(1)
        run = get_json(f"{api}/{run['id']}")
    if run["status"] in {"failed", "running"}:
        raise RuntimeError(f"Run {run['id']} ended with status {run['status']}")
    return run


def export(api: str, run: dict[str, Any], destination: Path) -> None:
    if run["status"] != "completed" or not run["brief"]["evidence"]:
        raise RuntimeError(f"Run {run['id']} has no completed evidence brief")
    artifacts: dict[str, bytes] = {}
    for extension in ("json", "md"):
        with urlopen(f"{api}/{run['id']}/brief.{extension}", timeout=10) as response:
            artifacts[extension] = response.read()
    brief = MarketBrief.model_validate_json(artifacts["json"])
    if brief.model_dump(mode="json") != run["brief"] or artifacts["md"].decode() != brief_markdown(brief):
        raise RuntimeError("The two brief formats disagree with the recorded run.")
    destination.mkdir(parents=True, exist_ok=True)
    for extension, content in artifacts.items():
        (destination / f"brief.{extension}").write_bytes(content)
    print(
        json.dumps(
            {
                "scenario": destination.name,
                "id": run["id"],
                "matches": run["brief"]["metrics"]["matching_postings"],
                "analyzed": run["brief"]["metrics"]["postings"],
                "attempts": len(run["brief"]["run_notes"]["attempts"]),
            }
        ),
        flush=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--output", type=Path, default=_ROOT / "samples")
    parser.add_argument("--timeout", type=float, default=720)
    parser.add_argument("--clear-id")
    parser.add_argument("--clarified-id")
    parser.add_argument("--scenario", choices=("all", "clear", "clarified"), default="all")
    args = parser.parse_args()
    api = f"http://127.0.0.1:{args.port}/api/runs"
    if args.scenario in {"all", "clear"}:
        run = (
            get_json(f"{api}/{args.clear_id}")
            if args.clear_id
            else get_json(api, {"role": "Software Engineer", "location": "San Francisco"})
        )
        print(f"Started clear run {run['id']}", flush=True)
        clear = settle(api, run, args.timeout)
        if clear["status"] != "completed" or clear["brief"]["run_notes"]["clarifications"]:
            raise RuntimeError("The clear request should finish without a pause")
        export(api, clear, args.output / "clear")
    if args.scenario in {"all", "clarified"} and args.clarified_id:
        clarified = settle(api, get_json(f"{api}/{args.clarified_id}"), args.timeout)
        if clarified["status"] != "completed" or not clarified["brief"]["run_notes"]["clarifications"]:
            raise RuntimeError("The requested clarified run did not record an answer.")
        export(api, clarified, args.output / "clarified")
    elif args.scenario in {"all", "clarified"}:
        run = get_json(api, {"role": "Engineer", "location": "New York"})
        print(f"Started ambiguous run {run['id']}", flush=True)
        paused = settle(api, run, args.timeout)
        if paused["status"] != "awaiting_input":
            raise RuntimeError("The ambiguous request should produce an interrupt")
        answers = {"role": "Software Engineer", "location": "New York City"}
        selected = {question["key"]: answers[question["key"]] for question in paused["questions"]}
        resumed = get_json(
            f"{api}/{paused['id']}/resume", {"version": paused["version"], "answers": selected}
        )
        clarified = settle(api, resumed, args.timeout)
        if clarified["id"] != paused["id"]:
            raise RuntimeError("The investigation resumed on the wrong thread")
        export(api, clarified, args.output / "clarified")


if __name__ == "__main__":
    main()
