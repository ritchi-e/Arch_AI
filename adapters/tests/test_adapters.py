import asyncio
import http.server
import threading

import pytest

from adapters.base import AdapterError, find_inline_secrets, resolve_secret_refs
from adapters.docker import build_run_command, image_allowed
from adapters.hybrid import derive_architecture, run_hybrid
from engine.core.simulator import Simulation
from engine.graph.models import Architecture, SimulationConfig


class _H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *a):
        pass


@pytest.fixture()
def http_server():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _H)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}/"
    srv.shutdown()


def test_hybrid_measure_then_simulate(http_server):
    arch = Architecture(nodes=[
        {"id": "c", "type": "client"},
        {"id": "svc", "type": "app_server", "execution_mode": "real", "adapter": {"kind": "http", "url": http_server}},
    ], edges=[{"id": "e", "source": "c", "target": "svc"}])
    with pytest.raises(AdapterError):
        asyncio.run(run_hybrid(arch, approved=False))
    out = asyncio.run(run_hybrid(arch, approved=True, n_requests=20, concurrency=2))
    m = out["measurements"]["svc"]
    assert m["requests"] == 20 and m["errors"] == 0 and m["provenance"] == "measured"
    derived = out["derived_architecture"]
    node = derived.node("svc")
    assert node.metadata["provenance"] == "measured-derived"
    assert node.config["service_time_ms"]["type"] == "empirical"
    r = Simulation(derived, SimulationConfig(duration_s=10, workloads=[{"id": "w", "pattern": {"rps": 50}}])).run()
    assert r["components"]["svc"]["provenance"] == "measured-derived"


def test_secrets_never_inline(monkeypatch):
    assert find_inline_secrets({"api_key": "sk-123", "headers": {"Authorization": "x"}}) == ["api_key",
                                                                                           "headers.Authorization"]
    assert find_inline_secrets({"api_key_env": "MY_KEY"}) == []
    monkeypatch.setenv("MY_KEY", "secret")
    assert resolve_secret_refs({"api_key_env": "MY_KEY"}) == {"api_key": "secret"}
    with pytest.raises(AdapterError):
        resolve_secret_refs({"api_key_env": "MISSING_VAR_XYZ"})


def test_docker_isolation_flags():
    cmd = build_run_command("n", "nginx:1.27", {"cpus": 0.5, "memory": "256m"})
    for flag in ("--cpus", "--memory", "--pids-limit", "--cap-drop", "--read-only", "no-new-privileges"):
        assert flag in cmd
    assert any(a.startswith("127.0.0.1:") for a in cmd)
    assert image_allowed("nginx:1.27") and not image_allowed("evil/miner")
