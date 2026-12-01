"""Local HTTP API and operator console. Use python -m desk.server."""
from __future__ import annotations

import argparse
import json
import re
from dataclasses import asdict
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .engine import Engine, Message
from .model import LocalChat
from .store import Conflict, Store

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "desk" / "static"
ASSETS = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/style.css": ("style.css", "text/css"), "/mark.svg": ("mark.svg", "image/svg+xml")}


def string_field(body: dict[str, Any], name: str, limit: int) -> str:
    value = body.get(name)
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise ValueError(f"{name.capitalize()} must contain 1–{limit} characters.")
    return value.strip()


def handler_for(engine: Engine, store: Store, report_path: Path, llm_report_path: Path) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def respond(self, status: int, data: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", f"{content_type}; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(data)

        def send_json(self, payload: object, status: int = 200) -> None:
            self.respond(status, json.dumps(payload, ensure_ascii=False).encode(), "application/json")

        def do_GET(self) -> None:
            if self.path in ASSETS:
                filename, content_type = ASSETS[self.path]
                self.respond(200, (STATIC / filename).read_bytes(), content_type)
            elif self.path == "/api/desk":
                self.send_json({"tickets": [ticket.payload() for ticket in store.list_tickets()],
                                "mode": "llm" if engine.selector else "offline"})
            elif self.path == "/api/knowledge":
                self.send_json([asdict(article) for article in engine.articles])
            elif self.path in ("/api/evaluation", "/api/evaluation/llm"):
                report = llm_report_path if self.path.endswith("/llm") else report_path
                self.send_json(json.loads(report.read_text(encoding="utf-8")) if report.is_file() else None)
            elif self.path == "/healthz":
                self.send_json({"status": "ok"})
            else:
                self.send_json({"error": "Page not found."}, 404)

        def read_body(self) -> dict[str, Any]:
            if self.headers.get_content_type() != "application/json":
                raise ValueError("Send an application/json request.")
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 16000:
                raise ValueError("Request exceeds the size limit or is empty.")
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError("Expected a JSON object.")
            return body

        def do_POST(self) -> None:
            origin = self.headers.get("Origin")
            if self.headers.get("Sec-Fetch-Site") == "cross-site" or (
                origin and origin != f"http://{self.headers.get('Host')}"
            ):
                self.send_json({"error": "Cross-origin requests are disabled."}, 403)
                return
            try:
                self.dispatch_post(self.read_body())
            except (ValueError, UnicodeError) as exc:
                self.send_json({"error": str(exc)}, 400)
            except KeyError:
                self.send_json({"error": "Ticket not found."}, 404)
            except Conflict as exc:
                self.send_json({"error": str(exc)}, 409)

        def dispatch_post(self, body: dict[str, Any]) -> None:
            if self.path == "/api/tickets":
                ticket = store.create(string_field(body, "customer", 80), string_field(body, "subject", 120),
                                      string_field(body, "message", 3000))
                self.send_json(ticket.payload(), HTTPStatus.CREATED)
                return
            if self.path == "/api/reset":
                if body.get("confirm") is not True:
                    raise ValueError("Confirm the queue reset.")
                self.send_json([ticket.payload() for ticket in store.reset()])
                return
            match = re.fullmatch(r"/api/tickets/(SD-[0-9]+)/(?P<action>run|reply|review)", self.path)
            if not match:
                self.send_json({"error": "Page not found."}, 404)
                return
            ticket = store.get(match[1])
            revision = body.get("revision")
            if type(revision) is not int or revision != ticket.revision:
                raise Conflict("The ticket changed. Refresh it and try again.")
            if match["action"] == "reply":
                question = ticket.result.get("question") if ticket.result else None
                if not isinstance(question, str):
                    raise Conflict("There is no pending clarification on this ticket.")
                history = (*ticket.history, Message("desk", question),
                           Message("customer", string_field(body, "message", 1500)))
                updated = store.update(ticket, None, history)
            elif match["action"] == "review":
                if not ticket.result or ticket.result.get("route") != "draft":
                    raise Conflict("Run triage and open a draft before saving a review.")
                reviewed = string_field(body, "message", 3000)
                updated = store.update(ticket, {**ticket.result, "reviewed_reply": reviewed}, ticket.history)
            else:
                if ticket.result and ticket.result.get("reviewed_reply"):
                    raise Conflict("This reply has been reviewed and saved. Use Edit reply to update it.")
                result = engine.run(ticket.history, ticket.subject)
                updated = store.update(ticket, result.payload(), ticket.history)
            self.send_json(updated.payload())

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--host", choices=("127.0.0.1", "0.0.0.0"), default="127.0.0.1")
    parser.add_argument("--db", type=Path, default=ROOT / "var" / "desk.sqlite3")
    parser.add_argument("--engine", choices=("offline", "llm"), default="offline")
    parser.add_argument("--report", type=Path, default=ROOT / "docs" / "offline-report.json")
    parser.add_argument("--llm-report", type=Path, default=ROOT / "docs" / "llm-report.json")
    args = parser.parse_args()
    try:
        engine = Engine(selector=LocalChat.from_env() if args.engine == "llm" else None)
    except ValueError as exc:
        parser.error(str(exc))
    with ThreadingHTTPServer((args.host, args.port), handler_for(engine, Store(args.db), args.report, args.llm_report)) as server:
        print(f"Relay Desk • {args.engine} • http://{args.host}:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
