"""vLLM (OpenAI-compatible) adapter: streams completions to measure TTFT, TPOT and tokens."""
from __future__ import annotations

import json
import time
from typing import Any

import httpx

from adapters.base import ExecutionAdapter, Measurement, register_adapter


@register_adapter
class VLLMAdapter(ExecutionAdapter):
    kind = "vllm"

    async def deploy(self, component: dict[str, Any], config: dict[str, Any]) -> None:
        await super().deploy(component, config)
        headers = {}
        if self.settings.get("api_key"):
            headers["Authorization"] = f"Bearer {self.settings['api_key']}"
        self.client = httpx.AsyncClient(base_url=self.settings["base_url"].rstrip("/"), timeout=self.timeout_s,
                                        headers=headers)

    async def execute(self, request: dict[str, Any], context: dict[str, Any]) -> Measurement:
        s = self.settings
        in_tokens = int(request.get("input_tokens", 256))
        max_tokens = int(request.get("output_tokens", 128))
        prompt = s.get("prompt") or ("hello " * in_tokens)
        body = {"model": s["model"], "prompt": prompt, "max_tokens": max_tokens, "stream": True,
                "temperature": 0, "ignore_eos": True, "stream_options": {"include_usage": True}}
        t0 = time.perf_counter()
        ttft = None
        tokens = 0
        usage = {}
        try:
            async with self.client.stream("POST", "/v1/completions", json=body) as r:
                if r.status_code >= 400:
                    return Measurement(False, time.perf_counter() - t0, error=f"HTTP {r.status_code}")
                async for line in r.aiter_lines():
                    if not line.startswith("data: ") or line == "data: [DONE]":
                        continue
                    chunk = json.loads(line[6:])
                    if chunk.get("usage"):
                        usage = chunk["usage"]
                    if chunk.get("choices") and chunk["choices"][0].get("text"):
                        tokens += 1
                        if ttft is None:
                            ttft = time.perf_counter() - t0
            lat = time.perf_counter() - t0
            out = usage.get("completion_tokens", tokens)
            return Measurement(True, lat, ttft_s=ttft, output_tokens=out, input_tokens=usage.get("prompt_tokens"),
                               extra={"tpot_s": (lat - (ttft or 0)) / max(1, out - 1)})
        except httpx.HTTPError as e:
            return Measurement(False, time.perf_counter() - t0, error=type(e).__name__)

    async def health_check(self) -> bool:
        try:
            return (await self.client.get("/health")).status_code < 400
        except httpx.HTTPError:
            return False

    async def shutdown(self) -> None:
        await self.client.aclose()
