"""Ray Serve adapter: measures latency of an existing Ray Serve HTTP deployment and,
when ``dashboard_url`` is set, collects replica/application status from the Ray dashboard.

ArchSim never submits arbitrary code to a Ray cluster: it only sends requests to an
endpoint the user already deployed. Auth tokens are referenced via ``api_key_env``.
"""
from __future__ import annotations

import time
from typing import Any

import httpx

from adapters.base import ExecutionAdapter, Measurement, register_adapter


@register_adapter
class RayServeAdapter(ExecutionAdapter):
    kind = "ray"

    async def deploy(self, component: dict[str, Any], config: dict[str, Any]) -> None:
        await super().deploy(component, config)
        headers = {}
        if self.settings.get("api_key"):
            headers["Authorization"] = f"Bearer {self.settings['api_key']}"
        self.base = self.settings["base_url"].rstrip("/")
        self.route = self.settings.get("route", "/")
        self.client = httpx.AsyncClient(timeout=self.timeout_s, headers=headers)

    async def execute(self, request: dict[str, Any], context: dict[str, Any]) -> Measurement:
        body = self.settings.get("payload")
        method = self.settings.get("method", "POST" if body is not None else "GET")
        t0 = time.perf_counter()
        try:
            r = await self.client.request(method, self.base + self.route, json=body)
            ok = r.status_code < 400
            return Measurement(ok, time.perf_counter() - t0, error=None if ok else f"HTTP {r.status_code}")
        except httpx.HTTPError as e:
            return Measurement(False, time.perf_counter() - t0, error=type(e).__name__)

    async def health_check(self) -> bool:
        try:
            r = await self.client.get(self.base + self.settings.get("health_path", "/-/healthz"))
            return r.status_code < 400
        except httpx.HTTPError:
            return False

    async def collect_metrics(self) -> dict[str, Any]:
        dash = self.settings.get("dashboard_url")
        if not dash:
            return {}
        try:
            r = await self.client.get(dash.rstrip("/") + "/api/serve/applications/")
            data = r.json()
        except (httpx.HTTPError, ValueError):
            return {}
        apps = {}
        for name, app in (data.get("applications") or {}).items():
            deps = app.get("deployments") or {}
            apps[name] = {"status": app.get("status"),
                          "replicas": {d: len(v.get("replicas") or []) for d, v in deps.items()}}
        return {"applications": apps}

    async def shutdown(self) -> None:
        await self.client.aclose()
