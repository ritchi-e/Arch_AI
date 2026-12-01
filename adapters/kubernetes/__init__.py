"""Kubernetes adapter: deploys an approved image as a short-lived Deployment + Service in a
dedicated namespace, port-forwards it to 127.0.0.1 and measures HTTP latency.

It can also target an EXISTING Service (``existing_service``) without creating anything.

Isolation and safety:
* image allow-list shared with the Docker adapter (``ARCHSIM_ALLOWED_IMAGES``);
* namespace allow-list (``ARCHSIM_K8S_NAMESPACES``, default ``archsim``); never ``kube-system``;
* CPU/memory requests and limits, runAsNonRoot, read-only root fs, no privilege escalation,
  all capabilities dropped, no service-account token mounted;
* everything created is labelled ``archsim=1`` and deleted on shutdown;
* the kube context comes from the environment (``KUBECONFIG``), never from architecture JSON.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shlex
import time
from typing import Any

import httpx

from adapters.base import AdapterError, ExecutionAdapter, Measurement, register_adapter
from adapters.docker import image_allowed

FORBIDDEN_NAMESPACES = {"kube-system", "kube-public", "kube-node-lease", "default"}


def namespace_allowed(ns: str) -> bool:
    allowed = {p.strip() for p in os.environ.get("ARCHSIM_K8S_NAMESPACES", "archsim").split(",") if p.strip()}
    return ns in allowed and ns not in FORBIDDEN_NAMESPACES


def k8s_name(component_id: str) -> str:
    base = re.sub(r"[^a-z0-9-]", "-", f"archsim-{component_id}".lower()).strip("-")
    return f"{base[:45]}-{int(time.time()) % 100000}"


def build_manifests(name: str, namespace: str, settings: dict[str, Any]) -> list[dict[str, Any]]:
    port = int(settings.get("container_port", 8080))
    labels = {"app": name, "archsim": "1"}
    container = {
        "name": "app",
        "image": settings["image"],
        "ports": [{"containerPort": port}],
        "resources": {
            "requests": {"cpu": str(settings.get("cpu", "250m")), "memory": str(settings.get("memory", "256Mi"))},
            "limits": {"cpu": str(settings.get("cpu", "250m")), "memory": str(settings.get("memory", "256Mi"))},
        },
        "securityContext": {
            "allowPrivilegeEscalation": False,
            "readOnlyRootFilesystem": bool(settings.get("read_only", True)),
            "runAsNonRoot": bool(settings.get("run_as_non_root", True)),
            "capabilities": {"drop": ["ALL"]},
        },
        "env": [{"name": k, "value": str(v)} for k, v in (settings.get("env") or {}).items()],
        "readinessProbe": {"httpGet": {"path": settings.get("health_path", "/"), "port": port},
                           "periodSeconds": 2},
    }
    if settings.get("args"):
        container["args"] = [str(a) for a in settings["args"]]
    deployment = {
        "apiVersion": "apps/v1", "kind": "Deployment",
        "metadata": {"name": name, "namespace": namespace, "labels": labels},
        "spec": {
            "replicas": int(settings.get("replicas", 1)),
            "selector": {"matchLabels": {"app": name}},
            "template": {
                "metadata": {"labels": labels},
                "spec": {"automountServiceAccountToken": False, "containers": [container],
                         "volumes": [], "enableServiceLinks": False},
            },
        },
    }
    service = {
        "apiVersion": "v1", "kind": "Service",
        "metadata": {"name": name, "namespace": namespace, "labels": labels},
        "spec": {"type": "ClusterIP", "selector": {"app": name}, "ports": [{"port": port, "targetPort": port}]},
    }
    return [deployment, service]


async def _kubectl(*args: str, stdin: str | None = None) -> str:
    p = await asyncio.create_subprocess_exec(
        "kubectl", *args, stdin=asyncio.subprocess.PIPE if stdin else None,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    out, err = await p.communicate(stdin.encode() if stdin else None)
    if p.returncode:
        raise AdapterError(f"kubectl {shlex.join(args[:2])} failed: {err.decode().strip()[:300]}")
    return out.decode().strip()


@register_adapter
class KubernetesAdapter(ExecutionAdapter):
    kind = "kubernetes"

    async def deploy(self, component: dict[str, Any], config: dict[str, Any]) -> None:
        await super().deploy(component, config)
        s = self.settings
        self.namespace = s.get("namespace", "archsim")
        if not namespace_allowed(self.namespace):
            raise AdapterError(f"namespace {self.namespace!r} is not allowed (ARCHSIM_K8S_NAMESPACES)")
        self.created = False
        self.pf: asyncio.subprocess.Process | None = None
        if s.get("existing_service"):
            self.name = s["existing_service"]
            port = int(s.get("service_port", 80))
        else:
            if not image_allowed(s["image"]):
                raise AdapterError(f"image {s['image']!r} is not in the allow-list (ARCHSIM_ALLOWED_IMAGES)")
            self.name = k8s_name(self.component_id)
            manifest = {"apiVersion": "v1", "kind": "List", "items": build_manifests(self.name, self.namespace, s)}
            await _kubectl("apply", "-f", "-", stdin=json.dumps(manifest))
            self.created = True
            await _kubectl("rollout", "status", f"deployment/{self.name}", "-n", self.namespace,
                           f"--timeout={int(s.get('startup_timeout_s', 120))}s")
            port = int(s.get("container_port", 8080))
        local = int(s.get("local_port", 0)) or _free_port()
        self.pf = await asyncio.create_subprocess_exec(
            "kubectl", "port-forward", "-n", self.namespace, f"svc/{self.name}", f"{local}:{port}",
            "--address", "127.0.0.1", stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        self.url = f"http://127.0.0.1:{local}{s.get('path', '/')}"
        self.client = httpx.AsyncClient(timeout=self.timeout_s)
        for _ in range(40):
            if await self.health_check():
                return
            await asyncio.sleep(0.5)
        raise AdapterError("service did not become reachable through port-forward")

    async def execute(self, request: dict[str, Any], context: dict[str, Any]) -> Measurement:
        t0 = time.perf_counter()
        try:
            r = await self.client.request(self.settings.get("method", "GET"), self.url)
            ok = r.status_code < 400
            return Measurement(ok, time.perf_counter() - t0, error=None if ok else f"HTTP {r.status_code}")
        except httpx.HTTPError as e:
            return Measurement(False, time.perf_counter() - t0, error=type(e).__name__)

    async def health_check(self) -> bool:
        try:
            return (await self.client.get(self.url)).status_code < 500
        except httpx.HTTPError:
            return False

    async def collect_metrics(self) -> dict[str, Any]:
        try:
            out = await _kubectl("top", "pods", "-n", self.namespace, "-l", f"app={self.name}", "--no-headers")
            return {"pods": [line.split() for line in out.splitlines()]}
        except AdapterError:  # metrics-server not installed
            return {}

    async def shutdown(self) -> None:
        try:
            if getattr(self, "client", None):
                await self.client.aclose()
        finally:
            if self.pf and self.pf.returncode is None:
                self.pf.terminate()
                await self.pf.wait()
            if self.created:
                await _kubectl("delete", "deployment,service", self.name, "-n", self.namespace,
                               "--ignore-not-found", "--wait=false")


def _free_port() -> int:
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
