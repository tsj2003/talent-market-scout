# Sample runs

Both samples ran on 12 December 2026 using live Ashby results from eight public boards and the local Qwen3 4B model. Each retained up to 12 postings for analysis. There were no source errors or model fallback in either run. The source links reflect what was available on the reference date.

| Scenario | Routing and results | Briefs |
| --- | --- | --- |
| Software Engineer in San Francisco | Clear intake skipped clarification. The model selected a 21-day query that returned 18 unique matches. The graph analyzed 12, including 10 with comparable USD base pay. | [Markdown](clear/brief.md) · [JSON](clear/brief.json) |
| Engineer in New York | The graph paused for two questions. The user answered Software Engineer and New York City. The model selected a 21-day query with 8 matches, then a 45-day query with 21. The graph analyzed 12, including 9 with comparable USD base pay. | [Markdown](clarified/brief.md) · [JSON](clarified/brief.json) |

The date windows, question and answer history, confidence tags, and posting links are in each brief. For a fresh reproduction, run `SCOUT_TARGET=12 make serve-live`, then run `.venv/bin/python scripts/export_samples.py` in another terminal. The posted inventory will change with time.
