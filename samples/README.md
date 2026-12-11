# Sample runs

Both samples ran on 12 December 2026 using live Ashby results from eight public boards and the local Qwen3 4B model. Each retained up to 12 postings for analysis. All three searches were model-selected and reported zero source issues. The brief records warnings if model batches fail. The source links reflect what was available on the reference date.

| Scenario | Routing and results | Briefs |
| --- | --- | --- |
| Software Engineer in San Francisco | Clear intake skipped clarification and the reviewer accepted the proposed plan. The model selected a 21-day query that returned 18 unique matches. The graph analyzed 12, including 10 with comparable USD base pay. | [Markdown](clear/brief.md) · [JSON](clear/brief.json) |
| Engineer in New York | The graph paused for two questions. The reviewer answered Software Engineer and New York City, then changed the initial lookback from 30 to 28 days before approving. The model selected a 19-day query with 7 matches, then a 43-day query with 20. The graph analyzed 12, including 9 with comparable USD base pay. | [Markdown](clarified/brief.md) · [JSON](clarified/brief.json) |

The proposed and approved plans, actual date windows, question and answer history, confidence tags, and posting links are in each brief. For a fresh reproduction, run `SCOUT_TARGET=12 make serve-live`, then run `.venv/bin/python scripts/export_samples.py` in another terminal. The posted inventory will change with time.
