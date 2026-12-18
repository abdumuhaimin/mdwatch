"""Tiny Prometheus-format /metrics endpoint using only the standard library."""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, HTTPServer


class Metrics:
    def __init__(self, port: int) -> None:
        self.port = port
        self.ticks_total = 0
        self.symbols_tracked = 0
        self.symbols_stale = 0
        self.last_tick_ts = 0.0
        self.alerts_total: dict[str, int] = {}

    def render(self) -> str:
        lines = [
            "# TYPE mdwatch_ticks_total counter",
            f"mdwatch_ticks_total {self.ticks_total}",
            "# TYPE mdwatch_symbols_tracked gauge",
            f"mdwatch_symbols_tracked {self.symbols_tracked}",
            "# TYPE mdwatch_symbols_stale gauge",
            f"mdwatch_symbols_stale {self.symbols_stale}",
            "# TYPE mdwatch_last_tick_timestamp_seconds gauge",
            f"mdwatch_last_tick_timestamp_seconds {self.last_tick_ts}",
            "# TYPE mdwatch_alerts_total counter",
        ]
        for kind, n in self.alerts_total.items():
            lines.append(f'mdwatch_alerts_total{{kind="{kind}"}} {n}')
        return "\n".join(lines) + "\n"

    def start(self) -> None:
        metrics = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                if self.path not in ("/metrics", "/health"):
                    self.send_response(404)
                    self.end_headers()
                    return
                body = (metrics.render() if self.path == "/metrics" else "ok\n").encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; version=0.0.4")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args):  # keep HTTP noise out of the journal
                pass

        server = HTTPServer(("0.0.0.0", self.port), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
