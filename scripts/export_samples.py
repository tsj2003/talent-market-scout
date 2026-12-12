"""Export two Scout runs with their briefs, clarification history, and plan decisions."""

import argparse
import csv
import fcntl
import io
import json
import math
import os
import sqlite3
from contextlib import closing
from http.client import IncompleteRead
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from typing import Any, cast
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from langgraph.checkpoint.sqlite import SqliteSaver
from pydantic import ValidationError

from talent_scout.compensation import comparable_base_pay
from talent_scout.jobs import AshbySource
from talent_scout.render import _text, brief_markdown
from talent_scout.schemas import HiringRequest, MarketBrief, Posting, SearchQuery

_ROOT = Path(__file__).resolve().parents[1]


def read_bytes(url: str, *, deadline: float | None = None) -> bytes:
    """Retry a read-only request within the caller's time budget."""
    if deadline is None:
        deadline = monotonic() + 30
    delay = 0.25
    last_error: Exception | None = None
    while (remaining := deadline - monotonic()) > 0:
        try:
            with urlopen(url, timeout=min(10.0, remaining)) as response:
                return cast(bytes, response.read())
        except (OSError, IncompleteRead) as error:
            if isinstance(error, HTTPError):
                error.close()
                if error.code not in {408, 429} and not 500 <= error.code < 600:
                    raise
            last_error = error
        sleep(max(0, min(delay, deadline - monotonic())))
        delay = min(2.0, delay * 2)
    raise TimeoutError("Timed out reading the Scout service. Check the connection and retry.") from last_error


def get_json(url: str, body: dict[str, object] | None = None) -> dict[str, Any]:
    if body is None:
        return cast(dict[str, Any], json.loads(read_bytes(url)))
    request = Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=10) as response:
        return cast(dict[str, Any], json.load(response))


def settle(api: str, run: dict[str, Any], timeout: float) -> dict[str, Any]:
    deadline = monotonic() + timeout
    while run["status"] == "running" and (remaining := deadline - monotonic()) > 0:
        sleep(min(1.0, remaining))
        if monotonic() < deadline:
            run = json.loads(read_bytes(f"{api}/{run['id']}", deadline=deadline))
    if run["status"] in {"failed", "running"}:
        raise RuntimeError(f"Run {run['id']} ended with status {run['status']}")
    return run


def review(api: str, run: dict[str, Any], timeout: float, *, edit: bool = False) -> dict[str, Any]:
    run = settle(api, run, timeout)
    if run["status"] != "awaiting_plan":
        raise RuntimeError(f"Run {run['id']} did not reach plan review.")
    payload: dict[str, object] = {"version": run["version"]}
    if edit:
        payload["plan"] = {**run["plan"], "days": 28}
    approved = settle(api, get_json(f"{api}/{run['id']}/approve", payload), timeout)
    if approved["id"] != run["id"] or approved["status"] != "completed":
        raise RuntimeError("The approved plan did not finish on its original thread.")
    decision = approved["brief"]["run_notes"]["approval"]
    if not decision or decision["action"] != ("edit" if edit else "approve"):
        raise RuntimeError("The completed brief is missing the review decision.")
    return approved


def archived_request(path: Path | None, run_id: str) -> HiringRequest | None:
    if path is None:
        return None
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            records = list(
                SqliteSaver(db).list(
                    {"configurable": {"thread_id": run_id, "checkpoint_ns": ""}},
                    filter={"source": "input", "step": -1},
                    limit=1,
                )
            )
            if not records:
                raise RuntimeError(f"The checkpoint archive has no initial input for run {run_id}.")
            initial = records[0].checkpoint["channel_values"]["__start__"]
            return HiringRequest.model_validate(initial["request"])
    except sqlite3.Error as exc:
        raise RuntimeError(f"Could not read the Scout checkpoint archive at {path}.") from exc
    except (KeyError, TypeError, ValidationError):
        raise RuntimeError(f"The archived input for run {run_id} has an invalid request schema.") from None


def plan_fields(plan: SearchQuery) -> dict[str, str]:
    return {
        "Job titles": ", ".join(plan.titles),
        "Location": plan.location,
        "Work mode": plan.work_mode,
        "Seniority": plan.seniority or "Any",
        "Initial lookback": f"{plan.days} days",
        "Posting target": str(plan.target),
        "Reference date": plan.as_of.isoformat(),
    }


