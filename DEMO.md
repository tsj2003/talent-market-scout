# Talent Scout walkthrough

[Watch the 2:18 walkthrough](demo/talent-scout-walkthrough.mp4)

The walkthrough follows a software engineer request for San Francisco, then clarifies an ambiguous request for an engineer in New York. It shows the evidence for an individual finding, reloads an interrupted run, resumes it with a more specific role and location, and downloads the resulting Markdown brief. The closing chapter shows the typed graph state, conditional routing, and how the API resumes on the same checkpoint thread.

Both recorded investigations used live postings and deterministic fallbacks when model output was unavailable. The San Francisco run found 28 matching postings and analysed 16. The New York City run found 35 and analysed 16. The [sample briefs](samples/README.md) come from later live runs using the updated schema-constrained model integration.

| Time | Chapter |
| --- | --- |
| 0:00 | Start a specific hiring request |
| 0:23 | Inspect the San Francisco brief and trace a finding to its sources |
| 0:51 | Clarify, reload, and resume the New York investigation |
| 1:20 | Review run notes and download from the same investigation |
| 1:42 | Walk through graph routing and checkpoint resume code |

## Reproduce the recording

Use macOS with the Samantha system voice, FFmpeg, and Playwright Chromium. Follow the [local setup in the README](README.md#run-locally) and start the app with your configured local Ollama model. The walkthrough uses the live public Ashby postings API with an analysis target of 16 on 12 December 2026. The clips omit the waits for inference and use system text-to-speech narration.

```sh
SCOUT_TARGET=16 make serve-live
```

To use a local snapshot, run `make capture` and `SCOUT_TARGET=16 make serve`. Leave the app running and record the walkthrough in a second terminal.

```sh
uv run --locked python scripts/record_demo.py \
  --app-url http://127.0.0.1:8765 \
  --output demo/talent-scout-walkthrough.mp4
```

The recorder creates two fresh investigations. It requires source evidence for both and exits with an error if either investigation fails. The finished video is an MP4 with H.264 video and AAC audio. Use a new output path to record again.

## Walk through it live

1. Start with **Software Engineer** in **San Francisco**. Open a finding’s sources and compare its posting count with the matching and analysed totals.
2. Start a second request with **Engineer** in **New York**. Reload while the graph is paused, then answer **Software Engineer** and **New York City**. Check the resulting run notes and download a brief.
3. Open `src/talent_scout/graph.py` and trace the intake and evidence-count decisions. Open `src/talent_scout/service.py` and point to `Command(resume=answers)` and the saved thread ID. Explain that the brief samples postings and does not measure the supply of available candidates.
