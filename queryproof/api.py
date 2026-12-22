"""Local API and demo server. Not intended for public deployment."""
import argparse
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from .isolation import verify_isolated

ROOT = Path(__file__).resolve().parents[1]
MAX_BODY = 100_000

class Handler(BaseHTTPRequestHandler):
    def _send(self, status, body, mime="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status, payload):
        self._send(status, json.dumps(payload, ensure_ascii=False, allow_nan=False).encode())

    def do_GET(self):
        if self.path == "/health":
            return self._json(200, {"status": "ok", "version": "0.2.0"})
        assets = {"/": ("docs/index.html", "text/html; charset=utf-8"),
                  "/demo-data.json": ("docs/demo-data.json", "application/json"),
                  "/experiment-data.json": ("docs/experiment-data.json", "application/json")}
        if self.path in assets:
            name, mime = assets[self.path]
            try:
                return self._send(200, (ROOT / name).read_bytes(), mime)
            except OSError:
                return self._json(404, {"error": "Demo assets missing; run from the source checkout."})
        return self._json(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/v1/verify":
            return self._json(404, {"error": "not found"})
        if self.headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/json":
            return self._json(415, {"error": "application/json required"})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= MAX_BODY:
                return self._json(413, {"error": "body must be 1–100,000 bytes"})
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise ValueError("object required")
            if not all(isinstance(data.get(key), str) for key in ("candidate", "reference")):
                raise ValueError("candidate and reference must be strings")
            if data.get("profile", "standard") not in ("standard", "expanded"):
                raise ValueError("profile must be standard or expanded")
            if any(key in data and type(data[key]) is not bool for key in ("ordered", "match_columns")):
                raise ValueError("ordered and match_columns must be booleans")
        except (ValueError, UnicodeError, RecursionError) as exc:
            return self._json(400, {"error": str(exc)[:200]})
        self._json(200, verify_isolated(data["candidate"], data["reference"],
            ordered=data.get("ordered", False), match_columns=data.get("match_columns", False), profile=data.get("profile", "standard")))

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()
    server = HTTPServer(("127.0.0.1", args.port), Handler)
    print(f"QueryProof local lab: http://127.0.0.1:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()

if __name__ == "__main__":
    main()
