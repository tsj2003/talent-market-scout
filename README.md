# Talent Market Scout

Enter a role and location, answer any clarification questions, and approve or edit the proposed search. Talent Market Scout analyzes public employer postings to report hiring demand, advertised pay and frequently requested skills. Each finding links to its source postings. The app uses LangGraph for routing and checkpoints, LangChain for jobs tool binding, and Pydantic for the brief and API contracts.

## Open the public demo

[Launch Talent Market Scout](https://tsjj-talent-market-scout.static.hf.space/)

Select **Open the workspace**. Try **Engineer** in **California**, clarify to **Software Engineer** in **San Francisco**, then review or edit the search before approving. The public demo runs the same graph with live Ashby data and Qwen3 4B. Hugging Face serves the launcher. Cloudflare forwards the app requests to a dedicated worker on the operator’s Mac. The Mac and its network connection must be available. Use the launcher when returning to the app because the tunnel address can change. [Deployment and restart instructions](deploy/README.md)

## Run locally

On macOS or Linux, install Git, Make, uv and Ollama. If the Ollama server is inactive, run `ollama serve` in a separate terminal and leave it running. [uv installation](https://docs.astral.sh/uv/getting-started/installation/) · [Ollama download](https://ollama.com/download)

Clone the public repository and run these commands. Setup installs the locked Python dependencies with Python 3.12, pulls Qwen3 4B (about 2.5 GB) and installs Chromium for the browser tests.

```sh
git clone https://github.com/tsj2003/talent-market-scout.git
cd talent-market-scout
make setup
make serve-live
```

Open [the local workspace](http://127.0.0.1:8765). The live command enables HTTPS reads from the public Ashby Job Posting API. It requires no API key. Inference runs on the local Ollama daemon. For a first run, try **Software Engineer** in **San Francisco**. To see the clarification route, enter **Engineer** in **New York**, then specify **Software Engineer** and **New York City**. Both paths show an editable search plan before the first fetch. Review the titles, location, work mode, seniority, initial lookback and posting target, then select **Approve and search**. The run URL keeps the same thread across reloads.

For snapshot replay, stop the live server with Ctrl-C. Capture the postings while online, then start the app against the saved snapshot.

```sh
make capture
make serve
```

On macOS, `make serve` restricts outbound connections to loopback. Linux deployments can use the same snapshot mode with host loopback-only egress controls. The model service should use only staged, local models. Capture and live mode explicitly allow the fixed Ashby host. The app serves HTML, JavaScript, and CSS locally.

The defaults work as supplied. To customize a fresh clone, run `cp .env.example .env` and edit the local copy. Git ignores `.env`. Environment variables take precedence over file values. If you choose a different local model, set `SCOUT_MODEL` to its tag and use the same tag for `MODEL` when running `make setup`. [Example settings](.env.example)

Set `SCOUT_TARGET` to change the initial posting target and analysis cap, up to 500. Set `SCOUT_BOARDS` to a comma-separated subset of `openai,ramp,notion,perplexity,ashby,cohere,replit,posthog`. For a snapshot captured on 12 December 2026, this command replays it against that reference date.

```sh
.venv/bin/talent-scout serve --as-of 2026-12-12
```

## Remember a currency across runs

Enter `EUR` in **Currency** and start an investigation. On your next investigation in the same browser, the form shows EUR as your saved currency. Leave the field blank to use it, or enter another three-letter code to replace it. A new browser profile starts with USD. The brief compares advertised pay in the selected currency and does no exchange-rate conversion.

The app saves your selection in a SQLite-backed LangGraph Store. Each run keeps the currency it started with, even if you later change your preference or reopen the run after a worker restart. An anonymous, persistent browser cookie identifies the profile. Clearing the cookie, switching browser profiles, or opening a different deployment hostname starts a separate profile.

API clients can opt into memory by requesting `GET /api/preferences` and keeping the returned cookie. The response contains `{"currency":null}` for a new profile. On `POST /api/runs`, an explicit `currency` sets the preference when the server accepts the run. Omitting the field inherits the last saved currency. Clients that send run requests without a cookie retain the original per-request behavior.

## Read the brief

- The full match count is the largest individual deduplicated query result across the configured boards. Evidence links and analysis metrics cover the retained sample. Counts describe these boards and this time window.
- Each insight contains a confidence tag and contributing posting IDs. High requires at least 30 evidence postings, 60% insight coverage, the run target, at least four boards and three employers, and zero reported source issues. Medium requires at least 10 evidence postings. Smaller samples are Low.
- For comparable pay, Scout selects the most specific applicable geographic tier in the requested currency. It omits unresolved tiers. Hourly, daily, weekly and monthly amounts use 2,080 hours, 260 working days, 52 weeks and 12 months per year. Each posting contributes one midpoint. Five comparable postings are required for a recommended band, calculated from the 25th and 75th percentiles of those midpoints. Expand **Source postings** to inspect each contributing range and tier.
- LangGraph dispatches up to three batches of six postings concurrently using `Send`. The model ranks numbered capabilities drawn from each posting’s duties and qualifications. Scout resolves each selection to that posting and its source quote, checks context, merges it with verified terms from a curated vocabulary and explicit lists, and counts each skill once per posting. A capability omitted from the shortlist cannot be selected by the model. The run notes distinguish schema-valid model selections from those that survived source checks. Each counted skill has a three-to-eight-word source quote in the UI and both exports.
- The outlook estimates demand from posting activity. Fewer than ten analyzed postings or fewer than two employers produces **Insufficient posting evidence**. JSON consumers should read `outlook.evidence_status` first. On abstention, the three-value contract carries `Competitive` as its compatibility default. The boards provide no candidate-supply or time-to-hire measure.

Download the same validated brief as JSON or Markdown. Run notes show the questions and answers, proposed and approved plans, source warnings and actual queries. A model outage activates deterministic search and skill extraction, and the run records that fallback.

## Verify

Full verification requires Node.js for the JavaScript syntax check. On a supported Linux distribution missing Chromium's system libraries, run `.venv/bin/playwright install --with-deps chromium` after `make setup`.

```sh
make verify
```

This runs pytest with plugin autoload disabled, Ruff lint and formatting checks, strict mypy, Node syntax checking, and wheel and source packaging. On macOS the tests run with a loopback-only sandbox. The tests exercise HTTP, LangGraph interrupts, SQLite and Playwright using synthetic postings. The app reads live Ashby boards during `capture` and when serving with `--live` or `SCOUT_JOBS_MODE=live`.

To exercise the deployed workflow, run the following smoke test. It opens the public launcher in Chromium, completes two investigations, and checks that the second inherits the first run’s EUR preference. It verifies both reviews, both export formats and isolation from a fresh browser context.

```sh
.venv/bin/python scripts/verify_public.py https://tsjj-talent-market-scout.static.hf.space/
```

## Limits

Coverage favors technology employers using the listed Ashby boards. The adapter uses the source's latest publication date, so a repost can look recent. English title matching and common geography aliases can miss relevant titles and uncommon regional spellings. Salary evidence in free text and ranges in a different currency are omitted from comparable pay. Salary data describe advertised base pay, which can differ from offers. The service processes one investigation at a time and serializes review decisions by run revision. The local setup binds to loopback. A public demo can use an HTTPS proxy with its exact origin in `SCOUT_PUBLIC_ORIGIN`. Each unguessable run URL grants its holder access to the brief and pending reviews.

The model and provider can time out, and hardware determines latency. If the browser loses contact during a search, leave the run page open to reconnect or reopen the same URL to retrieve the latest checkpoint. The brief preserves partial evidence and marks thin results. The capture and local database should remain on the operator's machine.

## Reviewer materials

- [Architecture](ARCHITECTURE.md) and [requirements matrix](REQUIREMENTS_MATRIX.md)
- [One-page write-up](WRITEUP.md)
- [Two sample runs with review transcripts, JSON and Markdown briefs, and posting-level evidence](samples/README.md)
- [Demo walkthrough](DEMO.md)
- [Rubric evaluation](RUBRIC_EVALUATION.md), [verification report](VERIFICATION_REPORT.md) and [dependency audit](DEPENDENCIES.md)
