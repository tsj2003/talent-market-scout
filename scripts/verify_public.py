"""Verify the two review steps and download a real brief through a public deployment."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import Page, expect, sync_playwright

from talent_scout.render import brief_markdown
from talent_scout.schemas import MarketBrief


def download(page: Page, label: str, target: Path) -> bytes:
    with page.expect_download(timeout=30_000) as result:
        page.get_by_role("link", name=label).click()
    result.value.save_as(target)
    return target.read_bytes()


def verify(origin: str) -> None:
    with sync_playwright() as playwright, playwright.chromium.launch() as browser:
        page = browser.new_page(accept_downloads=True)
        errors: list[str] = []
        page.goto(origin)
        launch = page.get_by_role("link", name="Open the workspace")
        if launch.count():
            with page.expect_popup() as workspace:
                launch.click()
            page = workspace.value
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.get_by_role("textbox", name="Job title").fill("Engineer")
        page.get_by_role("textbox", name="Location").fill("California")
        page.get_by_role("button", name="Start investigation").click()
        status = page.get_by_role("status")
        expect(status).to_have_text("Needs input", timeout=60_000)
        thread = parse_qs(urlsplit(page.url).query)["run"][0]
        page.reload()
        page.locator('#clarification-form input[name="role"]').fill("Software Engineer")
        page.locator('#clarification-form input[name="location"]').fill("San Francisco")
        page.get_by_role("button", name="Continue investigation").click()
        expect(status).to_have_text("Needs approval", timeout=60_000)
        page.reload()
        expect(page.get_by_label("Search location")).to_have_value("San Francisco")
        proposal_target = int(page.get_by_label("Posting target").input_value())
        target = 8 if proposal_target == 7 else 7
        page.get_by_label("Posting target").fill(str(target))
        page.get_by_role("button", name="Approve and search").click()
        expect(status).to_have_text("Complete", timeout=600_000)
        assert parse_qs(urlsplit(page.url).query)["run"] == [thread]
        with TemporaryDirectory() as directory:
            brief = MarketBrief.model_validate_json(
                download(page, "JSON brief", Path(directory) / "brief.json")
            )
            markdown = download(page, "Markdown brief", Path(directory) / "brief.md")
        assert markdown.decode() == brief_markdown(brief)
        notes = brief.run_notes
        assert notes.approval and notes.approval.action == "edit" and notes.approval.approved.target == target
        assert {item.answer for item in notes.clarifications} == {"Software Engineer", "San Francisco"}
        assert len(brief.evidence) == brief.metrics.postings == target
        assert any(attempt.choice == "model" for attempt in notes.attempts)
        evidence = {posting.id for posting in brief.evidence}
        assert all(set(insight.posting_ids) <= evidence for insight in brief.insights)
        page.reload()
        expect(status).to_have_text("Complete", timeout=30_000)
        assert not errors, errors
        print(
            json.dumps(
                {
                    "url": page.url,
                    "matches": brief.metrics.matching_postings,
                    "analyzed": len(evidence),
                    "sources": [a.source for a in notes.attempts],
                    "tool_choices": [a.choice for a in notes.attempts],
                    "boards": [len(a.boards) for a in notes.attempts],
                    "source_issues": [len(a.issues) for a in notes.attempts],
                }
            )
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin", help="Public HTTPS URL of the running app or its launcher")
    args = parser.parse_args()
    if urlsplit(args.origin).scheme != "https":
        parser.error("Use the public HTTPS app URL.")
    verify(args.origin)
