"""Exercise the normal browser entry point against the live local test server."""

import json
import re
from collections.abc import Iterator
from pathlib import Path
from threading import Event
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import Browser, Page, Request, Route, expect, sync_playwright

from talent_scout.schemas import SearchQuery, SearchResult
from talent_scout.service import Service


@pytest.fixture(scope="module")
def chromium() -> Iterator[Browser]:
    with sync_playwright() as playwright, playwright.chromium.launch(headless=True) as browser:
        yield browser


def enter_request(page: Page, role: str, location: str) -> None:
    page.get_by_role("textbox", name="Job title").fill(role)
    page.get_by_role("textbox", name="Location").fill(location)
    page.get_by_role("button", name="Start investigation").click()


def test_clear_request_renders_evidence_and_downloads(
    app_url: str, chromium: Browser, tmp_path: Path
) -> None:
    page = chromium.new_page(viewport={"width": 1280, "height": 900}, accept_downloads=True)
    urls: list[str] = []
    errors: list[str] = []
    page.on("request", lambda request: urls.append(request.url))
    page.on("pageerror", lambda error: errors.append(str(error)))
    try:
        page.goto(app_url)
        page.get_by_role("textbox", name="Currency").fill("usd")
        enter_request(page, "Software Engineer", "San Francisco")

        expect(page.get_by_role("status")).to_have_text("Needs approval", timeout=15_000)
        expect(page.get_by_role("heading", name="Review the search plan")).to_be_focused()
        expect(page.get_by_role("heading", name="Clarify the request")).to_be_hidden()
        expect(page.get_by_label("Job titles to search")).to_have_value(re.compile("Software Engineer"))
        expect(page.get_by_label("Search location")).to_have_value("San Francisco")
        with page.expect_request("**/approve") as approval:
            page.get_by_role("button", name="Approve and search").click()
        body = approval.value.post_data_json
        assert isinstance(body, dict) and set(body) == {"version"}
        expect(page.get_by_role("status")).to_have_text("Complete", timeout=15_000)
        expect(page.get_by_role("heading", name="Software Engineer", exact=True)).to_be_visible()
        expect(page.get_by_role("heading", name="Clarify the request")).to_have_count(0)
        expect(page.get_by_role("heading", name="Hiring outlook")).to_be_visible()
        expect(page.get_by_role("heading", name="Recommendations")).to_be_visible()
        expect(page.get_by_text(re.compile(r"(High|Medium|Low) confidence")).first).to_be_visible()

        evidence_link = page.get_by_role("link", name=re.compile(r"Source postings for")).first
        evidence_link.click()
        expect(page.get_by_role("heading", name="Source postings")).to_be_focused()
        expect(page.locator("#source-postings a").first).to_be_visible()
        source = page.locator("#source-postings > li").first
        expect(source).to_contain_text("USD 120,000–170,000 per year")
        source.get_by_text("Counted skills and source quotes").click()
        expect(source.locator(".source-skills p").first).to_be_visible()
        expect(source.locator(".source-skills")).to_contain_text("Python")
        expect(page.get_by_role("button", name="Show all postings")).to_be_visible()
        page.get_by_role("button", name="Show all postings").click()
        expect(page.get_by_role("button", name="Show all postings")).to_be_hidden()

        with page.expect_download() as json_result:
            page.get_by_role("link", name="JSON brief").click()
        json_path = tmp_path / "brief.json"
        json_result.value.save_as(json_path)
        brief = json.loads(json_path.read_text(encoding="utf-8"))
        assert brief["request"]["role"] == "Software Engineer"
        assert brief["request"]["currency"] == "USD"
        assert brief["run_notes"]["clarifications"] == []
        assert brief["run_notes"]["approval"]["action"] == "approve"
        assert brief["run_notes"]["approval"]["proposed"] == brief["run_notes"]["approval"]["approved"]
        assert brief["evidence"]

        with page.expect_download() as markdown_result:
            page.get_by_role("link", name="Markdown brief").click()
        markdown_path = tmp_path / "brief.md"
        markdown_result.value.save_as(markdown_path)
        markdown = markdown_path.read_text(encoding="utf-8")
        assert "Software Engineer" in markdown
        assert "San Francisco" in markdown

        page.reload()
        expect(page.get_by_role("status")).to_have_text("Complete")
        assert not errors
        assert {urlsplit(url).netloc for url in urls} == {urlsplit(app_url).netloc}
    finally:
        page.close()


