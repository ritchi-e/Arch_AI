"""HTTP service adapter: measures real request latency against an HTTP endpoint."""
from __future__ import annotations

import time
from typing import Any

import httpx

from adapters.base import ExecutionAdapter, Measurement, register_adapter
from engine.metrics.otlp import traceparent


@register_adapter
class HTTPAdapter(ExecutionAdapter):
    kind = "http"

    async def deploy(self, component: dict[str, Any], config: dict[str, Any]) -> None:
        await super().deploy(component, config)
        self.client = httpx.AsyncClient(timeout=self.timeout_s, headers=self.settings.get("headers", {}))

    async def execute(self, request: dict[str, Any], context: dict[str, Any]) -> Measurement:
        s = self.settings
        # W3C trace context: the service's own OpenTelemetry traces join ArchSim's trace id
        tp = traceparent()
        t0 = time.perf_counter()
        try:
            r = await self.client.request(s.get("method", "GET"), s["url"], json=s.get("body"),
                                          headers={"traceparent": tp})
            ok = r.status_code < 400 or r.status_code in s.get("ok_statuses", [])
            return Measurement(ok, time.perf_counter() - t0, error=None if ok else f"HTTP {r.status_code}",
                               extra={"status": r.status_code, "bytes": len(r.content), "trace_id": tp.split("-")[1]})
        except httpx.HTTPError as e:
            return Measurement(False, time.perf_counter() - t0, error=type(e).__name__)

    async def health_check(self) -> bool:
        url = self.settings.get("health_url")
        if not url:
            return True
        try:
            return (await self.client.get(url)).status_code < 400
        except httpx.HTTPError:
            return False

    async def shutdown(self) -> None:
        await self.client.aclose()
