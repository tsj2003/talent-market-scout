"""Create a narrated walkthrough of live Talent Scout runs on macOS."""

import argparse
import html
import json
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.parse import parse_qs, urlsplit
from urllib.request import ProxyHandler, build_opener

from playwright.sync_api import Browser, Page, ViewportSize, expect, sync_playwright

_ROOT = Path(__file__).resolve().parents[1]
_VIEWPORT: ViewportSize = {"width": 1200, "height": 800}
_TIMEOUT = 12 * 60


def run(*args: str) -> str:
    return subprocess.run(args, check=True, text=True, stdout=subprocess.PIPE).stdout.strip()


def duration(path: Path) -> float:
    return float(
        run(
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        )
    )


def cue(page: Page, start: float, seconds: float) -> None:
    """Hold the recording through a narration cue."""
    page.wait_for_timeout(max(0, seconds - (monotonic() - start)) * 1000)


def record[Result](
    browser: Browser,
    directory: Path,
    number: int,
    narration: str,
    seconds: float,
    scene: Callable[[Page, float], Result],
) -> tuple[Path, Result]:
    audio = directory / f"scene-{number}.aiff"
    run("say", "-v", "Samantha", "-r", "152", "-o", str(audio), narration)
    length = max(seconds, duration(audio) + 0.5)
    context = browser.new_context(
        viewport=_VIEWPORT, record_video_dir=directory, record_video_size=_VIEWPORT, reduced_motion="reduce"
    )
    try:
        page = context.new_page()
        if page.video is None:
            raise RuntimeError("Playwright video was unavailable.")
        video = page.video
        started = monotonic()
        result = scene(page, started)
        cue(page, started, length)
    finally:
        context.close()
    # Clone the last video frame over the recorder's short end-of-stream boundary.
    clip = directory / f"scene-{number}.mp4"
    run(
        "ffmpeg",
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(video.path()),
        "-i",
        str(audio),
        "-t",
        f"{length:.3f}",
        "-vf",
        "fps=24,tpad=stop_mode=clone:stop_duration=2",
        "-af",
        "apad",
        "-c:v",
        "libx264",
        "-crf",
        "24",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-ar",
        "48000",
        "-ac",
        "2",
        "-b:a",
        "96k",
        str(clip),
    )
    print(f"Recorded chapter {number} ({length:.0f}s)", flush=True)
    return clip, result


def enter(page: Page, label: str, value: str) -> None:
    field = page.get_by_role("textbox", name=label, exact=True)
    field.click()
    field.press_sequentially(value, delay=50)


def run_id(page_url: str) -> str:
    return parse_qs(urlsplit(page_url).query)["run"][0]


def wait_for_brief(app_url: str, page_url: str) -> None:
    identifier = run_id(page_url)
    opener = build_opener(ProxyHandler({}))
    deadline = monotonic() + _TIMEOUT
    while monotonic() < deadline:
        with opener.open(f"{app_url}/api/runs/{identifier}", timeout=10) as response:
            result = json.load(response)
        if result["status"] == "completed":
            if not result["brief"]["evidence"]:
                raise RuntimeError(f"Run {identifier} has no source evidence for the demo.")
            return
        if result["status"] != "running":
            raise RuntimeError(f"Run {identifier} stopped in {result['status']}.")
        sleep(1)
    raise RuntimeError(f"Timed out waiting for run {identifier}.")


def excerpt(path: str, first: str, last: str) -> tuple[str, int]:
    lines = (_ROOT / path).read_text(encoding="utf-8").splitlines()
    begin = next(index for index, line in enumerate(lines) if line.strip().startswith(first))
    end = next(index for index in range(begin, len(lines)) if lines[index].strip().startswith(last))
    return "\n".join(lines[begin : end + 1]), begin + 1


