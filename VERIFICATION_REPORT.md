# Verification report

Verification was performed on macOS arm64 with Python 3.12.13 and Playwright Chromium 149.0.7827.55. The local inference service used Ollama 0.32.13 and Qwen3 4B Q4_K_M. See the [dependency inventory](DEPENDENCIES.md) for pinned software and model provenance.

## Automated checks

| Check | Coverage |
| --- | --- |
| `make test` | 50 tests, including 21 unit, 23 integration, and 6 Playwright cases. One test processes 205 postings in batches of at most six. Another synchronizes three live workers at a barrier and verifies the final merge after one worker returns malformed output. |
| `make verify` | Test suite, Ruff lint and formatting, strict mypy on the application, tests, scripts and deployment supervisor, JavaScript syntax, wheel and source build. |
| Cross-run currency | Stock LangGraph reads the persisted item after a service restart. Tests cover atomic rollback, concurrent run admission, idempotent retries, legacy data, browser isolation, stale tabs, delayed browser initialization, and exported compensation in the effective currency. |
| macOS outbound policy | A connection attempt to a non-loopback documentation address returned permission denied. The loopback browser and API tests completed under the policy. |
| Live source capture | Eight allowlisted Ashby boards returned 1,632 normalized postings, with zero source issues. Snapshot replay verified the same capture with the external transport disabled. |

The automated tests use invented postings and a controlled model interface. The [sample briefs](samples/) exercise production HTTP and Ollama with current source records. The [2:22 recording](DEMO.md) exercises both review steps using a saved capture of real postings. FFmpeg decoded the full H.264 video and AAC audio without errors. Both recorded runs used Qwen to choose searches and used keyword fallback for some skill extraction.

## Deployment check

An unauthenticated Chromium session opened the public HTTPS app, started **Engineer, California**, reloaded at clarification, and supplied **Software Engineer, San Francisco**. It reloaded the proposed plan, changed the target to seven and approved it. The run kept its ID across both pauses. Qwen chose a live Ashby search across all eight boards. The API reported 18 matches, seven analyzed postings and zero source issues. The browser downloaded both exports. The JSON validated as `MarketBrief`, the Markdown exactly matched the renderer and all insight IDs resolved to evidence. [Public launcher](https://tsjj-talent-market-scout.static.hf.space/) · [Reproducible browser check](scripts/verify_public.py)

The currency-memory check started two distinct investigations from one browser through the public launcher. The first selected EUR and downloaded a one-posting brief. After the worker restarted on the same HTTPS hostname, the browser retrieved its EUR preference and a separate browser profile received `{"currency":null}`. The second run omitted the currency field in its HTTP request, inherited EUR and produced a seven-posting brief from 18 matches. Both formats used EUR. The check validates the frozen currency in each JSON export and compares each Markdown download with the rendered brief.

The standalone Hugging Face Space serves the launch link. A Cloudflare tunnel carries HTTPS requests to a dedicated worker on the operator’s Mac. The worker uses its own SQLite directory and loopback Ollama endpoint. The public demo depends on the host and its network connection.

## Live sample evidence

| Scenario | Search windows | Full matches | Analyzed | Comparable USD pay |
| --- | --- | --- | --- | --- |
| Software Engineer in San Francisco | 21 days | 18 | 12 | 10 |
| Engineer in New York, clarified to Software Engineer in New York City | 19 and 43 days | 20 | 12 | 9 |

Every search was selected by Qwen through the bound LangChain tool. All eight configured boards responded on both runs. Both exports passed Pydantic validation, their Markdown matched the same brief, and every insight's evidence references were present. The San Francisco sample accepted the proposed plan. The New York sample records both clarification answers and a change to the initial lookback from 30 to 28 days on the same thread.

## Skills applied

- PDF inspection for the provided assessment.
- Create Plan and C4 Architecture for the plan and Mermaid flow.
- LangGraph and LangChain for the checkpointed state machine and bound tool.
- API Design, Security Best Practices, and Code Review Excellence for request validation, source boundaries, privacy and defensive review.
- Frontend Design, UI/UX Pro Max, and Webapp Testing for responsive layout, keyboard flow and browser verification.

## Operating limits

SQLite stores masked inputs and decisions on the host. A run URL grants access to its holder. One investigation runs at a time. Ashby exposes listings only from the configured boards. The match count remains bounded by that scope, and detailed metrics are computed from the retained postings. Coverage and wages can vary over time. Qwen needs several GB of available memory. A large target can queue dozens of model batches and prolong a run when inference is slow or repeatedly times out. The current package audit found BSD, MPL, PSF and supplemental native grants outside the parent allowlist in the prescribed framework stack. The assessment uses the documented framework stack. A production release under the parent MIT/Apache-only policy requires separate license approval. The jobs provider and local inference require no paid API key.