def test_ambiguous_request_survives_reload_and_resumes_on_mobile(app_url: str, chromium: Browser) -> None:
    context = chromium.new_context(
        viewport={"width": 375, "height": 812},
        is_mobile=True,
        has_touch=True,
        reduced_motion="reduce",
    )
    try:
        page = context.new_page()
        page.goto(app_url)
        page.keyboard.press("Tab")
        expect(page.get_by_role("link", name="Skip to workspace")).to_be_focused()
        page.keyboard.press("Enter")
        expect(page.get_by_role("main")).to_be_focused()
        enter_request(page, "Engineer", "Texas")
        expect(page.get_by_role("status")).to_have_text("Needs input", timeout=15_000)
        expect(page.get_by_role("heading", name="Clarify the request")).to_be_focused()
        run_id = parse_qs(urlsplit(page.url).query)["run"][0]
        expect(page.locator("#clarification-form input")).to_have_count(2)

        page.reload()
        expect(page.get_by_role("status")).to_have_text("Needs input")
        page.locator('#clarification-form input[name="role"]').fill("Software Engineer")
        page.locator('#clarification-form input[name="location"]').fill("Austin, TX")
        page.get_by_role("button", name="Continue investigation").click()
        expect(page.get_by_role("status")).to_have_text("Needs approval", timeout=15_000)
        expect(page.get_by_role("heading", name="Review the search plan")).to_be_focused()
        expect(page.get_by_label("Search location")).to_have_value("Austin, TX")
        assert parse_qs(urlsplit(page.url).query)["run"] == [run_id]
        assert page.evaluate("document.documentElement.scrollWidth === window.innerWidth")
        page.reload()
        expect(page.get_by_role("heading", name="Review the search plan")).to_be_visible()
        second_tab = context.new_page()
        second_tab.goto(page.url)
        expect(second_tab.get_by_role("status")).to_have_text("Needs approval")
        page.get_by_label("Posting target").fill("5")
        page.get_by_label("Initial lookback (days)").fill("14")
        with page.expect_request("**/approve") as edited:
            page.get_by_role("button", name="Approve and search").click()
        body = edited.value.post_data_json
        assert isinstance(body, dict)
        edited_plan = body["plan"]
        assert edited_plan["target"] == 5 and edited_plan["days"] == 14
        assert edited_plan["as_of"] == "2026-12-12"
        expect(page.get_by_role("status")).to_have_text("Complete", timeout=15_000)
        expect(page.get_by_role("heading", name="Software Engineer", exact=True)).to_be_focused()
        expect(page.locator("#brief-location")).to_have_text("Austin, TX")
        expect(page.locator("#notes")).to_contain_text("Austin, TX")
        approval = page.locator("#notes details").filter(has_text="Edited and approved search plan")
        approval.locator("summary").click()
        expect(approval.get_by_text("14 days ending 2026-12-12")).to_be_visible()
        expect(page.locator("#notes")).to_contain_text("5 relevant postings")
        expect(page.locator("#outlook-grade")).to_have_text("Insufficient posting evidence")
        expect(page.locator("#outlook-reason")).to_contain_text("at least 10 postings from two employers")
        with second_tab.expect_response("**/approve") as stale:
            second_tab.get_by_role("button", name="Approve and search").click()
        assert stale.value.status == 409
        expect(second_tab.get_by_role("status")).to_have_text("Complete")
        expect(second_tab.locator("#notes")).to_contain_text("5 relevant postings")
        assert parse_qs(urlsplit(page.url).query)["run"] == [run_id]
        assert page.evaluate("document.documentElement.scrollWidth === window.innerWidth")

        page.get_by_role("link", name="New investigation").click()
        expect(page.get_by_role("status")).to_have_text("Ready")
        expect(page.get_by_role("textbox", name="Job title")).to_have_value("")
        assert "run" not in parse_qs(urlsplit(page.url).query)
    finally:
        context.close()


