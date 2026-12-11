# Verification report

Verification was performed on macOS arm64 with Python 3.12.13 and Playwright Chromium 149.0.7827.55. The local inference service used Ollama 0.32.13 and Qwen3 4B Q4_K_M. See the [dependency inventory](DEPENDENCIES.md) for pinned software and model provenance.

## Automated checks

| Check | Coverage |
| --- | --- |
| `make test` | 31 tests, including 21 unit, 7 integration, and 3 Playwright cases. The large-run check processes 205 postings in batches of at most six. |
| `make verify` | Test suite, Ruff lint and formatting, strict mypy on application, tests and scripts, JavaScript syntax, wheel and source build. |
| macOS outbound policy | A connection attempt to a non-loopback documentation address returned permission denied. The loopback browser and API tests completed under the policy. |
| Live source capture | Eight allowlisted Ashby boards returned 1,632 normalized postings, with zero source issues. Snapshot replay verified the same capture with the external transport disabled. |

The automated tests use invented postings and a controlled model interface. The [sample briefs](samples/) exercise production HTTP and Ollama with current source records. The [recording](DEMO.md) shows the earlier live-provider fallback cases. FFmpeg decoded the full 2:18 H.264 and AAC recording without errors.

## Live sample evidence

| Scenario | Search windows | Full matches | Analyzed | Comparable USD pay |
| --- | --- | --- | --- | --- |
| Software Engineer in San Francisco | 21 days | 18 | 12 | 10 |
| Engineer in New York, clarified to Software Engineer in New York City | 21 and 45 days | 21 | 12 | 9 |

Every search was selected by Qwen through the bound LangChain tool. All eight configured boards responded on both runs. Both exports passed Pydantic validation, their Markdown matched the same brief, and every insight's evidence references were present. The New York sample records both clarification answers on the original thread.

## Skills applied

- PDF inspection for the provided assessment.
- Create Plan and C4 Architecture for the plan and Mermaid flow.
- LangGraph and LangChain for the checkpointed state machine and bound tool.
- API Design, Security Best Practices, and Code Review Excellence for request validation, source boundaries, privacy and defensive review.
- Frontend Design, UI/UX Pro Max, and Webapp Testing for responsive layout, keyboard flow and browser verification.

## Operating limits

The worker is local and single-operator. Ashby exposes listings only from the configured boards. The match count remains bounded by that scope, and detailed metrics are computed from the retained postings. Coverage and wages can vary over time. The Qwen process needs several GB of available memory, and real-model latency depends on hardware. The current package audit found BSD, MPL, PSF and supplemental native grants outside the parent allowlist in the prescribed framework stack. The project records those exceptions and uses no paid API keys.
