import os
import time

os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(os.path.dirname(__file__), "test_api.db")
os.environ["ARCHSIM_WORKER_MODE"] = "thread"
os.environ["ARCHSIM_ASSISTANT_OFFLINE"] = "1"
if os.path.exists(os.environ["DATABASE_URL"][10:]):
    os.remove(os.environ["DATABASE_URL"][10:])

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def auth(client, email="eng@example.com"):
    r = client.post("/api/v1/auth/register", json={"email": email, "password": "correct-horse-battery"})
    if r.status_code == 409:
        r = client.post("/api/v1/auth/login", json={"email": email, "password": "correct-horse-battery"})
    return {"Authorization": f"Bearer {r.json()['token']}"}


def wait(client, h, sid, timeout=120):
    t0 = time.time()
    while time.time() - t0 < timeout:
        s = client.get(f"/api/v1/simulations/{sid}", headers=h).json()
        if s["status"] in ("completed", "failed", "cancelled"):
            return s
        time.sleep(0.2)
    raise AssertionError("simulation did not finish")


def test_full_flow(client):
    h = auth(client)
    assert client.get("/api/v1/projects").status_code == 401
    p = client.post("/api/v1/projects", json={"name": "Demo", "template": "first_experiment"}, headers=h).json()
    aid = p["first_architecture_id"]
    a = client.get(f"/api/v1/architectures/{aid}", headers=h).json()
    assert a["active_version"]["version_number"] == 1
    graph = a["active_version"]["graph"]
    assert graph["metadata"]["simulation"]["workloads"][0]["pattern"]["type"] == "ramp"

    # invalid edge rejected with a useful message
    bad = dict(graph, edges=graph["edges"] + [{"id": "x", "source": "client", "target": "db", "type": "http"}])
    v = client.post(f"/api/v1/architectures/{aid}/validate", json={"graph": bad}, headers=h).json()
    assert not v["valid"] and "accepts" in v["errors"][0]["message"]

    # save creates a new version
    graph["nodes"][0]["config"]["rps"] = 900
    a2 = client.put(f"/api/v1/architectures/{aid}", json={"graph": graph}, headers=h).json()
    assert a2["active_version"]["version_number"] == 2

    cfg = {"duration_s": 30, "warmup_s": 3, "seed": 5,
           "workloads": [{"id": "w", "entry_node": "client", "pattern": {"type": "constant", "rps": 1500}}]}
    sim = client.post("/api/v1/simulations", json={"architecture_id": aid, "config": cfg}, headers=h)
    assert sim.status_code == 202, sim.text
    s = wait(client, h, sim.json()["id"])
    assert s["status"] == "completed", s
    sid = s["id"]
    res = client.get(f"/api/v1/simulations/{sid}/results", headers=h).json()
    assert res["summary"]["latency_ms"]["p99"] > 0 and res["bottlenecks"]
    assert res["costs"]["hourly_cost"] > 0
    m = client.get(f"/api/v1/simulations/{sid}/metrics?component_id=db&metric=util", headers=h).json()
    assert len(m["series"]["util"]) == len(m["t"])
    assert client.get(f"/api/v1/simulations/{sid}/events", headers=h).status_code == 200
    assert "# Engineering report" in client.get(f"/api/v1/simulations/{sid}/report", headers=h).text

    # assistant: explain with evidence, then apply a recommendation as a new version
    conv = client.post("/api/v1/assistant/conversations", json={"project_id": p["id"], "simulation_id": sid},
                       headers=h).json()
    msg = client.post(f"/api/v1/assistant/conversations/{conv['id']}/messages",
                      json={"content": "Why is my p99 latency so high?"}, headers=h).json()
    assert "Observed" in msg["message"]["content"] and "bottleneck" in msg["message"]["content"].lower()
    an = client.post(f"/api/v1/assistant/analyse/{sid}", headers=h).json()
    rec = next(r for r in an["recommendations"] if r["type"] == "scale_out")
    ap = client.post(f"/api/v1/assistant/recommendations/{rec['recommendation_id']}/apply", headers=h).json()
    assert ap["version_number"] == 3

    # validate the recommendation with the same seed and workload, then compare
    sim2 = client.post("/api/v1/simulations", json={"architecture_id": aid, "config": cfg}, headers=h).json()
    s2 = wait(client, h, sim2["id"])
    cmp = client.get(f"/api/v1/simulations/compare?a={sid}&b={s2['id']}", headers=h).json()
    assert cmp["latency_ms"]["p99"]["delta"] < 0 and cmp["same_seed"]

    # other users cannot see the project
    h2 = auth(client, "other@example.com")
    assert client.get(f"/api/v1/simulations/{sid}", headers=h2).status_code == 404


