"""Verify cross-run currency memory, both reviews and real exports on the deployed app."""

import argparse
import json
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urljoin, urlsplit

from playwright.sync_api import Page, expect, sync_playwright

from talent_scout.render import brief_markdown
from talent_scout.schemas import MarketBrief
from talent_scout.service import Run


def download(page: Page, label: str, target: Path) -> bytes:
    with page.expect_download(timeout=30_000) as result:
        page.get_by_role("link", name=label).click()
    result.value.save_as(target)
    return target.read_bytes()


def download_brief(page: Page) -> MarketBrief:
    with TemporaryDirectory() as directory:
        brief = MarketBrief.model_validate_json(download(page, "JSON brief", Path(directory) / "brief.json"))
        markdown = download(page, "Markdown brief", Path(directory) / "brief.md")
    assert markdown.decode() == brief_markdown(brief)
    expect(page.locator("#outlook-grade")).to_have_text(brief.outlook.display_label)
    if brief.outlook.evidence_status == "insufficient_evidence":
        assert "Hiring outlook · Insufficient posting evidence" in markdown.decode()
    assert brief.request.currency == "EUR" and "EUR" in markdown.decode()
    return brief


def approve_and_wait(page: Page) -> None:
    page.get_by_role("button", name="Approve and search").click()
    outcome = page.locator("#brief:visible, #failure-state:visible, #plan-error:visible")
    outcome.wait_for(state="visible", timeout=600_000)
    if outcome.get_attribute("id") != "brief":
        detail = page.locator("#failure-detail:visible, #plan-error:visible").inner_text()
        raise AssertionError(f"The public investigation stopped before displaying the brief. {detail}")
    expect(page.get_by_role("status")).to_have_text("Complete")


def start(page: Page, role: str, location: str, *, remember: bool) -> str:
    page.get_by_role("textbox", name="Job title").fill(role)
    page.get_by_role("textbox", name="Location").fill(location)
    currency = page.get_by_role("textbox", name="Currency")
    if remember:
        # The launcher opens a fresh tab; wait for its intake preferences to load.
        expect(currency).to_have_attribute("placeholder", "USD", timeout=30_000)
        currency.fill("EUR")
    else:
        expect(currency).to_have_attribute("placeholder", "EUR", timeout=30_000)
        expect(currency).to_have_value("")
    with page.expect_response(
        lambda r: r.request.method == "POST" and urlsplit(r.url).path == "/api/runs"
    ) as created:
        page.get_by_role("button", name="Start investigation").click()
    response = created.value
    assert response.status == 202
    submitted = response.request.post_data_json
    assert isinstance(submitted, dict)
    if remember:
        assert submitted["currency"] == "EUR"
    else:
        assert "currency" not in submitted
    run = Run.model_validate(response.json())
    assert run.request.currency == "EUR"
    return run.id


def verify(origin: str, *, between_runs: Callable[[], None] | None = None) -> None:
    """A local operator can restart the worker between runs to also exercise recovery."""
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
        page.get_by_role("textbox", name="Job title").wait_for()
        preferences_url = urljoin(page.url, "/api/preferences")
        first = start(page, "Software Engineer", "San Francisco", remember=True)
        status = page.get_by_role("status")
        expect(status).to_have_text("Needs approval", timeout=60_000)
        page.get_by_label("Posting target").fill("1")
        approve_and_wait(page)
        assert download_brief(page).metrics.postings == 1
        if between_runs is not None:
            between_runs()
        saved = page.request.get(preferences_url)
        assert saved.ok and saved.json() == {"currency": "EUR"}
        with browser.new_context() as independent:
            private = independent.request.get(preferences_url)
            assert private.ok and private.json() == {"currency": None}
        page.get_by_role("link", name="New investigation").click()
        thread = start(page, "Engineer", "California", remember=False)
        assert thread != first
        expect(status).to_have_text("Needs input", timeout=60_000)
        assert parse_qs(urlsplit(page.url).query)["run"] == [thread]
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
        approve_and_wait(page)
        assert parse_qs(urlsplit(page.url).query)["run"] == [thread]
        brief = download_brief(page)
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
                    "url": urljoin(page.url, "/"),
                    "currency_on_both_runs": brief.request.currency,
                    "profile_isolation_verified": True,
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