def questions_markdown(brief: MarketBrief, original: HiringRequest | None) -> str:
    report = [
        "# Questions and answers",
        "",
        "| Request | Role | Location |",
        "| --- | --- | --- |",
    ]
    for label, request in (("Submitted", original), ("Final", brief.request)):
        role, location = (
            ("Unavailable", "Unavailable")
            if request is None
            else (
                _text(request.role) or "(blank)",
                _text(request.location) or "(blank)",
            )
        )
        report.append(f"| {label} | {role} | {location} |")
    if original is None:
        report += ["", "The original intake checkpoint was unavailable for this export."]
    report += ["", "## Clarification", ""]
    if brief.run_notes.clarifications:
        for number, exchange in enumerate(brief.run_notes.clarifications, start=1):
            report += [
                f"{number}. **{_text(exchange.question.prompt)}**",
                "",
                f"   **Answer** · {_text(exchange.answer) or '(blank)'}",
                "",
            ]
    else:
        report += ["The agent asked no clarifying questions.", ""]
    report += ["## Search plan review", ""]
    approval = brief.run_notes.approval
    if approval is None:
        report.append("This run has no recorded plan decision.")
    elif approval.action == "approve":
        report.append("The reviewer approved the proposed plan before fetching postings.")
    else:
        report.append("The reviewer edited and approved the plan before fetching postings.")
        before, after = plan_fields(approval.proposed), plan_fields(approval.approved)
        changes = [
            f"| {label} | {_text(value)} | {_text(after[label])} |"
            for label, value in before.items()
            if after[label] != value
        ]
        if changes:
            report += ["", "| Setting | Proposed | Approved |", "| --- | --- | --- |", *changes]
    report += ["", "[Final brief](brief.md) · [Structured run notes](brief.json)", ""]
    return "\n".join(report)


def evidence_csv(brief: MarketBrief, snapshot: Path) -> bytes:
    """Replay each query against the same capture and reconcile it to the actual run."""
    source_for_boards: dict[tuple[str, ...], AshbySource] = {}
    retained = {item.id: (number, item) for number, item in enumerate(brief.evidence, 1)}
    postings: dict[str, Posting] = {}
    ranks: dict[str, dict[str, int]] = {}
    selected: dict[str, None] = {}
    for attempt in brief.run_notes.attempts:
        boards = tuple(dict.fromkeys([*attempt.boards, *(issue.board for issue in attempt.issues)]))
        if boards not in source_for_boards:
            source_for_boards[boards] = AshbySource(boards, snapshot=snapshot, max_requests=0)
        source = source_for_boards[boards]
        result = source.search(attempt.query.model_copy(update={"target": 500}))
        if result.match_count != attempt.matched or len(result.postings) != attempt.matched:
            raise ValueError("The snapshot could not reproduce every recorded query match.")
        column = f"attempt_{attempt.attempt}_{attempt.query.days}d_match_rank"
        ranks[column] = {post.id: rank for rank, post in enumerate(result.postings, 1)}
        postings.update((post.id, post) for post in result.postings)
        for post in result.postings[: attempt.query.target]:
            if len(selected) < attempt.query.target:
                selected[post.id] = None
    if list(selected) != list(retained):
        raise ValueError("The snapshot did not reproduce the retained evidence order.")

    buffer = io.StringIO(newline="")
    currency = brief.request.currency
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(
        [
            "retained_order",
            *ranks,
            "posting_id",
            "title",
            "employer",
            "location",
            "published_at",
            "source_url",
            "structured_pay_disclosed",
            f"annual_{currency.lower()}_low",
            f"annual_{currency.lower()}_high",
            "pay_tier",
            "skills_counted",
        ]
    )
    for key, post in postings.items():
        pay = comparable_base_pay(post, currency, brief.run_notes.attempts[0].query.location)
        order: int | None = None
        skills: list[str] = []
        if key in retained:
            order, evidence = retained[key]
            if pay != evidence.annual_base_pay or evidence.skill_evidence is None:
                raise ValueError("Posting-level evidence differs from the capture or is unavailable.")
            skills = [mention.skill for mention in evidence.skill_evidence]
        writer.writerow(
            [
                order,
                *(ranking.get(key) for ranking in ranks.values()),
                key,
                post.title,
                post.employer,
                post.location,
                post.published_at,
                post.url,
                str(bool(post.salaries)).lower(),
                f"{pay.minimum:.2f}" if pay else "",
                f"{pay.maximum:.2f}" if pay else "",
                pay.tier if pay else "",
                " | ".join(skills),
            ]
        )
    return buffer.getvalue().encode()


