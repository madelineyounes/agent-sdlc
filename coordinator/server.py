import argparse
import json
import sqlite3
from dataclasses import asdict
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

from coordinator.store import Project, Source, SpecState, StaleRevision, Store

PROTOTYPE = Path(__file__).resolve().parents[1] / "prototype"
SPEC_ROUTE = "/api/spec"


def _project_id(value: str) -> str:
    if str(UUID(value)) != value:
        raise ValueError("Select a valid project.")
    return value


def _text(value, *, limit: int, required: bool = True) -> str:
    if not isinstance(value, str):
        raise ValueError("Expected text.")
    value = value.strip()
    if len(value) > limit or (required and not value):
        raise ValueError(f"Enter text of up to {limit} characters.")
    return value


def _url(value, *, optional: bool = False) -> str:
    value = _text(value, limit=2048, required=not optional)
    if not value and optional:
        return value
    url = urlsplit(value)
    if (
        url.scheme not in {"http", "https"}
        or not url.hostname
        or url.username is not None
    ):
        raise ValueError("Enter an HTTP or HTTPS URL without credentials.")
    return value


def _revision(number, *, optional: bool = False) -> int | None:
    if optional and number is None:
        return None
    if type(number) is not int or number < 1:
        raise ValueError("Select a valid revision.")
    return number


def create_server(path: Path, port: int = 8080) -> ThreadingHTTPServer:
    store = Store(path)

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(PROTOTYPE), **kwargs)

        def _local_host(self) -> bool:
            port = self.server.server_port
            host = self.headers.get("Host")
            return host in {f"127.0.0.1:{port}", f"localhost:{port}"}

        def _json(self, status: HTTPStatus, result: dict) -> None:
            body = json.dumps(result).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _unavailable(self) -> None:
            self._json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "Store unavailable."})

        def do_GET(self):
            if not self._local_host():
                self.send_error(HTTPStatus.FORBIDDEN)
                return
            route = urlsplit(self.path)
            if route.path != SPEC_ROUTE:
                super().do_GET()
                return
            try:
                project = _project_id(parse_qs(route.query)["project"][0])
                self._json(HTTPStatus.OK, asdict(store.get_spec(project)))
            except (KeyError, ValueError):
                self._json(HTTPStatus.BAD_REQUEST, {"error": "Select a valid project."})
            except sqlite3.Error:
                self._unavailable()

        def do_POST(self):
            if not self._local_host():
                self.send_error(HTTPStatus.FORBIDDEN)
                return
            if self.path != SPEC_ROUTE:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            try:
                state = self._write_spec()
                self._json(HTTPStatus.OK, asdict(state))
            except StaleRevision as error:
                self._json(HTTPStatus.CONFLICT, {"error": str(error)})
            except (AttributeError, KeyError, TypeError, ValueError) as error:
                self._json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
            except sqlite3.Error:
                self._unavailable()

        def _write_spec(self) -> SpecState:
            size = int(self.headers.get("Content-Length", "0"))
            content_type = self.headers.get_content_type()
            if content_type != "application/json" or not 0 < size <= 131_072:
                raise ValueError("Send a spec as JSON up to 128 KiB.")
            body = json.loads(self.rfile.read(size))
            if body["action"] == "approve":
                return store.approve_spec(
                    _project_id(body["project"]),
                    _revision(body["revision"]),
                    _text(body["rationale"], limit=4_000),
                )
            if body["action"] != "save":
                raise ValueError("Choose save or approve.")
            project = body["project"]
            return store.save_spec(
                Project(
                    _project_id(project["id"]),
                    _text(project["name"], limit=120),
                    _url(project["repository"], optional=True),
                ),
                _revision(body["revision"], optional=True),
                _text(body["journey"], limit=20_000, required=False),
                _text(body["criteria"], limit=20_000, required=False),
                tuple(
                    Source(_text(source["title"], limit=120), _url(source["url"]))
                    for source in body["sources"]
                ),
            )

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main():
    parser = argparse.ArgumentParser(description="Run the local Agent SDLC prototype.")
    parser.add_argument("--db", type=Path, default=Path("agent-sdlc.sqlite3"))
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()
    with create_server(args.db, args.port) as server:
        print(f"Open http://127.0.0.1:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