def test_failed_submission_keeps_request_and_can_be_retried(app_url: str, chromium: Browser) -> None:
    page = chromium.new_page()
    idempotency_keys: list[str | None] = []

    def lose_first_request(route: Route) -> None:
        idempotency_keys.append(route.request.header_value("idempotency-key"))
        if len(idempotency_keys) == 1:
            route.abort("failed")
        else:
            route.continue_()

    page.route("**/api/runs", lose_first_request)
    try:
        page.goto(app_url)
        role = page.get_by_role("textbox", name="Job title")
        location = page.get_by_role("textbox", name="Location")
        submit = page.get_by_role("button", name="Start investigation")
        role.fill("Software Engineer")
        submit.click()
        expect(location).to_be_focused()
        assert not idempotency_keys

        location.fill("San Francisco")
        submit.click()
        message = page.get_by_role("alert")
        expect(message).to_contain_text("Could not reach Talent Scout")
        expect(message).to_be_focused()
        expect(role).to_have_value("Software Engineer")
        expect(location).to_have_value("San Francisco")

        submit.click()
        expect(page.get_by_role("status")).to_have_text("Needs approval", timeout=15_000)
        titles = page.get_by_label("Job titles to search")
        approve = page.get_by_role("button", name="Approve and search")
        titles.fill("\n".join(str(index) for index in range(9)))
        approve.click()
        expect(titles).to_be_focused()
        assert not titles.evaluate("field => field.checkValidity()")
        titles.fill("Software Engineer\nDeveloper")
        page.route("**/approve", lambda route: route.abort("failed"), times=1)
        approve.click()
        expect(page.get_by_role("alert")).to_contain_text("Could not reach Talent Scout")
        expect(titles).to_have_value("Software Engineer\nDeveloper")
        approve.click()
        expect(page.get_by_role("status")).to_have_text("Complete", timeout=15_000)
        assert len(idempotency_keys) == 2
        assert idempotency_keys[0] and idempotency_keys[0] == idempotency_keys[1]
    finally:
        page.close()