def export(
    api: str, run: dict[str, Any], destination: Path, original: HiringRequest | None, snapshot: Path | None
) -> None:
    if run["status"] != "completed" or not run["brief"]["evidence"]:
        raise RuntimeError(f"Run {run['id']} has no completed evidence brief")
    artifacts: dict[str, bytes] = {}
    for extension in ("json", "md"):
        artifacts[f"brief.{extension}"] = read_bytes(f"{api}/{run['id']}/brief.{extension}")
    brief = MarketBrief.model_validate_json(artifacts["brief.json"])
    if brief.model_dump(mode="json") != run["brief"] or artifacts["brief.md"].decode() != brief_markdown(
        brief
    ):
        raise RuntimeError("The two brief formats disagree with the recorded run.")
    artifacts["questions.md"] = questions_markdown(brief, original).encode()
    if snapshot is not None:
        artifacts["evidence.csv"] = evidence_csv(brief, snapshot)
    destination.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination) as staging:
        for filename, content in artifacts.items():
            (Path(staging) / filename).write_bytes(content)
        directory = os.open(destination, os.O_RDONLY | os.O_DIRECTORY)
        try:
            # Serialize concurrent exports into the same scenario directory.
            fcntl.flock(directory, fcntl.LOCK_EX)
            old_brief = destination / "brief.json"
            if "evidence.csv" not in artifacts and (
                not old_brief.exists() or old_brief.read_bytes() != artifacts["brief.json"]
            ):
                (destination / "evidence.csv").unlink(missing_ok=True)
            for filename in artifacts:
                (Path(staging) / filename).replace(destination / filename)
        finally:
            os.close(directory)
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
    parser.add_argument(
        "--output",
        type=Path,
        default=_ROOT / "data" / "sample-exports",
        help="Export directory (default: data/sample-exports).",
    )
    parser.add_argument("--timeout", type=float, default=720)
    parser.add_argument("--clear-id")
    parser.add_argument("--clarified-id")
    parser.add_argument(
        "--snapshot",
        type=Path,
        help="Replay this exact capture to export all query ranks and posting evidence.",
    )
    parser.add_argument(
        "--checkpoints",
        type=Path,
        help="Read original requests for existing run IDs from this local Scout checkpoint database.",
    )
    parser.add_argument("--scenario", choices=("all", "clear", "clarified"), default="all")
    args = parser.parse_args()
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("--timeout must be a finite positive number of seconds")
    api = f"http://127.0.0.1:{args.port}/api/runs"
    if args.scenario in {"all", "clear"}:
        run = (
            get_json(f"{api}/{args.clear_id}")
            if args.clear_id
            else get_json(api, {"role": "Software Engineer", "location": "San Francisco"})
        )
        print(f"Exporting clear run {run['id']}", flush=True)
        original = (
            archived_request(args.checkpoints, args.clear_id)
            if args.clear_id
            else HiringRequest.model_validate(run["request"])
        )
        clear = settle(api, run, args.timeout) if args.clear_id else review(api, run, args.timeout)
        if clear["status"] != "completed" or clear["brief"]["run_notes"]["clarifications"]:
            raise RuntimeError("The clear request should skip clarification")
        export(api, clear, args.output / "clear", original, args.snapshot)
    if args.scenario in {"all", "clarified"} and args.clarified_id:
        clarified = settle(api, get_json(f"{api}/{args.clarified_id}"), args.timeout)
        if clarified["status"] != "completed" or not clarified["brief"]["run_notes"]["clarifications"]:
            raise RuntimeError("The requested clarified run did not record an answer.")
        export(
            api,
            clarified,
            args.output / "clarified",
            archived_request(args.checkpoints, args.clarified_id),
            args.snapshot,
        )
    elif args.scenario in {"all", "clarified"}:
        run = get_json(api, {"role": "Engineer", "location": "New York"})
        original = HiringRequest.model_validate(run["request"])
        print(f"Started ambiguous run {run['id']}", flush=True)
        paused = settle(api, run, args.timeout)
        if paused["status"] != "awaiting_input":
            raise RuntimeError("The ambiguous request should produce an interrupt")
        answers = {"role": "Software Engineer", "location": "New York City"}
        selected = {question["key"]: answers[question["key"]] for question in paused["questions"]}
        resumed = get_json(
            f"{api}/{paused['id']}/resume", {"version": paused["version"], "answers": selected}
        )
        clarified = review(api, resumed, args.timeout, edit=True)
        if clarified["id"] != paused["id"]:
            raise RuntimeError("The investigation resumed on the wrong thread")
        export(api, clarified, args.output / "clarified", original, args.snapshot)


if __name__ == "__main__":
    main()
