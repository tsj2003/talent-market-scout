# Talent Scout walkthrough

## Agent running demo

[Play the 1:24 end-to-end Azure recording](https://talent-scout-qfrx24yhisfgc.centralindia.cloudapp.azure.com/demo/agent-run.mp4) · [Repository copy](demo/azure-agent-run.mp4)

The recording follows one live request from **Engineer in New York** through clarification, plan editing, approval, source inspection and both downloads. The first query found seven matching postings. After expanding the search, the agent found 20 and analyzed the 10 approved by the reviewer. Seven contained comparable USD pay, with a median of USD 312,500. The run notes show where the CPU-hosted model used a fallback. A caption marks the cut over the processing wait. [Live workspace](https://talent-scout-qfrx24yhisfgc.centralindia.cloudapp.azure.com/)

## Graph and code walkthrough

[Play the 2:22 narrated walkthrough](https://talent-scout-qfrx24yhisfgc.centralindia.cloudapp.azure.com/demo/graph-walkthrough.mp4) · [Repository copy](demo/talent-scout-walkthrough.mp4)

The San Francisco request skips clarification and pauses for search-plan approval. The New York request pauses for clarification, survives a reload, then pauses again so the reviewer can edit the initial lookback to 21 days. The video follows a finding to its source postings, opens the approval history, and downloads the resulting Markdown brief. The code chapter shows the typed state, conditional edges, parallel batch dispatch, and checkpoint resume.

Both investigations used a saved snapshot of 1,632 real postings from eight Ashby job boards, with 12 December 2026 as the search reference date. The local Qwen 3 4B model selected every search through the bound tool. Both runs used keyword extraction when some model batches were unavailable. San Francisco found 18 matches and analysed 16. New York City returned 6, 15, and 35 matches on successive searches and analysed 16 distinct postings. The sample exports come from separate runs. [Sample briefs](samples/README.md)

| Time | Chapter |
| --- | --- |
| 0:00 | Start a specific hiring request and approve the proposed search |
| 0:23 | Inspect the San Francisco brief and trace a finding to its sources |
| 0:51 | Clarify, reload, edit the New York search plan, and approve it |
| 1:24 | Review run notes and download from the same investigation |
| 1:46 | Walk through graph routing, parallel analysis, and checkpoint resume code |

## Reproduce the recording

Use macOS with the Samantha system voice, FFmpeg, Playwright Chromium, and a running local Ollama model. The clips omit the waits for inference. [Local setup](README.md#run-locally)

Capture the current boards and start the snapshot-backed app with a posting target of 16.

```sh
make capture
SCOUT_TARGET=16 SCOUT_MODEL_TIMEOUT=45 SCOUT_PORT=8773 make serve
```

To replay the original saved snapshot, keep its file and start the service with `--as-of 2026-12-12`. A fresh snapshot reflects the jobs available on its capture date. Leave the app running and record in a second terminal.

```sh
uv run --locked python scripts/record_demo.py \
  --app-url http://127.0.0.1:8773 \
  --output data/recordings/talent-scout.mp4
```

The recorder creates two fresh investigations. It requires source evidence for both and exits with an error if either investigation fails. The finished video is an MP4 with H.264 video and AAC audio. Use a new output path to record again.

## Walk through it live

1. Start with **Software Engineer** in **San Francisco**. Review the proposed titles and location and select **Approve and search**. Open a finding’s sources and compare its posting count with the matching and analysed totals.
2. Start a second request with **Engineer** in **New York**. Reload while the graph is paused, then answer **Software Engineer** and **New York City**. Edit **Initial lookback (days)** to **21**, approve the plan, then inspect the run notes and download the brief.
3. Trace the intake and evidence-count decisions, follow `Send` into the batch workers, and inspect how the API supplies `Command(resume=command)` to the saved thread. [Graph](src/talent_scout/graph.py) · [Service](src/talent_scout/service.py)
