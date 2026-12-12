# Verification report

Verification was performed on macOS arm64 with Python 3.12.13 and Playwright Chromium 149.0.7827.55. The local inference service used Ollama 0.32.13 and Qwen3 4B Q4_K_M. See the [dependency inventory](DEPENDENCIES.md) for pinned software and model provenance.

## Automated checks

| Check | Coverage |
| --- | --- |
| `make test` | 58 tests passed, including 21 unit, 29 integration, and 8 Playwright cases. Six integration cases exercise the sample exporter and reconcile the published artifacts. Other cases process 205 postings in batches of at most six and verify the merge when one of three concurrent workers returns malformed output. |
| `make verify` | Test suite, Ruff lint and formatting, strict mypy on the application, tests, scripts and deployment supervisor, JavaScript syntax, wheel and source build. |
| Cross-run currency | Stock LangGraph reads the persisted item after a service restart. Tests cover atomic rollback, concurrent run admission, idempotent retries, legacy data, browser isolation, stale tabs, delayed browser initialization, and exported compensation in the effective currency. |
| macOS outbound policy | A connection attempt to a non-loopback documentation address returned permission denied. The loopback browser and API tests completed under the policy. |
| Live source capture | Eight allowlisted Ashby boards returned 1,632 normalized postings, with zero source issues. Snapshot replay verified the same capture with the external transport disabled. |

Workflow tests use invented postings and a controlled model interface. The published-sample tests read the committed artifacts from two live Ashby and Ollama investigations. The 2:22 walkthrough exercises both review steps using a saved capture of real postings. FFmpeg decoded the full H.264 video and AAC audio. Both video runs used Qwen to choose searches and used keyword fallback for some skill extraction. [Sample index](samples/README.md) · [Walkthrough](DEMO.md)

## Deployment check

An unauthenticated Chromium session opened the public HTTPS app, started **Engineer, California**, reloaded at clarification, and supplied **Software Engineer, San Francisco**. It reloaded the proposed plan, changed the target to seven and approved it. The run kept its ID across both pauses. Qwen chose a live Ashby search across all eight boards. The API reported 18 matches, seven analyzed postings and zero source issues. The browser downloaded both exports. The JSON validated as `MarketBrief`, the Markdown exactly matched the renderer and all insight IDs resolved to evidence. [Public launcher](https://tsjj-talent-market-scout.static.hf.space/) · [Reproducible browser check](scripts/verify_public.py)

The currency-memory check started two distinct investigations from one browser through the public launcher. The first selected EUR and downloaded a one-posting brief. After the worker restarted on the same HTTPS hostname, the browser retrieved its EUR preference and a separate browser profile received `{"currency":null}`. The second run omitted the currency field in its HTTP request, inherited EUR and produced a seven-posting brief from 18 matches. Both formats used EUR. The check validates the frozen currency in each JSON export and compares each Markdown download with the rendered brief.

A later public check caught a connection interruption after approval. The graph finished and reloading the saved run displayed its brief. The browser now gives each status read 30 seconds and continues polling an active investigation through longer outages. A Playwright regression drops one read, returns four consecutive HTTP 503 responses and verifies that the sixth read displays the original brief with a single approval. A separate case verifies that a missing run returns HTTP 404 and polling stops. [Browser tests](tests/e2e/test_ui.py)

After deploying the fix, a fresh browser completed both public investigations and downloaded their JSON and Markdown briefs. EUR carried from the first thread to the second and a separate browser profile had no saved preference. The second search returned 18 matches across eight boards, analyzed seven postings and reported zero source issues.

The standalone Hugging Face Space serves the launch link. A Cloudflare tunnel carries HTTPS requests to a dedicated worker on the operator’s Mac. The worker uses its own SQLite directory and loopback Ollama endpoint. The public demo depends on the host and its network connection.

## Live sample evidence

| Original intake | Clarification questions | Search window and matches | Analyzed | Comparable USD pay | Median annual USD base pay |
| --- | ---: | --- | ---: | ---: | ---: |
| Software Engineer, San Francisco | 0 | 21 days → 18 | 12 | 10 | 336,000 |
| Engineer, New York | 2 | 19 days → 7, then 43 days → 20 | 12 | 9 | 312,500 |

The original SQLite checkpoints establish the submitted role and location, questions, answers and plan decisions. San Francisco approved the proposal. New York narrowed the scope to Software Engineer in New York City and changed the initial lookback from 30 to 28 days. The exported JSON agrees with each stored final brief, and its Markdown is an exact match for the renderer. [San Francisco review](samples/clear/questions.md) · [New York review](samples/clarified/questions.md)

Replaying the three actual queries against a separate same-day capture of 1,632 postings reproduced their match counts and retained IDs in order. Each CSV records all matches by query and marks the 12 analyzed postings. Their pay ranges and counted skills come from the original checkpoints. Recalculating the summaries reproduced the salary bands, employer and skill rankings, recency, disclosure counts and insight citations. [San Francisco posting evidence](samples/clear/evidence.csv) · [New York posting evidence](samples/clarified/evidence.csv)

The Markdown write-up rendered on one Letter page and one A4 page at 11-point body type with 0.8-inch margins. [One-page write-up](WRITEUP.md)

## Skills applied

- PDF inspection for the provided assessment.
- Create Plan and C4 Architecture for the plan and Mermaid flow.
- LangGraph and LangChain for the checkpointed state machine and bound tool.
- API Design, Security Best Practices, and Code Review Excellence for request validation, source boundaries, privacy and defensive review.
- Frontend Design, UI/UX Pro Max, and Webapp Testing for responsive layout, keyboard flow and browser verification.

## Operating limits

SQLite stores masked inputs and decisions on the host. A run URL grants access to its holder. One investigation runs at a time. Ashby exposes listings only from the configured boards. The match count remains bounded by that scope, and detailed metrics are computed from the retained postings. Coverage and wages can vary over time. Qwen needs several GB of available memory. A large target can queue dozens of model batches and prolong a run when inference is slow or repeatedly times out. The current package audit found BSD, MPL, PSF and supplemental native grants outside the parent allowlist in the prescribed framework stack. The assessment uses the documented framework stack. A production release under the parent MIT/Apache-only policy requires separate license approval. The jobs provider and local inference require no paid API key.
