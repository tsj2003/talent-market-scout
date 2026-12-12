"""Exercise the sample exporter against the real local graph, API, and checkpoints."""

import json
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import urlopen

from talent_scout.schemas import HiringRequest, MarketBrief
from talent_scout.service import Service

_EXPORTER = Path(__file__).resolve().parents[2] / "scripts" / "export_samples.py"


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
