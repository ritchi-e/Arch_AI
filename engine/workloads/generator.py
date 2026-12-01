"""Workload generation: open-loop (rate patterns, NHPP via thinning), closed-loop
(concurrent users with think time) and recorded-trace replay."""
from __future__ import annotations

import math
from typing import TYPE_CHECKING

from engine.core.context import Request
from engine.graph.models import TrafficPattern, WorkloadSource

if TYPE_CHECKING:  # pragma: no cover
    from engine.core.simulator import Simulation


def rate_at(p: TrafficPattern, t: float, horizon: float) -> float:
    base = p.rps
    peak = p.peak_rps if p.peak_rps is not None else base * 3
    start = p.start_s
    dur = p.duration_s
    typ = p.type
    if typ == "constant":
        return base
    if typ == "ramp":
        d = dur or max(1e-9, horizon - start)
        if t <= start:
            return base
        return base + (peak - base) * min(1.0, (t - start) / d)
    if typ == "step":
        d = dur or max(1e-9, horizon - start)
        if t <= start:
            return base
        k = min(p.steps - 1, int((t - start) / (d / p.steps)))
        return base + (peak - base) * (k / max(1, p.steps - 1))
    if typ == "spike":
        d = dur or 10.0
        return peak if start <= t < start + d else base
    if typ == "periodic":
        period = dur or 60.0
        return base + (peak - base) * (0.5 - 0.5 * math.cos(2 * math.pi * (t - start) / period))
    if typ == "flash_crowd":
        if t < start:
            return base
        tau = (dur or 30.0) / 3
        return base + (peak - base) * math.exp(-(t - start) / tau)
    if typ == "random":
        # piecewise-constant per second, deterministic in t
        x = math.sin(int(t) * 12.9898 + 78.233) * 43758.5453
        u = x - math.floor(x)
        return max(0.0, base * (1 + p.noise * (2 * u - 1) * 1.7))
    if typ == "custom":
        pts = sorted(p.points or [(0.0, base)])
        if t <= pts[0][0]:
            return pts[0][1]
        for (t0, r0), (t1, r1) in zip(pts, pts[1:]):
            if t0 <= t <= t1:
                return r0 + (r1 - r0) * (t - t0) / max(1e-9, t1 - t0)
        return pts[-1][1]
    return base


def max_rate(p: TrafficPattern, horizon: float) -> float:
    n = max(100, int(horizon * 10))
    return max(rate_at(p, horizon * i / n, horizon) for i in range(n + 1)) * 1.05 + 1e-9


class WorkloadGenerator:
    def __init__(self, sim: "Simulation", source: WorkloadSource, entries: list[str]):
        self.sim = sim
        self.env = sim.env
        self.src = source
        self.entries = entries
        self.rng = sim.sampler.child(f"workload:{source.id}")
        self.ai = any(sim.arch_types.get(e) == "client" and sim.arch.node(e).config.get("ai_requests") for e in entries)

    def start(self) -> None:
        if self.src.replay:
            self.env.process(self._replay())
        elif self.src.mode == "closed":
            for u in range(self.src.concurrent_users):
                self.env.process(self._user(u))
        else:
            self.env.process(self._open_loop())

    def make_request(self) -> Request:
        s = self.src
        r = self.rng
        op = "read" if r.random() < s.read_ratio else "write"
        req = Request(
            id=self.sim.next_id(), correlation_id="", workload_id=s.id, created_at=self.env.now, op=op,
            size_kb=r.sample(s.request_size_kb), response_kb=r.sample(s.response_size_kb),
            input_tokens=max(1, int(r.sample(s.ai.input_tokens))),
            output_tokens=max(1, int(r.sample(s.ai.output_tokens))),
        )
        req.correlation_id = f"{s.id}-{req.id}"
        if s.ai.multimodal_payload_kb:
            req.attrs["multimodal"] = True
            req.size_kb += s.ai.multimodal_payload_kb
        if s.regions:
            regions = list(s.regions)
            req.region = r.choice_weighted(regions, [s.regions[k] for k in regions])
        req.sampled = r.random() < self.sim.config.trace_sample_rate
        return req

    def _entry(self) -> str:
        return self.entries[0] if len(self.entries) == 1 else self.entries[int(self.rng.random() * len(self.entries))]

    def _spawn(self) -> None:
        self.env.process(self.sim.run_request(self.make_request(), self._entry()))

    def _open_loop(self):
        p = self.src.pattern
        horizon = self.sim.config.duration_s
        lam_max = max_rate(p, horizon)
        if lam_max <= 1e-6:
            return
        while True:
            if self.src.arrival == "deterministic":
                lam = rate_at(p, self.env.now, horizon)
                yield self.env.timeout(1.0 / lam if lam > 0 else 1.0)
                if lam > 0:
                    self._spawn()
                continue
            yield self.env.timeout(self.rng.expovariate(lam_max))
            if self.rng.random() * lam_max <= rate_at(p, self.env.now, horizon):
                self._spawn()

    def _user(self, idx: int):
        # stagger start to avoid a synchronised thundering herd
        yield self.env.timeout(self.rng.random() * self.rng.sample(self.src.think_time_ms) / 1000.0)
        while True:
            yield from self.sim.run_request(self.make_request(), self._entry())
            yield self.env.timeout(self.rng.sample(self.src.think_time_ms) / 1000.0)

    def _replay(self):
        for ts in sorted(self.src.replay or []):
            if ts > self.env.now:
                yield self.env.timeout(ts - self.env.now)
            self._spawn()
