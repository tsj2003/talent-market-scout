# Public demo operations

[Open the public launcher](https://tsjj-talent-market-scout.static.hf.space)

The Hugging Face Static Space serves a launch page. Its button opens the Scout UI in a separate tab over Cloudflare HTTPS. A dedicated service on the operator's Mac runs the complete graph, fetches live Ashby postings, and calls the local Qwen3 4B model. The initial posting target is 12 and reviewers can edit it before fetching. The public app requires the Mac to be awake, online, and logged in. Cloudflare Quick Tunnels provide best-effort demo connectivity. [Quick Tunnel limits](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/do-more-with-tunnels/trycloudflare/)

## Installed components

| Component | Installed location or resource |
| --- | --- |
| Static launch page | [TSJJ/talent-market-scout](https://huggingface.co/spaces/TSJJ/talent-market-scout) |
| Homebrew cloudflared 2026.12.0 | `/opt/homebrew/opt/cloudflared/bin/cloudflared` |
| Dedicated lockfile-based Python 3.12 environment and application wheel | `~/Library/Application Support/TalentMarketScoutDemo/runtime/` |
| Supervisor and launcher templates | `~/Library/Application Support/TalentMarketScoutDemo/deploy/` |
| Per-login service | `~/Library/LaunchAgents/local.talent-market-scout.public-demo.plist` |
| Public runs and checkpoints | `~/Library/Application Support/TalentMarketScoutDemo/public/data/` |

The supervisor uses the existing Hugging Face CLI with the operator's saved account to upload only the rendered `index.html` and the Space's `README.md`. The app and tunnel receive their own environment and isolated home directory. The only incoming route targets Scout on `127.0.0.1:18769`. The local Ollama service listens on `127.0.0.1:11434`. The demo has its own SQLite files and does not read the development dataset. A person with a run URL can view the run and submit a pending review.

## Manage the installed Mac service

Run these in the logged-in operator's terminal.

```sh
demo_job="gui/$(id -u)/local.talent-market-scout.public-demo"
demo_plist="$HOME/Library/LaunchAgents/local.talent-market-scout.public-demo.plist"
demo_root="$HOME/Library/Application Support/TalentMarketScoutDemo"

# Check the worker and its last verified public origin.
launchctl print "$demo_job"
cat "$demo_root/public/origin"
tail -20 "$demo_root/service.log"

# Stop, then start when needed.
launchctl bootout "$demo_job"
launchctl bootstrap "gui/$(id -u)" "$demo_plist"

# Restart a running service.
launchctl kill SIGTERM "$demo_job"
```

The LaunchAgent starts at login and relaunches its supervisor after exit. The existing Homebrew Ollama service also starts at login. The supervisor terminates both child processes on exit. Each fresh tunnel receives a new hostname. The supervisor verifies that the public HTTPS endpoint serves the local UI before updating the Space. Allow time for DNS and the static page to refresh. Bookmarks to the launcher keep working across address changes. To reopen an earlier run after a rotation, append its original `?run=…` query to the new workspace URL.

## Update the runtime

Run from the repository root after the verification suite passes. Complete active investigations before restarting the service.

```sh
demo_root="$HOME/Library/Application Support/TalentMarketScoutDemo"
uv export --locked --no-dev --no-emit-project --format requirements-txt \
  -o "$demo_root/runtime/requirements.txt" --quiet
uv pip sync --require-hashes --python "$demo_root/runtime/venv/bin/python" \
  "$demo_root/runtime/requirements.txt"
uv build --wheel --out-dir "$demo_root/runtime"
uv pip install --no-deps --reinstall --python "$demo_root/runtime/venv/bin/python" \
  "$demo_root/runtime/talent_scout-1.0.0-py3-none-any.whl"
cp deploy/host_demo.py "$demo_root/deploy/"
cp deploy/space/{README.md,index.html} "$demo_root/deploy/space/"
launchctl kill SIGTERM "gui/$(id -u)/local.talent-market-scout.public-demo"
```

Verify the full public route from the repository's development environment. This creates a real demo run, reloads both review stages, edits the plan, and checks the resulting JSON and Markdown downloads.

```sh
.venv/bin/python scripts/verify_public.py https://tsjj-talent-market-scout.static.hf.space
```
