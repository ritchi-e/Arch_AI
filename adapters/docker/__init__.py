"""Docker adapter: runs an approved container image with strict isolation and measures
HTTP latency against it.

Isolation: --cpus/--memory/--pids-limit, read-only root fs, all capabilities dropped,
no-new-privileges, port published on 127.0.0.1 only, and an image allow-list
(``ARCHSIM_ALLOWED_IMAGES``, comma-separated prefixes).
"""
from __future__ import annotations

import asyncio
import os
import shlex
import time
from typing import Any

import httpx

from adapters.base import AdapterError, ExecutionAdapter, Measurement, register_adapter

DEFAULT_ALLOWED = "nginx:,redis:,postgres:,hashicorp/http-echo,ealen/echo-server,vllm/vllm-openai"


def image_allowed(image: str) -> bool:
    allowed = [p.strip() for p in os.environ.get("ARCHSIM_ALLOWED_IMAGES", DEFAULT_ALLOWED).split(",") if p.strip()]
    return any(image.startswith(p) for p in allowed)


def build_run_command(name: str, image: str, settings: dict[str, Any]) -> list[str]:
    cpus = str(settings.get("cpus", 1))
    mem = str(settings.get("memory", "512m"))
    port = int(settings.get("container_port", 80))
    host_port = int(settings.get("host_port", 0))
    cmd = ["docker", "run", "-d", "--rm", "--name", name, "--cpus", cpus, "--memory", mem,
           "--pids-limit", str(settings.get("pids_limit", 256)), "--cap-drop", "ALL",
           "--security-opt", "no-new-privileges", "-p", f"127.0.0.1:{host_port or ''}:{port}".replace("::", ":"),
           "--label", "archsim=1"]
    if settings.get("read_only", True):
        cmd += ["--read-only", "--tmpfs", "/tmp", "--tmpfs", "/var/cache/nginx", "--tmpfs", "/var/run"]
    for k, v in (settings.get("env") or {}).items():
        cmd += ["-e", f"{k}={v}"]
    cmd.append(image)
    if settings.get("args"):
        cmd += [str(a) for a in settings["args"]]
    return cmd


async def _run(*args: str) -> str:
    p = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    out, err = await p.communicate()
    if p.returncode:
        raise AdapterError(f"{shlex.join(args[:3])} failed: {err.decode().strip()[:300]}")
    return out.decode().strip()


@register_adapter
class DockerAdapter(ExecutionAdapter):
    kind = "docker"

    async def deploy(self, component: dict[str, Any], config: dict[str, Any]) -> None:
        await super().deploy(component, config)
        image = self.settings["image"]
        if not image_allowed(image):
            raise AdapterError(f"image {image!r} is not in the allow-list (ARCHSIM_ALLOWED_IMAGES)")
        self.name = f"archsim-{self.component_id}-{int(time.time())}"[:60]
        await _run(*build_run_command(self.name, image, self.settings))
        port_line = await _run("docker", "port", self.name, str(int(self.settings.get("container_port", 80))))
        host_port = port_line.splitlines()[0].rsplit(":", 1)[1]
        self.url = f"http://127.0.0.1:{host_port}{self.settings.get('path', '/')}"
        self.client = httpx.AsyncClient(timeout=self.timeout_s)
        for _ in range(int(self.settings.get("startup_timeout_s", 30)) * 2):
            if await self.health_check():
                return
            await asyncio.sleep(0.5)
        raise AdapterError("container did not become healthy")

    async def execute(self, request: dict[str, Any], context: dict[str, Any]) -> Measurement:
        t0 = time.perf_counter()
        try:
            r = await self.client.get(self.url)
            return Measurement(r.status_code < 400, time.perf_counter() - t0,
                               error=None if r.status_code < 400 else f"HTTP {r.status_code}")
        except httpx.HTTPError as e:
            return Measurement(False, time.perf_counter() - t0, error=type(e).__name__)

    async def health_check(self) -> bool:
        try:
            return (await self.client.get(self.url)).status_code < 500
        except httpx.HTTPError:
            return False

    async def collect_metrics(self) -> dict[str, Any]:
        out = await _run("docker", "stats", "--no-stream", "--format", "{{json .}}", self.name)
        import json
        return json.loads(out) if out else {}

    async def shutdown(self) -> None:
        try:
            await self.client.aclose()
        finally:
            await _run("docker", "rm", "-f", self.name)
