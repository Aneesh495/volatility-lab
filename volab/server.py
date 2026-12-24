"""Local-only HTTP workbench with bounded JSON requests and immutable paper inputs."""

from dataclasses import asdict
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from threading import BoundedSemaphore
from urllib.parse import parse_qs, urlsplit

from .io import canonical, read_json, strict_loads
from .provenance import ROOT
from .sim import SCENARIOS, inspect, order_legs, simulate


ASSETS = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/style.css": ("style.css", "text/css"), "/chart.js": ("chart.js", "text/javascript"),
          "/research_view.js": ("research_view.js", "text/javascript")}


class LabServer(ThreadingHTTPServer):
    request_queue_size = 16
    daemon_threads = True

    def __init__(self, port: int, research: dict | None):
        self.research = research
        self.slots = BoundedSemaphore(8)
        super().__init__(("127.0.0.1", port), Handler)

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            try:
                request.sendall(b"HTTP/1.1 503 Service Unavailable\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            finally:
                self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.slots.release()


class Handler(BaseHTTPRequestHandler):
    server_version = "VolatilityLab"

    def setup(self):
        self.request.settimeout(8)
        super().setup()

    def respond(self, status: int, data: bytes, content: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def json(self, status: int, value) -> None:
        self.respond(status, canonical(value), "application/json")

    def do_GET(self):
        location = urlsplit(self.path)
        path = location.path
        if path in ASSETS:
            name, mime = ASSETS[path]
            self.respond(HTTPStatus.OK, files("volab").joinpath("web", name).read_bytes(), mime)
            return
        if path == "/api/health":
            self.json(200, {"status": "ok", "profile": "simulation-only"})
        elif path == "/api/scenarios":
            self.json(200, {key: row["title"] for key, row in SCENARIOS.items()})
        elif path == "/api/research":
            self.json(200, self.server.research or {"status": "unavailable"})
        elif path == "/api/chain":
            try:
                key = parse_qs(location.query, max_num_fields=4).get("scenario", ["pm-credit"])[0]
            except ValueError:
                self.json(400, {"error": "Too many query fields"})
                return
            if key not in SCENARIOS:
                self.json(400, {"error": "Unknown simulation scenario"})
                return
            self.json(200, {**inspect(key), "legs": [asdict(leg) for leg in order_legs(key)]})
        else:
            self.json(404, {"error": "Unknown resource"})

    def do_POST(self):
        if self.path != "/api/simulate":
            self.json(404, {"error": "Unknown resource"})
            return
        if self.headers.get_content_type() != "application/json" or self.headers.get("Transfer-Encoding"):
            self.json(415, {"error": "Expected a bounded JSON request"})
            return
        origin = self.headers.get("Origin")
        if origin and origin != f"http://127.0.0.1:{self.server.server_port}":
            self.json(403, {"error": "Use the local workbench origin"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 1 <= length <= 8192:
                self.json(413, {"error": "Request size outside accepted bounds"})
                return
            body = strict_loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError("Simulation expects a JSON object")
            self.json(200, simulate(**body))
        except (ValueError, TypeError, KeyError, RecursionError) as error:
            self.json(422, {"error": str(error)})
        except TimeoutError:
            self.json(408, {"error": "Request read timed out"})


def serve(port: int, research_path: Path | None = None) -> None:
    report = read_json(research_path, 5_000_000) if research_path else None
    if report is not None:
        for key, filename in (("surface_calibration", "calibration-pilot.json"),
                              ("reference_audit", "reference-pilot.json")):
            path = ROOT / "docs" / "evidence" / filename
            if path.is_file():
                study = read_json(path, 1_000_000)
                if study.get("archive_sha256") == report.get("input_sha256"):
                    report[key] = study
    with LabServer(port, report) as server:
        print(f"Volatility Lab at http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