def test_approved_run_recovers_after_transient_status_failures(
    app_url: str, chromium: Browser, service: Service, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = service._source()
    search = provider.search
    release_search = Event()

    def wait_for_status_read(query: SearchQuery) -> SearchResult:
        if not release_search.wait(timeout=20):
            raise TimeoutError("The browser did not reach the post-approval status read.")
        return search(query)

    monkeypatch.setattr(provider, "search", wait_for_status_read)
    monkeypatch.setattr(service, "_source", lambda: provider)
    try:
        with chromium.new_context() as context:
            page = context.new_page()
            page.clock.install(time="2026-12-12T00:00:00Z")
            requests: list[Request] = []
            page.on("request", lambda request: requests.append(request))
            page.goto(app_url)
            enter_request(page, "Software Engineer", "San Francisco")
            expect(page.get_by_role("status")).to_have_text("Needs approval", timeout=15_000)
            investigation_url = page.url
            run_id = parse_qs(urlsplit(investigation_url).query)["run"][0]
            status_url = f"{app_url}/api/runs/{run_id}"
            reads: list[str] = []
            page.clock.pause_at("2026-12-12T01:00:00Z")

            def interrupt_status(route: Route) -> None:
                reads.append(route.request.method)
                if len(reads) == 1:
                    route.abort("connectionreset")
                elif len(reads) <= 5:
                    route.fulfill(
                        status=503, content_type="text/html", body="Service temporarily unavailable"
                    )
                else:
                    route.continue_()

            page.route(status_url, interrupt_status)
            page.get_by_role("button", name="Approve and search").click()
            expect(page.get_by_role("status")).to_have_text("In progress")
            with page.expect_event("requestfailed", predicate=lambda request: request.url == status_url):
                page.clock.fast_forward(1_000)
            assert service.read(run_id).status == "running"
            release_search.set()
            for failed_reads in range(1, 6):
                # Let the page receive the previous GET and schedule its next timer.
                page.wait_for_load_state("networkidle")
                expect(page.get_by_role("status")).to_have_text("In progress")
                with page.expect_response(status_url, timeout=4_000) as retry:
                    page.clock.fast_forward(5_000)
                assert retry.value.status == (503 if failed_reads < 5 else 200)
            page.clock.resume()
            expect(page.get_by_role("status")).to_have_text("Complete", timeout=15_000)
            expect(page.get_by_role("heading", name="Software Engineer", exact=True)).to_be_visible()
            expect(page.get_by_role("link", name="JSON brief")).to_have_attribute(
                "href", f"/api/runs/{run_id}/brief.json"
            )
            assert page.url == investigation_url
            assert len(reads) >= 6 and set(reads) == {"GET"}
            assert [r.url for r in requests if r.method == "POST"] == [
                f"{app_url}/api/runs",
                f"{status_url}/approve",
            ]
            assert len([r for r in requests if r.is_navigation_request()]) == 1
    finally:
        release_search.set()


def test_saved_run_404_stops_polling(app_url: str, chromium: Browser) -> None:
    missing_id = "f" * 32
    status_url = f"{app_url}/api/runs/{missing_id}"
    with chromium.new_context() as context:
        page = context.new_page()
        page.clock.install()
        requests: list[Request] = []
        page.on("request", lambda request: requests.append(request))
        page.goto(f"{app_url}/?run={missing_id}")
        expect(page.get_by_role("status")).to_have_text("Unavailable")
        expect(page.get_by_text("The run does not exist.")).to_be_visible()
        expect(page.get_by_role("button", name="Reload investigation")).to_be_hidden()
        page.clock.fast_forward(60_000)
        assert [r.method for r in requests if r.url == status_url] == ["GET"]


def test_currency_is_remembered_across_investigations_and_isolated_by_browser(
    app_url: str, chromium: Browser, tmp_path: Path
) -> None:
    with chromium.new_context(accept_downloads=True) as profile, chromium.new_context() as guest:
        page = profile.new_page()
        page.goto(app_url)
        page.get_by_role("textbox", name="Currency").fill("eur")
        enter_request(page, "Software Engineer", "San Francisco")
        expect(page.get_by_role("status")).to_have_text("Needs approval", timeout=15_000)
        expect(page.locator("#request-summary")).to_contain_text("EUR")
        first_id = parse_qs(urlsplit(page.url).query)["run"][0]

        page.get_by_role("link", name="New investigation").click()
        currency = page.get_by_role("textbox", name="Currency")
        expect(currency).to_have_attribute("placeholder", "EUR")
        expect(page.locator("#currency-help")).to_contain_text("Your saved currency is EUR")
        page.reload()
        expect(currency).to_have_attribute("placeholder", "EUR")
        expect(currency).to_have_value("")
        with page.expect_request("**/api/runs") as inherited:
            enter_request(page, "Software Engineer", "San Francisco")
        submitted = inherited.value.post_data_json
        assert isinstance(submitted, dict) and "currency" not in submitted
        expect(page.get_by_role("status")).to_have_text("Needs approval", timeout=15_000)
        assert parse_qs(urlsplit(page.url).query)["run"][0] != first_id
        page.get_by_role("button", name="Approve and search").click()
        expect(page.get_by_role("status")).to_have_text("Complete", timeout=15_000)
        with page.expect_download() as result:
            page.get_by_role("link", name="JSON brief").click()
        output = tmp_path / "inherited.json"
        result.value.save_as(output)
        brief = json.loads(output.read_bytes())
        assert brief["request"]["currency"] == "EUR"
        assert brief["metrics"]["pay"] is None  # These source postings quote only USD salaries.
        completed_url = page.url

        isolated = guest.new_page()
        isolated.goto(app_url)
        expect(isolated.get_by_role("textbox", name="Currency")).to_have_attribute("placeholder", "USD")
        expect(isolated.locator("#currency-help")).to_contain_text("The default is USD")
        enter_request(isolated, "Software Engineer", "San Francisco")
        expect(isolated.get_by_role("status")).to_have_text("Needs approval", timeout=15_000)
        expect(isolated.locator("#request-summary")).to_contain_text("USD")

        stale = profile.new_page()
        stale.goto(app_url)
        expect(stale.get_by_role("textbox", name="Currency")).to_have_attribute("placeholder", "EUR")
        page.get_by_role("link", name="New investigation").click()
        expect(currency).to_have_attribute("placeholder", "EUR")
        currency.fill("usd")
        with page.expect_request("**/api/runs") as change:
            enter_request(page, "Software Engineer", "San Francisco")
        submitted = change.value.post_data_json
        assert isinstance(submitted, dict) and submitted["currency"] == "USD"
        expect(page.get_by_role("status")).to_have_text("Needs approval", timeout=15_000)

        with stale.expect_request("**/api/runs") as unchanged:
            enter_request(stale, "Software Engineer", "San Francisco")
        submitted = unchanged.value.post_data_json
        assert isinstance(submitted, dict) and "currency" not in submitted
        expect(stale.get_by_role("status")).to_have_text("Needs approval", timeout=15_000)
        expect(stale.locator("#request-summary")).to_contain_text("USD")
        stale.get_by_role("link", name="New investigation").click()
        expect(stale.locator("#currency-help")).to_contain_text("Your saved currency is USD")
        page.goto(completed_url)
        expect(page.get_by_role("status")).to_have_text("Complete")
        expect(page.locator("#request-summary")).to_contain_text("EUR")


def test_slow_or_failed_preference_read_preserves_typed_currency(app_url: str, chromium: Browser) -> None:
    with chromium.new_context() as context:
        page = context.new_page()
        pending: list[Route] = []
        page.route("**/api/preferences", lambda route: pending.append(route), times=1)
        with page.expect_request("**/api/preferences"):
            page.goto(app_url)
        currency = page.get_by_role("textbox", name="Currency")
        currency.fill("cad")
        pending[0].continue_()
        expect(currency).to_have_attribute("placeholder", "USD")
        expect(currency).to_have_value("cad")
        enter_request(page, "Software Engineer", "San Francisco")
        expect(page.get_by_role("status")).to_have_text("Needs approval", timeout=15_000)
        expect(page.locator("#request-summary")).to_contain_text("CAD")

        page.route("**/api/preferences", lambda route: route.abort("failed"), times=1)
        page.get_by_role("link", name="New investigation").click()
        expect(page.locator("#currency-help")).to_contain_text("Couldn’t load your currency preference")
        enter_request(page, "Software Engineer", "San Francisco")
        expect(page.get_by_role("status")).to_have_text("Needs approval", timeout=15_000)
        expect(page.locator("#request-summary")).to_contain_text("CAD")


def test_intake_waits_for_submit_handler_and_keeps_early_currency(app_url: str, chromium: Browser) -> None:
    with chromium.new_context() as context:
        page = context.new_page()
        scripts: list[Route] = []
        page.route("**/assets/app.js", lambda route: scripts.append(route), times=1)
        page.goto(app_url, wait_until="commit")
        start = page.get_by_role("button", name="Start investigation")
        expect(start).to_be_disabled()
        page.get_by_role("textbox", name="Job title").fill("Software Engineer")
        page.get_by_role("textbox", name="Location").fill("San Francisco")
        currency = page.get_by_role("textbox", name="Currency")
        currency.fill("inr")
        currency.press("Enter")
        expect(start).to_be_disabled()
        scripts[0].continue_()
        expect(start).to_be_enabled()
        start.click()
        expect(page.get_by_role("status")).to_have_text("Needs approval", timeout=15_000)
        expect(page.locator("#request-summary")).to_contain_text("INR")
        preference = page.request.get(f"{app_url}/api/preferences")
        assert preference.ok and preference.json() == {"currency": "INR"}
