"""Network model: per-edge propagation, jitter, bandwidth transfer time, reliability,
inter-region latency and partitions."""
from __future__ import annotations

from typing import TYPE_CHECKING

from engine.core.context import Request, SimError
from engine.graph.models import Edge

if TYPE_CHECKING:  # pragma: no cover
    from engine.core.simulator import Simulation

# Approximate one-way latencies between region groups (ms). Users can override via
# architecture.metadata["region_latency_ms"] = {"a|b": ms}.
DEFAULT_INTER_REGION_MS = 70.0


class NetworkModel:
    def __init__(self, sim: "Simulation"):
        self.sim = sim
        self.env = sim.env
        self.rng = sim.sampler.child("network")
        self.down_edges: set[str] = set()
        self.isolated_nodes: set[str] = set()
        self.region_latency: dict[str, float] = dict(sim.arch.metadata.get("region_latency_ms", {}) or {})

    def is_partitioned(self, edge: Edge) -> bool:
        return (edge.id in self.down_edges or edge.source in self.isolated_nodes
                or edge.target in self.isolated_nodes)

    def inter_region_s(self, a: str | None, b: str | None) -> float:
        if not a or not b or a == b:
            return 0.0
        key = f"{a}|{b}" if f"{a}|{b}" in self.region_latency else f"{b}|{a}"
        return self.region_latency.get(key, DEFAULT_INTER_REGION_MS) / 1000.0

    def traverse(self, edge: Edge, kb: float, req: Request, reverse: bool = False):
        ec = edge.config
        st = self.sim.metrics.edge(edge.id)
        if self.is_partitioned(edge):
            st["errors"] += 1
            raise SimError("network", edge.target, f"network partition on {edge.id}")
        if ec.reliability < 1.0 and self.rng.random() > ec.reliability:
            st["errors"] += 1
            raise SimError("network", edge.target, f"packet loss / connection reset on {edge.id}")
        src_region = self.sim.region_of.get(edge.source)
        if self.sim.arch_types.get(edge.source) == "client" and req.region:
            src_region = req.region
        lat = ec.network_latency_ms / 1000.0
        if ec.jitter_ms:
            lat += self.rng.random() * ec.jitter_ms / 1000.0
        lat += kb * 8.0 / 1000.0 / ec.bandwidth_mbps
        lat += self.inter_region_s(src_region, self.sim.region_of.get(edge.target))
        st["traversals"] += 1
        st["kb"] += kb
        if lat > 0:
            yield self.env.timeout(lat)
        req.attribute(f"net:{edge.id}", service_s=lat)
