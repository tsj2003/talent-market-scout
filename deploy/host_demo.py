"""Supervise a dedicated Scout demo and publish its current HTTPS link to a static Space."""

import argparse
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from queue import Queue
from threading import Thread
from types import FrameType
from urllib.error import URLError
from urllib.request import urlopen

TUNNEL_URL = re.compile(rb"https://[a-z0-9]+(?:-[a-z0-9]+)*\.trycloudflare\.com\b")
TEMPLATE_DIR = Path(__file__).resolve().parent / "space"


@contextmanager
def child(
    args: list[str], *, capture: bool = False, env: dict[str, str]
) -> Iterator[subprocess.Popen[bytes]]:
    process = subprocess.Popen(
        args,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.STDOUT if capture else None,
        env=env,
    )
    try:
        yield process
    finally:
        process.terminate()
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        if process.stdout:
            process.stdout.close()


def tunnel_origin(tunnel: subprocess.Popen[bytes]) -> str:
    origins: Queue[str] = Queue()

    def drain_log() -> None:
        assert tunnel.stdout is not None
        for line in tunnel.stdout:
            if match := TUNNEL_URL.search(line):
                origins.put(match.group().decode("ascii"))
        origins.put("")

    Thread(target=drain_log, daemon=True).start()
    origin = origins.get(timeout=100)
    if not origin:
        raise RuntimeError("The tunnel exited before assigning a public hostname.")
    return origin


def wait_for_app(origin: str, local: str, app: subprocess.Popen[bytes]) -> None:
    # A newly assigned tunnel hostname can take several minutes to reach recursive DNS caches.
    time.sleep(8)
    deadline = time.monotonic() + 600
    while time.monotonic() < deadline:
        if app.poll() is not None:
            raise RuntimeError("The dedicated demo worker stopped during startup.")
        try:
            with urlopen(local, timeout=4) as direct, urlopen(origin, timeout=5) as public:
                homepage = direct.read(65_536)
                if (
                    b"<title>Talent Scout | Hiring market brief</title>" in homepage
                    and public.read(65_536) == homepage
                ):
                    return
        except (OSError, URLError):
            time.sleep(1)
            continue
        time.sleep(1)
    raise RuntimeError("The public endpoint did not serve the local app.")


def publish(origin: str, space: str, hf: str) -> None:
    with tempfile.TemporaryDirectory() as stage:
        bundle = Path(stage)
        (bundle / "README.md").write_bytes((TEMPLATE_DIR / "README.md").read_bytes())
        template = (TEMPLATE_DIR / "index.html").read_text(encoding="utf-8")
        (bundle / "index.html").write_text(template.replace("{{PUBLIC_ORIGIN}}", origin), encoding="utf-8")
        subprocess.run(
            [
                hf,
                "upload",
                space,
                stage,
                ".",
                "--repo-type",
                "space",
                "--include",
                "README.md",
                "--include",
                "index.html",
                "--commit-message",
                "Update the live demo address",
            ],
            check=True,
            timeout=90,
        )


def exit_on_signal(_signum: int, _frame: FrameType | None) -> None:
    raise SystemExit(0)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", required=True, help="Installed talent-scout executable")
    parser.add_argument("--state", type=Path, required=True, help="Dedicated demo-only storage")
    parser.add_argument("--space", required=True, help="An existing, operator-owned static Space")
    parser.add_argument("--cloudflared", default="cloudflared")
    parser.add_argument("--hf", default="hf")
    parser.add_argument("--port", default=18769, type=int)
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, exit_on_signal)
    restart_worker = False

    def request_worker_restart(_signum: int, _frame: FrameType | None) -> None:
        nonlocal restart_worker
        restart_worker = True

    signal.signal(signal.SIGHUP, request_worker_restart)
    os.umask(0o077)
    state = args.state.resolve()
    state.mkdir(parents=True, exist_ok=True)
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        probe.bind(("127.0.0.1", args.port))
    local = f"http://127.0.0.1:{args.port}"
    private_home = state / "home"
    private_home.mkdir(exist_ok=True)
    env = {"HOME": str(private_home), "PATH": os.defpath, "LANG": "en_US.UTF-8"}
    os.chdir(state)
    with child(
        [args.cloudflared, "tunnel", "--no-autoupdate", "--url", local], env=env, capture=True
    ) as tunnel:
        origin = tunnel_origin(tunnel)
        print(f"Waiting for the public endpoint at {origin}", flush=True)
        app_env = {
            **env,
            "SCOUT_DATA_DIR": str(state / "data"),
            "SCOUT_PUBLIC_ORIGIN": origin,
            "SCOUT_TARGET": "12",
            "SCOUT_MODEL_TIMEOUT": "150",
        }
        published = False
        while tunnel.poll() is None:
            restart_worker = False
            with child([args.app, "serve", "--live", "--port", str(args.port)], env=app_env) as app:
                wait_for_app(origin, local, app)
                if not published:
                    (state / "origin").write_text(origin + "\n", encoding="ascii")
                    print(origin, flush=True)
                    publish(origin, args.space, args.hf)
                    published = True
                while app.poll() is None and tunnel.poll() is None and not restart_worker:
                    time.sleep(2)
            if not restart_worker:
                break
    return 1


if __name__ == "__main__":
    sys.exit(main())
