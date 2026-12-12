"""Loopback HTTP API and same-origin browser assets."""

import json
import re
import secrets
import socket
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from typing import cast
from urllib.parse import urlsplit

from pydantic import ValidationError

from .render import brief_markdown
from .schemas import HiringRequest
from .service import ApiFailure, Approval, Resume, Run, Service

_ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/assets/app.css": ("app.css", "text/css; charset=utf-8"),
    "/assets/app.js": ("app.js", "text/javascript; charset=utf-8"),
}
_RUN_ROUTE = re.compile(r"/api/runs/([a-f0-9]{32})(/resume|/approve|/brief\.json|/brief\.md)?")
_POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; base-uri 'none'; object-src 'none'; form-action 'self'; frame-ancestors 'none'"
)
_MAX_BODY = 8192
_PROFILE_TOKEN = re.compile(r"[a-f0-9]{64}")
_PROFILE_MAX_AGE = 365 * 24 * 60 * 60


class ScoutServer(ThreadingHTTPServer):
    daemon_threads = False

    def __init__(self, service: Service, port: int, *, public_origin: str | None = None) -> None:
        if public_origin is not None:
            parts = urlsplit(public_origin)
            if (
                not parts.hostname
                or public_origin != f"https://{parts.hostname}"
                or not re.fullmatch(r"[a-z0-9.-]+", parts.hostname)
            ):
                raise ValueError("The public origin must be an exact HTTPS hostname.")
        self.public_origin = public_origin
        self.profile_cookie = "__Host-scout_profile" if public_origin else "scout_profile"
        self.service = service
        super().__init__(("127.0.0.1", port), Handler)

    def get_request(self) -> tuple[socket.socket, tuple[str, int]]:
        request, address = super().get_request()
        request.settimeout(10)
        return request, address


class Handler(BaseHTTPRequestHandler):
    server_version = "TalentScout"
    sys_version = ""

    def log_message(self, format: str, *args: object) -> None:
        # Application logs carry safe operation IDs and error codes.
        return None

    def do_GET(self) -> None:
        self._handle(write=False)

    def do_POST(self) -> None:
        self._handle(write=True)

    def _handle(self, *, write: bool) -> None:
        try:
            self._validate_origin(write=write)
            path = urlsplit(self.path).path
            server = cast(ScoutServer, self.server)
            service = server.service
            if not write and path == "/api/preferences":
                profile = self._profile()
                new_profile = secrets.token_hex(32) if profile is None else None
                preferences = service.preferences(profile or new_profile)
                self._reply(
                    200, preferences.model_dump_json().encode(), "application/json", new_profile=new_profile
                )
                return
            if not write and path in _ASSETS:
                name, content_type = _ASSETS[path]
                new_profile = secrets.token_hex(32) if path == "/" and self._profile() is None else None
                self._reply(
                    200,
                    files("talent_scout").joinpath("web", name).read_bytes(),
                    content_type,
                    new_profile=new_profile,
                )
                return
            if write and path == "/api/runs":
                request = HiringRequest.model_validate_json(self._body())
                self._run(
                    service.start(request, self.headers.get("Idempotency-Key"), profile_id=self._profile()),
                    202,
                )
                return
            match = _RUN_ROUTE.fullmatch(path)
            if match:
                run_id, action = match.groups()
                if write and action == "/resume":
                    payload = Resume.model_validate_json(self._body())
                    self._run(service.resume(run_id, payload), 202)
                    return
                if write and action == "/approve":
                    approval = Approval.model_validate_json(self._body(), strict=True)
                    self._run(service.approve(run_id, approval), 202)
                    return
                if not write and action in {None, "/brief.json", "/brief.md"}:
                    run = service.read(run_id)
                    if action is None:
                        self._run(run)
                    else:
                        self._brief(run, action)
                    return
            raise ApiFailure(404, "not_found", "This route does not exist.")
        except ApiFailure as error:
            self._reply(
                error.status, json.dumps({"error": error.error.model_dump()}).encode(), "application/json"
            )
        except ValidationError:
            self._fail(422, "invalid_request", "Check the request fields and try again.")
        except (ConnectionError, TimeoutError):
            self.close_connection = True
        except sqlite3.Error:
            self._fail(
                503, "storage_unavailable", "The local investigation store is temporarily unavailable."
            )
        except (OSError, ValueError):
            self._fail(500, "request_failed", "The request could not be processed.")

    def _validate_origin(self, *, write: bool) -> None:
        server = cast(ScoutServer, self.server)
        local_host = f"127.0.0.1:{server.server_port}"
        expected_origin = server.public_origin or f"http://{local_host}"
        allowed_hosts = {local_host, urlsplit(expected_origin).netloc}
        hosts = self.headers.get_all("Host", [])
        if len(hosts) != 1 or hosts[0] not in allowed_hosts:
            raise ApiFailure(403, "invalid_host", "Open the app using its configured URL.")
        origins = self.headers.get_all("Origin", [])
        if (origins and origins != [expected_origin]) or (
            write and self.headers.get("Sec-Fetch-Site") == "cross-site"
        ):
            raise ApiFailure(403, "cross_origin", "Use the app from its own browser tab.")

    def _profile(self) -> str | None:
        name = cast(ScoutServer, self.server).profile_cookie
        values = []
        for header in self.headers.get_all("Cookie", []):
            for item in header.split(";"):
                key, _, value = item.strip().partition("=")
                if key == name:
                    values.append(value)
        if len(values) == 1 and _PROFILE_TOKEN.fullmatch(values[0]):
            return values[0]
        return None

    def _body(self) -> bytes:
        if self.headers.get("Transfer-Encoding") or self.headers.get_content_type() != "application/json":
            raise ApiFailure(415, "json_required", "Send an application/json request.")
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,8}", lengths[0]):
            raise ApiFailure(400, "length_required", "Send a valid request length.")
        length = int(lengths[0])
        if length > _MAX_BODY:
            raise ApiFailure(413, "request_too_large", "Keep the request under 8 KiB.")
        data = self.rfile.read(length)
        if len(data) != length:
            raise ApiFailure(400, "incomplete_request", "Send the complete request body.")
        return data

    def _run(self, run: Run, status: int = 200) -> None:
        self._reply(status, run.model_dump_json().encode(), "application/json")

    def _brief(self, run: Run, action: str) -> None:
        if run.brief is None:
            raise ApiFailure(409, "brief_pending", "The brief is available after the investigation finishes.")
        if action == "/brief.json":
            self._reply(
                200, run.brief.model_dump_json(indent=2).encode(), "application/json", f"scout-{run.id}.json"
            )
        else:
            self._reply(
                200, brief_markdown(run.brief).encode(), "text/markdown; charset=utf-8", f"scout-{run.id}.md"
            )

    def _fail(self, status: int, code: str, message: str) -> None:
        self._reply(
            status, json.dumps({"error": {"code": code, "message": message}}).encode(), "application/json"
        )

    def _reply(
        self,
        status: int,
        content: bytes,
        content_type: str,
        filename: str | None = None,
        *,
        new_profile: str | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Content-Security-Policy", _POLICY)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        if new_profile is not None:
            server = cast(ScoutServer, self.server)
            secure = "; Secure" if server.public_origin else ""
            self.send_header(
                "Set-Cookie",
                f"{server.profile_cookie}={new_profile}; Path=/; Max-Age={_PROFILE_MAX_AGE}; HttpOnly; SameSite=Lax{secure}",
            )
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(content)
