"""LangGraph adapter: runs a real agent workflow via the LangGraph server API
(``POST /runs/wait``) and measures end-to-end latency and token usage when reported."""
from __future__ import annotations

import time
from typing import Any

import httpx

from adapters.base import ExecutionAdapter, Measurement, register_adapter


@register_adapter
class LangGraphAdapter(ExecutionAdapter):
    kind = "langgraph"

    async def deploy(self, component: dict[str, Any], config: dict[str, Any]) -> None:
        await super().deploy(component, config)
        headers = {}
        if self.settings.get("api_key"):
            headers["x-api-key"] = self.settings["api_key"]
        self.client = httpx.AsyncClient(base_url=self.settings["url"].rstrip("/"), timeout=self.timeout_s,
                                        headers=headers)

    async def execute(self, request: dict[str, Any], context: dict[str, Any]) -> Measurement:
        s = self.settings
        body = {"assistant_id": s.get("assistant_id", "agent"),
                "input": s.get("input", {"messages": [{"role": "user", "content": s.get("prompt", "ping")}]})}
        t0 = time.perf_counter()
        try:
            r = await self.client.post("/runs/wait", json=body)
            lat = time.perf_counter() - t0
            if r.status_code >= 400:
                return Measurement(False, lat, error=f"HTTP {r.status_code}")
            data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
            usage = _find_usage(data)
            return Measurement(True, lat, output_tokens=usage.get("output_tokens"),
                               input_tokens=usage.get("input_tokens"))
        except httpx.HTTPError as e:
            return Measurement(False, time.perf_counter() - t0, error=type(e).__name__)

    async def shutdown(self) -> None:
        await self.client.aclose()


def _find_usage(obj: Any) -> dict[str, int]:
    tot = {"input_tokens": 0, "output_tokens": 0}

    def walk(o: Any) -> None:
        if isinstance(o, dict):
            um = o.get("usage_metadata")
            if isinstance(um, dict):
                tot["input_tokens"] += int(um.get("input_tokens", 0))
                tot["output_tokens"] += int(um.get("output_tokens", 0))
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    walk(obj)
    return {k: v for k, v in tot.items() if v}
