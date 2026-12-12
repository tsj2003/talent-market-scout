# Talent Market Scout

Enter a role and location, answer any clarification questions, and approve or edit the proposed search. Talent Market Scout returns a hiring brief with links to the postings behind each finding. The app uses LangGraph for routing and checkpoints, LangChain for jobs tool binding, and Pydantic for the brief and API contracts.

## Open the public demo

[Launch Talent Market Scout](https://tsjj-talent-market-scout.static.hf.space/)

Select **Open the workspace**. Try **Engineer** in **California**, clarify to **Software Engineer** in **San Francisco**, then review or edit the search before approving. The public demo runs the same graph with live Ashby data and Qwen3 4B. Hugging Face serves the launcher. Cloudflare forwards the app requests to a dedicated worker on the operator’s Mac. The Mac and its network connection must be available. Use the launcher when returning to the app because the tunnel address can change. [Deployment and restart instructions](deploy/README.md)

## Run locally

On macOS or Linux, install [uv](https://docs.astral.sh/uv/), [Ollama](https://ollama.com/), and Make. Start Ollama if its server is inactive. The default Qwen3 4B download is about 2.5 GB. Use Python 3.12 and leave room for the model and Chromium.

```sh
make setup
make serve-live
```

Open [the local workspace](http://127.0.0.1:8765). The live command enables HTTPS reads from the public Ashby Job Posting API. It requires no API key. Inference runs on the local Ollama daemon. For a first run, try **Software Engineer** in **San Francisco**. To see the clarification route, enter **Engineer** in **New York**, then specify **Software Engineer** and **New York City**. Both paths show an editable search plan before the first fetch. Review the titles, location, work mode, seniority, initial lookback and posting target, then select **Approve and search**. The run URL keeps the same thread across reloads.

For work without public egress, capture once and use the local snapshot.

```sh
make capture
make serve
```

On macOS, `make serve` restricts outbound connections to loopback. Linux deployments can use the same snapshot mode with host loopback-only egress controls. The model service should use only staged, local models. Capture and live mode explicitly allow the fixed Ashby host. The app serves HTML, JavaScript, and CSS locally.

Settings can come from environment variables or a local `.env` based on [the example](.env.example). Process values take precedence. Set `SCOUT_TARGET` to change the minimum evidence target and the maximum number of postings analyzed, up to 500. Set `SCOUT_BOARDS` to a comma-separated subset of `openai,ramp,notion,perplexity,ashby,cohere,replit,posthog`. To replay a capture against the original reference date, run:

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
- Pay disclosure measures parseable structured base pay in any currency. Compensation statistics retain the requested currency, usually USD. Hourly figures use 2,080 hours a year, daily figures use 260 working days, weekly figures use 52 weeks, and monthly figures use 12 months. Each posting contributes one midpoint. The suggested band uses its 25th and 75th percentiles and requires five observations.
- Skill counts merge known aliases and count each skill once per posting. LangGraph dispatches up to three batches concurrently using `Send`. Each batch contains up to six postings. The local model proposes skills with short source quotes. The application checks those quotes. Postings without usable model evidence fall back to a limited skill dictionary.
- The outlook uses recent posting activity as a demand proxy. Candidate supply and time-to-hire are outside the evidence provided by the boards.

Download the same validated brief as JSON or Markdown. Run notes show the questions and answers, proposed and approved plans, source warnings, and actual queries. If the model is unavailable, the graph uses bounded search choices and a limited skill dictionary, with that fallback recorded in the brief.

## Verify

```sh
make verify
```

This runs pytest with plugin autoload disabled, Ruff lint and formatting checks, strict mypy, Node syntax checking, and wheel and source packaging. On macOS the tests run with a loopback-only sandbox. The tests exercise actual HTTP, LangGraph interrupts, SQLite, and Playwright using synthetic source records. Only `capture` and `serve --live` fetch public postings. Node is needed for the JavaScript check.

To exercise the deployed workflow, run the following smoke test. It opens the public launcher in Chromium, completes two investigations, and checks that the second inherits the first run’s EUR preference. It verifies both reviews, both export formats and isolation from a fresh browser context.

```sh
.venv/bin/python scripts/verify_public.py https://tsjj-talent-market-scout.static.hf.space/
```

## Limits

Coverage favors technology employers using the listed Ashby boards. The adapter uses the source's latest publication date, so a repost can look recent. English title matching and common geography aliases can miss relevant titles and uncommon regional spellings. Salary evidence in free text and ranges in a different currency are omitted from comparable pay. Salary data describe advertised base pay, which can differ from offers. The service processes one investigation at a time and serializes review decisions by run revision. The local setup binds to loopback. A public demo can use an HTTPS proxy with its exact origin in `SCOUT_PUBLIC_ORIGIN`. Each unguessable run URL grants its holder access to the brief and pending reviews.

The model and provider can time out, and hardware determines latency. The brief preserves partial evidence and marks thin results. The capture and local database should remain on the operator's machine.

## Reviewer materials

- [Architecture](ARCHITECTURE.md) and [requirements matrix](REQUIREMENTS_MATRIX.md)
- [One-page write-up](WRITEUP.md)
- [Two sample runs](samples/README.md)
- [Demo walkthrough](DEMO.md)
- [Verification report](VERIFICATION_REPORT.md) and [dependency audit](DEPENDENCIES.md)
