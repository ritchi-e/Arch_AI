"""End-to-end smoke test against a running ArchSim AI deployment.

    python scripts/smoke_test.py                      # http://localhost:8000
    python scripts/smoke_test.py https://staging.example.test

Creates a throwaway account and project, runs a simulation through the worker pool while
following its WebSocket stream, then checks results, recommendations, economics, the
assistant, challenges, the catalogue and the bundled web app. Exits non-zero on failure.
"""
from __future__ import annotations

import asyncio
import json
import secrets
import sys
import time

import httpx
import websockets

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000").rstrip("/")
API = f"{BASE}/api/v1"


def step(name: str) -> None:
    print(f"  ✓ {name}")


def check(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


async def follow(sim_id: str, token: str) -> list[dict]:
    url = BASE.replace("http", "ws", 1) + f"/ws/simulations/{sim_id}?token={token}"
    msgs: list[dict] = []
    async with websockets.connect(url, open_timeout=10) as ws:
        while True:
            m = json.loads(await asyncio.wait_for(ws.recv(), timeout=120))
            msgs.append(m)
            if m.get("type") in ("simulation.completed", "simulation.error", "simulation.cancelled"):
                return msgs


def main() -> int:
    t0 = time.time()
    print(f"ArchSim AI smoke test → {BASE}")
    c = httpx.Client(timeout=30)

    h = c.get(f"{API}/health").json()
    check(h["status"] == "ok", f"health: {h}")
    step(f"health: engine {h['engine_version']}, workers={h['worker_mode']}, assistant={h['assistant']}")

    r = c.get(BASE + "/")
    check(r.status_code == 200 and "<div id=\"root\"" in r.text, "web app not served at /")
    step("web app served")

    email = f"smoke-{secrets.token_hex(4)}@archsim.localhost"
    reg = c.post(f"{API}/auth/register", json={"email": email, "password": secrets.token_urlsafe(18),
                                                 "name": "Smoke Test"})
    check(reg.status_code == 201, f"register: {reg.status_code} {reg.text[:200]}")
    token = reg.json()["token"]
    c.headers["Authorization"] = f"Bearer {token}"
    step("account registered")

    cat = c.get(f"{API}/components/catalog").json()["components"]
    check(len(cat) >= 130, f"catalogue has {len(cat)} types")
    gpus = c.get(f"{API}/economics/hardware").json()
    check(len(gpus) > 0, "hardware catalogue empty")
    step(f"catalogue: {len(cat)} component types, {len(gpus)} hardware entries")

    p = c.post(f"{API}/projects", json={"name": "Smoke test", "template": "first_experiment"}).json()
    arch = c.get(f"{API}/projects/{p['id']}/architectures").json()[0]
    v = c.post(f"{API}/architectures/{arch['id']}/validate").json()
    check(v.get("valid", not v.get("errors")), f"template invalid: {v}")
    step("project created from template and validated")

    sim = c.post(f"{API}/simulations", json={"architecture_id": arch["id"], "name": "smoke",
                                             "config": {"duration_s": 60, "warmup_s": 5, "seed": 7,
                                                        "workloads": [{"id": "ramp", "pattern": {
                                                            "type": "ramp", "rps": 200, "peak_rps": 1600}}]}})
    check(sim.status_code == 202, f"submit: {sim.status_code} {sim.text[:200]}")
    sid = sim.json()["id"]
    msgs = asyncio.run(follow(sid, token))
    progress = [m for m in msgs if m.get("type") == "simulation.progress"]
    check(msgs[-1]["type"] == "simulation.completed", f"run ended with {msgs[-1]}")
    check(len(progress) > 5, f"only {len(progress)} progress messages")
    kinds = {m.get("type") for m in msgs}
    check({"simulation.started", "component.metrics", "request.completed"} <= kinds, f"event types: {sorted(kinds)}")
    done = sum(m.get("completed", 0) for m in msgs if m.get("type") == "request.completed")
    step(f"simulation ran in a worker; {len(progress)} progress messages, {done:,} completions streamed "
         f"as request.completed")

    res = c.get(f"{API}/simulations/{sid}/results").json()
    s = res["summary"]
    check(s["completed"] > 10_000, f"completed={s['completed']}")
    bn = [b["component_id"] for b in res["bottlenecks"]]
    check(any(b.startswith("app") for b in bn), f"expected app-tier bottleneck, got {bn}")
    step(f"results: {s['throughput_rps']:.0f} req/s, p99 {s['latency_ms']['p99']:.0f} ms, bottlenecks {bn[:3]}")

    metrics = c.get(f"{API}/simulations/{sid}/metrics").json()
    check(bool(metrics), "no persisted metrics")
    recs = c.get(f"{API}/simulations/{sid}/recommendations").json()
    check(len(recs) > 0, "no recommendations")
    step(f"persisted metrics and {len(recs)} recommendations")

    cost = c.post(f"{API}/economics/estimate", json={"simulation_id": sid}).json()
    check(cost.get("hourly_cost", 0) > 0 and cost.get("lines"), f"cost: {list(cost)[:8]}")
    step(f"economics: ${cost['hourly_cost']:.2f}/h, ${cost['monthly_cost']:,.0f}/month (estimate)")

    an = c.post(f"{API}/assistant/analyse/{sid}")
    check(an.status_code == 200, f"assistant: {an.status_code} {an.text[:200]}")
    step("assistant analysis")

    ch = c.get(f"{API}/challenges").json()
    check(len(ch) >= 6, f"{len(ch)} challenges")
    step(f"{len(ch)} challenges available")

    report = c.get(f"{API}/simulations/{sid}/report")
    check(report.status_code == 200 and report.text.startswith("#"), "report")
    step("Markdown report")

    print(f"PASS in {time.time() - t0:.1f}s")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except AssertionError as e:
        print(f"  ✗ {e}\nFAIL")
        sys.exit(1)
