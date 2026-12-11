"""Command line entry points for the local service and explicit jobs capture."""

import argparse
import json
import logging
import sys
from datetime import UTC, date, datetime
from pathlib import Path

from pydantic import ValidationError

from .config import Settings, disable_telemetry


def _as_of(fixed: date | None) -> date:
    return fixed if fixed is not None else datetime.now(UTC).date()


def main() -> int:
    parser = argparse.ArgumentParser(prog="talent-scout")
    commands = parser.add_subparsers(dest="command", required=True)
    server = commands.add_parser("serve", help="Open the local web workspace.")
    server.add_argument("--live", action="store_true", help="Enable HTTPS requests to approved Ashby boards.")
    server.add_argument("--port", type=int)
    server.add_argument(
        "--as-of", type=date.fromisoformat, help="Reference date for replaying captured data."
    )
    capture = commands.add_parser("capture", help="Fetch real Ashby data for offline work.")
    capture.add_argument("--output", type=Path)
    args = parser.parse_args()
    disable_telemetry()
    from .jobs import DEFAULT_BOARDS, AshbySource, JobSource
    from .model import OllamaModel
    from .server import ScoutServer
    from .service import Service, claim_worker

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        settings = Settings.load()
        boards = settings.board_ids(DEFAULT_BOARDS)
        if args.command == "capture":
            output: Path = args.output or settings.snapshot
            result = AshbySource(boards).stage(output)
            print(
                json.dumps(
                    {
                        "event": "capture_written",
                        "path": str(output),
                        "normalized_postings": len(result.postings),
                        "boards": result.boards,
                        "issues": [issue.model_dump() for issue in result.issues],
                    }
                )
            )
            return 0
        port = settings.port if args.port is None else args.port
        if not 1024 <= port <= 65535:
            raise ValueError("Use a port between 1024 and 65535.")
        snapshot = None if args.live or settings.jobs_mode == "live" else settings.snapshot
        if snapshot is not None and not snapshot.is_file():
            print(
                "Capture a snapshot with 'talent-scout capture' or start with 'talent-scout serve --live'.",
                file=sys.stderr,
            )
            return 2
        # Validate the selected board IDs before accepting intake.
        AshbySource(boards, snapshot)

        def source() -> JobSource:
            return AshbySource(boards, snapshot)

        with claim_worker(settings.data_dir):
            app = Service(
                settings.data_dir,
                OllamaModel(settings.model, settings.model_timeout),
                source,
                today=lambda: _as_of(args.as_of),
                target=settings.target,
            )
            try:
                app.recover_interrupted_jobs()
                with ScoutServer(app, port, public_origin=settings.public_origin) as http:
                    print(f"Talent Market Scout ready at http://127.0.0.1:{http.server_port}", flush=True)
                    http.serve_forever()
            finally:
                app.close()
    except KeyboardInterrupt:
        return 0
    except ValidationError:
        print("Invalid Scout settings. See .env.example for valid values.", file=sys.stderr)
        return 2
    except (ValueError, RuntimeError, OSError) as error:
        print(
            f"Scout could not start or capture the boards ({type(error).__name__}). Check the local configuration.",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
