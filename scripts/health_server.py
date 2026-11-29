"""HTTP healthcheck endpoint для внешнего монитора.

Отдаёт 200, если все heartbeat-файлы свежие, иначе 503.
Запуск: python scripts/health_server.py --port 8080
"""
from __future__ import annotations

import argparse
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.health import heartbeat_status  # noqa: E402


class HealthHandler(BaseHTTPRequestHandler):
    max_age_seconds = 600

    def do_GET(self) -> None:  # noqa: N802
        if self.path not in ("/", "/healthz", "/health"):
            self.send_response(404)
            self.end_headers()
            return
        status = heartbeat_status(
            ROOT / "state", max_age_seconds=self.max_age_seconds
        )
        body = json.dumps(
            status, ensure_ascii=False, indent=2
        ).encode("utf-8")
        self.send_response(200 if status["ok"] else 503)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, _format: str, *args: object) -> None:
        return


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--max-age", type=int, default=600)
    args = parser.parse_args()

    HealthHandler.max_age_seconds = args.max_age
    server = ThreadingHTTPServer(
        (args.host, args.port), HealthHandler
    )
    print(f"Healthcheck: http://{args.host}:{args.port}/healthz")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
