"""Exercise the sample exporter against the real local graph, API, and checkpoints."""

import csv
import json
import subprocess
import sys
from datetime import date
from http.server import BaseHTTPRequestHandler, HTTPServer
from importlib import import_module
from io import StringIO
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import urlopen

import pytest

from talent_scout.analysis import create_brief
from talent_scout.jobs import AshbySource
from talent_scout.schemas import HiringRequest, MarketBrief, SearchAttempt, SearchQuery
from talent_scout.service import Service

_EXPORTER = Path(__file__).resolve().parents[2] / "scripts" / "export_samples.py"


def test_exporter_retries_only_transient_reads(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(_EXPORTER.parent))
    exporter = import_module("export_samples")
    requests: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            requests.append(self.path)
            if self.path == "/gone":
                self.send_error(404)
            elif requests.count(self.path) == 1:
                self.send_error(503)
            else:
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"status":"completed"}')

        def do_POST(self) -> None:
            requests.append(self.path)
            self.send_error(503)

        def log_message(self, format: str, *args: object) -> None:
            return None

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}"
            assert exporter.get_json(url + "/status") == {"status": "completed"}
            assert exporter.read_bytes(url + "/brief.md") == b'{"status":"completed"}'
            with pytest.raises(HTTPError) as missing:
                exporter.get_json(url + "/gone")
            assert missing.value.code == 404
            with pytest.raises(HTTPError) as unavailable:
                exporter.get_json(url + "/approve", {"version": 1})
            assert unavailable.value.code == 503
            assert requests == ["/status", "/status", "/brief.md", "/brief.md", "/gone", "/approve"]
        finally:
            server.shutdown()
            thread.join()


def export_command(app_url: str, output: Path, *args: str) -> list[str]:
    return [
        sys.executable,
        str(_EXPORTER),
        "--port",
        str(urlsplit(app_url).port),
        "--output",
        str(output),
        *args,
    ]


def test_ledger_replays_only_the_run_boards_and_requires_identical_matches(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.syspath_prepend(str(_EXPORTER.parent))
    exporter = import_module("export_samples")
    query = SearchQuery(
        titles=["Data Engineer"], location="Denver", days=30, target=1, as_of=date(2026, 12, 12)
    )

    def fetch(board: str, timeout: float) -> object:
        return {
            "apiVersion": "1",
            "jobs": [
                {
                    "title": "Data Engineer",
                    "isListed": True,
                    "location": "Denver",
                    "publishedAt": "2026-12-10T10:00:00Z",
                    "jobUrl": f"https://jobs.ashbyhq.com/{board}/test-job",
                    "descriptionPlain": "Required skills: Python and SQL.",
                }
            ],
        }

    capture = tmp_path / "two-boards.json"
    AshbySource(("notion", "ramp"), fetch=fetch).stage(capture)
    result = AshbySource(("ramp",), snapshot=capture).search(query)
    assert result.match_count == 1
    attempt = SearchAttempt(
        attempt=1, query=query, source=result.source, boards=result.boards, matched=1, added=1, choice="model"
    )
    brief = create_brief(
        HiringRequest(role="Data Engineer", location="Denver"), result.postings, [attempt], [], [], []
    )
    rows = list(csv.DictReader(StringIO(exporter.evidence_csv(brief, capture).decode())))
    assert [(row["retained_order"], row["posting_id"], row["skills_counted"]) for row in rows] == [
        ("1", "ashby:ramp:test-job", "Python | SQL"),
    ]
    with pytest.raises(ValueError, match="could not reproduce"):
        exporter.evidence_csv(brief, tmp_path / "missing.json")


def test_export_fresh_and_archived_runs(app_url: str, service: Service, tmp_path: Path) -> None:
    fresh = tmp_path / "fresh"
    result = subprocess.run(
        export_command(app_url, fresh), check=True, capture_output=True, text=True, timeout=45
    )
    rows = [json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")]
    run_ids = {row["scenario"]: row["id"] for row in rows}
    assert run_ids.keys() == {"clear", "clarified"}
    for scenario, run_id in run_ids.items():
        folder = fresh / scenario
        for name in ("brief.json", "brief.md"):
            with urlopen(f"{app_url}/api/runs/{run_id}/{name}", timeout=5) as response:
                assert (folder / name).read_bytes() == response.read()
        transcript = (folder / "questions.md").read_text()
        assert run_id not in transcript
        brief = MarketBrief.model_validate_json((folder / "brief.json").read_bytes())
        if scenario == "clear":
            assert "| Submitted | Software Engineer | San Francisco |" in transcript
            assert "The agent asked no clarifying questions." in transcript
            assert "The reviewer approved the proposed plan before fetching postings." in transcript
        else:
            assert "| Submitted | Engineer | New York |" in transcript
            assert "| Final | Software Engineer | New York City |" in transcript
            assert "| Initial lookback | 30 days | 28 days |" in transcript
            assert len(brief.run_notes.clarifications) == 2
            for number, exchange in enumerate(brief.run_notes.clarifications, start=1):
                assert (
                    f"{number}. **{exchange.question.prompt}**\n\n   **Answer** · {exchange.answer}"
                    in transcript
                )

    archived = tmp_path / "archived"
    ids = ["--clear-id", run_ids["clear"], "--clarified-id", run_ids["clarified"]]
    subprocess.run(
        export_command(app_url, archived, *ids, "--checkpoints", str(service.checkpoints)),
        check=True,
        timeout=30,
    )
    for path in fresh.glob("*/*"):
        assert (archived / path.relative_to(fresh)).read_bytes() == path.read_bytes()
    subprocess.run(export_command(app_url, archived, "--scenario", "clarified", *ids), check=True, timeout=30)
    no_intake = (archived / "clarified" / "questions.md").read_text()
    assert "| Submitted | Unavailable | Unavailable |" in no_intake
    assert "| Final | Software Engineer | New York City |" in no_intake


def test_missing_checkpoint_archive_does_not_publish(app_url: str, service: Service, tmp_path: Path) -> None:
    initial = service.start(HiringRequest(role="Software Engineer", location="San Francisco"), None)
    missing = tmp_path / "missing.sqlite3"
    output = tmp_path / "invalid"
    result = subprocess.run(
        export_command(
            app_url, output, "--scenario", "clear", "--clear-id", initial.id, "--checkpoints", str(missing)
        ),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode != 0
    assert "Could not read the Scout checkpoint archive" in result.stderr
    assert not missing.exists()
    assert not output.exists()
