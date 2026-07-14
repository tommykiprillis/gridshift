"""A tiny HTTP server exposing Prometheus metrics for GridShift.

``gridshift serve`` runs this: it periodically re-evaluates the gate against the
selected provider, updates the metrics, and serves them at ``/metrics`` for
Prometheus to scrape. ``/healthz`` and ``/`` return a small status payload.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from . import metrics as m
from .gating import GateConfig, evaluate
from .models import Decision


class GateState:
    """Thread-safe holder for the latest decision, refreshed in the background."""

    def __init__(self, provider, config: GateConfig, deploy_energy_kwh: float = 0.5) -> None:
        self._provider = provider
        self._config = config
        self._deploy_energy_kwh = deploy_energy_kwh
        self._lock = threading.Lock()
        self._latest: Decision | None = None

    @property
    def latest(self) -> Decision | None:
        with self._lock:
            return self._latest

    def refresh(self) -> Decision:
        """Re-evaluate the gate and update metrics + cached decision."""
        current = self._provider.get_current()
        forecast = self._provider.get_forecast(24)
        from .gating import decide

        decision = decide(
            current, forecast, self._config,
            provider_name=getattr(self._provider, "name", "unknown"),
        )
        m.record_forecast(forecast)
        m.record_decision(decision, deploy_energy_kwh=self._deploy_energy_kwh)
        with self._lock:
            self._latest = decision
        return decision


def _make_handler(state: GateState):
    class MetricsHandler(BaseHTTPRequestHandler):
        # Quieter logging; one line per request is plenty for a demo.
        def log_message(self, fmt: str, *args) -> None:  # noqa: A003
            return

        def _send(self, code: int, body: bytes, content_type: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0].rstrip("/") or "/"
            if path == "/metrics":
                body = generate_latest(m.REGISTRY)
                self._send(200, body, CONTENT_TYPE_LATEST)
            elif path in ("/", "/healthz"):
                latest = state.latest
                payload = {
                    "service": "gridshift",
                    "status": "ok",
                    "decision": latest.action.value if latest else None,
                    "region": latest.region if latest else None,
                    "current_intensity": latest.current_intensity if latest else None,
                }
                self._send(
                    200,
                    json.dumps(payload).encode(),
                    "application/json",
                )
            else:
                self._send(404, b'{"error":"not found"}', "application/json")

    return MetricsHandler


def _background_refresh(state: GateState, interval: float, stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            state.refresh()
        except Exception as exc:  # pragma: no cover - keep the server alive
            print(f"[gridshift] refresh error: {exc}")
        stop.wait(interval)


def serve(
    provider,
    config: GateConfig,
    host: str = "0.0.0.0",
    port: int = 7860,
    interval: float = 60.0,
    deploy_energy_kwh: float = 0.5,
) -> None:
    """Run the metrics server until interrupted (blocking)."""
    state = GateState(provider, config, deploy_energy_kwh=deploy_energy_kwh)
    # Prime metrics once so the first scrape has data.
    try:
        state.refresh()
    except Exception as exc:  # pragma: no cover
        print(f"[gridshift] initial refresh failed: {exc}")

    stop = threading.Event()
    refresher = threading.Thread(
        target=_background_refresh, args=(state, interval, stop), daemon=True
    )
    refresher.start()

    httpd = ThreadingHTTPServer((host, port), _make_handler(state))
    print(
        f"[gridshift] serving metrics on http://{host}:{port}/metrics "
        f"(provider={getattr(provider, 'name', '?')}, region={provider.region}, "
        f"refresh={interval:.0f}s)"
    )
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:  # pragma: no cover
        pass
    finally:
        stop.set()
        httpd.server_close()