def test_websocket_progress(client):
    h = auth(client)
    p = client.post("/api/v1/projects", json={"name": "WS", "template": "first_experiment"}, headers=h).json()
    token = h["Authorization"].split()[1]
    sim = client.post("/api/v1/simulations", json={"architecture_id": p["first_architecture_id"], "config": {
        "duration_s": 60, "workloads": [{"id": "w", "pattern": {"rps": 500}}]}}, headers=h).json()
    types = set()
    with client.websocket_connect(f"/ws/simulations/{sim['id']}?token={token}") as ws:
        while True:
            msg = ws.receive_json()
            types.add(msg["type"])
            if msg["type"] in ("simulation.completed", "simulation.error"):
                break
    assert "simulation.completed" in types
    if "simulation.progress" in types:  # the socket may attach after a fast run has finished
        assert {"component.metrics", "request.completed"} <= types


def test_catalog_economics_challenges(client):
    h = auth(client)
    cat = client.get("/api/v1/components/catalog").json()
    assert len(cat["components"]) > 130
    assert all(c["group"] for c in cat["components"])
    gpu = client.post("/api/v1/economics/gpu-estimate", json={"target_rps": 10}).json()
    assert gpu["capacity_plan"]["gpus_required"] > 0
    assert client.get("/api/v1/economics/hardware").json()
    est = client.post("/api/v1/economics/estimate", json={"graph": {"nodes": [{"id": "g", "type": "gpu_server"}]},
                                                          "assumptions": {"deployment": "self_hosted"}}, headers=h)
    assert est.json()["energy"]["it_kw"] > 0
    ch = client.get("/api/v1/challenges").json()
    assert {c["id"] for c in ch} >= {"scale-web-tier", "serve-llama-70b"}
    p = client.post("/api/v1/projects", json={"name": "Ch"}, headers=h).json()
    st = client.post("/api/v1/challenges/scale-web-tier/start", json={"project_id": p["id"]}, headers=h).json()
    sim = client.post("/api/v1/simulations", json={"architecture_id": st["architecture_id"],
                                                   "config": {"duration_s": 20, "warmup_s": 5}}, headers=h).json()
    wait(client, h, sim["id"])
    ev = client.post("/api/v1/challenges/scale-web-tier/evaluate", json={"simulation_id": sim["id"]}, headers=h).json()
    assert ev["workload_matches"] and not ev["passed"]  # unmodified starting point fails


def test_real_execution_requires_approval(client):
    h = auth(client)
    p = client.post("/api/v1/projects", json={"name": "Real"}, headers=h).json()
    a = client.post(f"/api/v1/projects/{p['id']}/architectures", json={"name": "r", "graph": {
        "nodes": [{"id": "c", "type": "client"},
                  {"id": "s", "type": "app_server", "execution_mode": "real",
                   "adapter": {"kind": "http", "url": "http://127.0.0.1:9/", "api_key": "inline"}}],
        "edges": [{"id": "e", "source": "c", "target": "s"}]}}, headers=h).json()
    r = client.post("/api/v1/simulations", json={"architecture_id": a["id"], "execution_mode": "hybrid"}, headers=h)
    assert r.status_code == 400
    r = client.post("/api/v1/simulations", json={"architecture_id": a["id"], "execution_mode": "hybrid",
                                                 "approved_real_execution": True}, headers=h)
    assert r.status_code == 422 and "secret" in r.text


def test_otlp_traces_and_prometheus_metrics(client):
    h = auth(client)
    p = client.post("/api/v1/projects", json={"name": "Otel", "template": "first_experiment"}, headers=h).json()
    sim = client.post("/api/v1/simulations", json={"architecture_id": p["first_architecture_id"], "config": {
        "duration_s": 20, "trace_sample_rate": 0.05, "workloads": [{"id": "w", "pattern": {"rps": 200}}]}},
        headers=h).json()
    for _ in range(200):
        if client.get(f"/api/v1/simulations/{sim['id']}", headers=h).json()["status"] == "completed":
            break
        time.sleep(0.05)
    otlp = client.get(f"/api/v1/simulations/{sim['id']}/traces/otlp", headers=h).json()
    services = {a["value"]["stringValue"] for rs in otlp["resourceSpans"] for a in rs["resource"]["attributes"]
                if a["key"] == "service.name"}
    assert {"workload", "lb", "db"} <= services
    spans = [s for rs in otlp["resourceSpans"] for ss in rs["scopeSpans"] for s in ss["spans"]]
    ids = {s["spanId"] for s in spans}
    assert all(s.get("parentSpanId") in ids for s in spans if "parentSpanId" in s), "every parent must exist"
    assert all(len(s["traceId"]) == 32 and len(s["spanId"]) == 16 for s in spans)
    m = client.get("/metrics").text
    assert 'archsim_simulation_runs{status="completed"}' in m and "archsim_http_requests_total" in m