def show_code(page: Page, title: str, file: str, first: str, last: str) -> None:
    source, line = excerpt(file, first, last)
    page.set_content(
        f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{html.escape(title)}</title>
        <style>
        body {{ font: 18px system-ui, sans-serif; color: #e4edfc; background: #172b50; margin: 56px; }}
        h1 {{ font-size: 40px; margin: 0 0 8px; letter-spacing: -.03em; }}
        p {{ color: #b6c9e9; margin: 0 0 22px; }}
        pre {{ font: 17px/1.47 ui-monospace, monospace; white-space: pre-wrap; color: #e8f1ff;
               background: #101e37; border: 1px solid #556f9d; border-radius: 12px; padding: 24px; }}
        </style></head><body><h1>{html.escape(title)}</h1>
        <p>{html.escape(file)} · line {line}</p><pre>{html.escape(source)}</pre></body></html>"""
    )


def capture(app_url: str, output: Path) -> None:
    def clear(page: Page, started: float) -> str:
        page.goto(app_url)
        cue(page, started, 4)
        enter(page, "Job title", "Software Engineer")
        enter(page, "Location", "San Francisco")
        cue(page, started, 11)
        page.get_by_role("button", name="Start investigation").click()
        review = page.get_by_role("heading", name="Review the search plan")
        expect(review).to_be_visible(timeout=15_000)
        review.evaluate("heading => heading.scrollIntoView({block: 'start'})")
        cue(page, started, 19)
        page.get_by_role("button", name="Approve and search").click()
        expect(page.locator("#plan-review")).to_be_hidden()
        return page.url

    def pause_and_resume(page: Page, started: float) -> str:
        page.goto(app_url)
        enter(page, "Job title", "Engineer")
        enter(page, "Location", "New York")
        cue(page, started, 5)
        page.get_by_role("button", name="Start investigation").click()
        expect(page.get_by_role("status")).to_have_text("Needs input", timeout=15_000)
        identifier = run_id(page.url)
        cue(page, started, 13)
        page.reload()
        expect(page.get_by_role("status")).to_have_text("Needs input")
        page.get_by_role("heading", name="Clarify the request").scroll_into_view_if_needed()
        cue(page, started, 18)
        page.locator('#questions input[name="role"]').press_sequentially("Software Engineer", delay=45)
        page.locator('#questions input[name="location"]').press_sequentially("New York City", delay=45)
        page.get_by_role("button", name="Continue investigation").click()
        expect(page.get_by_role("status")).to_have_text("Needs approval", timeout=15_000)
        page.get_by_label("Initial lookback (days)").fill("21")
        cue(page, started, 29)
        page.get_by_role("button", name="Approve and search").click()
        expect(page.locator("#plan-review")).to_be_hidden()
        if run_id(page.url) != identifier:
            raise RuntimeError("The clarified request moved to a different run.")
        return page.url

    def show_brief(page: Page, started: float) -> None:
        page.goto(clear_url)
        expect(page.get_by_role("status")).to_have_text("Complete")
        page.get_by_role("heading", name="Software Engineer", exact=True).evaluate(
            "heading => heading.scrollIntoView({block: 'start'})"
        )
        cue(page, started, 7)
        page.get_by_role("heading", name="Market findings").evaluate(
            "heading => heading.scrollIntoView({block: 'start'})"
        )
        cue(page, started, 22)
        page.get_by_role("link", name="Source postings for", exact=False).first.click()

    def show_notes(page: Page, started: float) -> None:
        page.goto(ambiguity_url)
        expect(page.get_by_role("status")).to_have_text("Complete")
        page.get_by_role("heading", name="Software Engineer", exact=True).evaluate(
            "heading => heading.scrollIntoView({block: 'start'})"
        )
        cue(page, started, 5)
        notes = page.get_by_role("heading", name="Run notes")
        notes.evaluate("heading => heading.scrollIntoView({block: 'start'})")
        cue(page, started, 8)
        page.get_by_text("Edited and approved search plan", exact=True).click()
        cue(page, started, 12)
        page.get_by_text("Search attempts", exact=False).click()
        cue(page, started, 17)
        page.locator(".downloads").scroll_into_view_if_needed()
        with page.expect_download() as result:
            page.get_by_role("link", name="Markdown brief").click()
        if not result.value.suggested_filename.endswith(".md"):
            raise RuntimeError("Expected the Markdown brief download.")

    def explain_code(page: Page, started: float) -> None:
        show_code(page, "Typed graph state", "src/talent_scout/graph.py", "class ScoutState", "brief:")
        cue(page, started, 7)
        show_code(
            page,
            "Conditional graph edges",
            "src/talent_scout/graph.py",
            "graph.add_edge(START",
            'graph.add_edge("brief", END)',
        )
        cue(page, started, 14)
        show_code(
            page,
            "Parallel analysis of posting batches",
            "src/talent_scout/graph.py",
            "def analyse(state:",
            "]",
        )
        cue(page, started, 22)
        show_code(
            page,
            "Resume on the same thread",
            "src/talent_scout/service.py",
            "config: RunnableConfig = {",
            "graph.invoke(Command(resume=",
        )

    with TemporaryDirectory(prefix="talent-scout-demo-") as temporary, sync_playwright() as playwright:
        directory = Path(temporary)
        with playwright.chromium.launch(headless=True) as browser:
            intro, clear_url = record(
                browser,
                directory,
                1,
                "Talent Scout investigates hiring markets. I'll start with software engineer in San Francisco. "
                "The request is specific enough to skip clarification. Here are the proposed titles, geography, "
                "lookback and posting target. I can change any of these before the agent fetches jobs. "
                "I'll approve this plan as proposed.",
                23,
                clear,
            )
            print(f"Waiting off camera for clear run {run_id(clear_url)}", flush=True)
            wait_for_brief(app_url, clear_url)
            results, _ = record(
                browser,
                directory,
                2,
                "I cut the search wait. The brief opens with a summary and a hiring outlook. "
                "Each finding includes a confidence tag and the number of postings behind it. "
                "The charts show employer and skill counts. Comparable pay is reported in one "
                "currency and period, with a median and a middle fifty percent. Opening a finding's "
                "sources shows the job postings used for that finding.",
                28,
                show_brief,
            )
            clarify, ambiguity_url = record(
                browser,
                directory,
                3,
                "An ambiguous request takes a different route. Engineer and New York leave the discipline "
                "and the market unspecified, so the graph interrupts with two questions. "
                "I'll reload while paused. The questions stay because SQLite holds the checkpoint. "
                "I'll continue as a software engineer in New York City. The agent now pauses for plan approval "
                "on the same thread. I'll shorten the initial lookback to twenty-one days and start the search.",
                33,
                pause_and_resume,
            )
            print(f"Waiting off camera for clarified run {run_id(ambiguity_url)}", flush=True)
            wait_for_brief(app_url, ambiguity_url)
            run_notes, _ = record(
                browser,
                directory,
                4,
                "Here is the completed brief for New York City. Run notes preserve which questions the "
                "agent asked and how I answered, along with the search plan I approved. "
                "Search attempts show what the tool queried and whether "
                "the search broadened. The validated JSON and Markdown downloads come from this same run.",
                22,
                show_notes,
            )
            code, _ = record(
                browser,
                directory,
                5,
                "This is an explicit, typed LangGraph state graph. Intake routes to the clarification node "
                "or the search plan. A LangChain tool exposes bounded search options to the local model. "
                "A second routing decision widens sparse searches at most twice. LangGraph Send distributes "
                "posting batches for parallel analysis, then merges grounded skill observations. The web API resumes with "
                "Command on the same checkpoint thread. The brief describes the postings found in "
                "this source sample. It does not measure candidate supply or predict time to hire.",
                36,
                explain_code,
            )
        index = directory / "scenes.txt"
        index.write_text(
            "".join(f"file '{clip.name}'\n" for clip in (intro, results, clarify, run_notes, code)),
            encoding="utf-8",
        )
        run(
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "concat",
            "-i",
            str(index),
            "-c",
            "copy",
            "-movflags",
            "+faststart",
            str(output),
        )
    length = duration(output)
    if not 120 <= length <= 180:
        raise RuntimeError(f"The finished recording is {length:.1f}s, outside the 2–3 minute window.")
    print(f"Wrote {output} ({length:.1f}s)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--app-url", default="http://127.0.0.1:8765", help="Running local Talent Scout HTTP URL."
    )
    parser.add_argument("--output", type=Path, required=True, help="New .mp4 path.")
    args = parser.parse_args()
    app_url = args.app_url.rstrip("/")
    address = urlsplit(app_url)
    if (
        address.scheme != "http"
        or address.hostname != "127.0.0.1"
        or not address.port
        or address.username
        or address.password
        or address.path
        or address.query
        or address.fragment
    ):
        parser.error("--app-url must be an HTTP loopback origin with an explicit port.")
    output = args.output.resolve()
    if output.suffix != ".mp4" or output.exists():
        parser.error("--output must be a new .mp4 path.")
    if missing := [tool for tool in ("say", "ffmpeg", "ffprobe") if not shutil.which(tool)]:
        parser.error(f"Missing recording tools: {', '.join(missing)}.")
    output.parent.mkdir(parents=True, exist_ok=True)
    capture(app_url, output)


if __name__ == "__main__":
    main()
