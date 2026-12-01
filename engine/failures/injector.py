"""Failure injection: scheduled failures and MTBF-based random failures.

Time model: ``failure_rate_per_hour`` is a Poisson rate in *virtual* hours; the
time to the next failure is exponential with mean 3600/rate seconds, and the
outage lasts an exponential time with mean ``mttr_s``.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from engine.graph.models import FailureSpec

if TYPE_CHECKING:  # pragma: no cover
    from engine.core.simulator import Simulation


class FailureInjector:
    def __init__(self, sim: "Simulation", specs: list[FailureSpec], random_failures: bool):
        self.sim = sim
        self.env = sim.env
        self.specs = specs
        self.random_failures = random_failures
        self.rng = sim.sampler.child("failures")
        self.log: list[dict] = []

    def start(self) -> None:
        for i, spec in enumerate(self.specs):
            if not spec.id:
                spec.id = f"failure-{i + 1}"
            self.env.process(self._scheduled(spec))
        if self.random_failures:
            for cid, model in self.sim.models.items():
                if model.behaviour.failure_rate_per_hour > 0:
                    self.env.process(self._random(cid))

    def targets(self, spec: FailureSpec) -> list[str]:
        if spec.kind == "region_failure":
            return [cid for cid, r in self.sim.region_of.items() if r == spec.region and cid in self.sim.models]
        return [spec.target] if spec.target else []

    def apply(self, spec: FailureSpec, start: bool) -> None:
        net = self.sim.network
        now = self.env.now
        if spec.kind == "partition":
            tgt = spec.target or ""
            ids = {e.id for e in self.sim.arch.edges}
            if start:
                (net.down_edges if tgt in ids else net.isolated_nodes).add(tgt)
            else:
                net.down_edges.discard(tgt)
                net.isolated_nodes.discard(tgt)
            self._event(now, start, tgt, spec)
            return
        kind = "crash" if spec.kind == "region_failure" else spec.kind
        for cid in self.targets(spec):
            model = self.sim.models.get(cid)
            if model is None:
                continue
            if start:
                model.fail(kind, latency_multiplier=spec.latency_multiplier, capacity_fraction=spec.capacity_fraction)
            else:
                model.recover(kind)
            self._event(now, start, cid, spec)

    def _event(self, now: float, start: bool, target: str, spec: FailureSpec) -> None:
        etype = "component.failed" if start else "component.recovered"
        self.sim.metrics.event(now, etype, target, kind=spec.kind, failure_id=spec.id)
        self.log.append({"t": now, "type": etype, "target": target, "kind": spec.kind, "failure_id": spec.id})

    def _scheduled(self, spec: FailureSpec):
        if spec.at_s > 0:
            yield self.env.timeout(spec.at_s)
        self.apply(spec, True)
        yield self.env.timeout(spec.duration_s)
        self.apply(spec, False)

    def _random(self, cid: str):
        model = self.sim.models[cid]
        rate = model.behaviour.failure_rate_per_hour / 3600.0
        while True:
            yield self.env.timeout(self.rng.expovariate(rate))
            dur = self.rng.expovariate(1.0 / max(1e-6, model.behaviour.mttr_s))
            spec = FailureSpec(id=f"random-{cid}", kind="crash", target=cid, duration_s=dur)
            self.apply(spec, True)
            yield self.env.timeout(dur)
            self.apply(spec, False)
