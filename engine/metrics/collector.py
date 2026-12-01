"""Metrics collection: cumulative counters, windowed time series and events."""
from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING, Any

from engine.metrics.percentiles import Reservoir, percentile, summarize

if TYPE_CHECKING:  # pragma: no cover
    from engine.components.base import ComponentModel


class ComponentStats:
    def __init__(self, cid: str, seed: int):
        self.cid = cid
        self.arrivals = 0
        self.completed = 0
        self.errors = 0
        self.error_kinds: Counter[str] = Counter()
        self.service_sum = 0.0
        self.queue_sum = 0.0
        self.queue_waits = Reservoir(20_000, seed)
        self.latency = Reservoir(20_000, seed + 1)
        self.retries = 0
        self.rejected = 0
        self.extra: Counter[str] = Counter()  # component specific counters (hits, misses, tokens...)
        # window bookkeeping
        self._prev: dict[str, float] = {}

    def record_error(self, kind: str) -> None:
        self.errors += 1
        self.error_kinds[kind] += 1


class MetricsCollector:
    def __init__(self, window_s: float, warmup_s: float, seed: int, max_events: int = 5000):
        self.window_s = window_s
        self.warmup_s = warmup_s
        self.seed = seed
        self.components: dict[str, ComponentStats] = {}
        self.edge_stats: dict[str, Counter] = {}
        # global request outcomes
        self.request_latency = Reservoir(200_000, seed + 7)
        self.request_latency_by_workload: dict[str, Reservoir] = {}
        self.requests_created = 0
        self.requests_offered = 0  # arrivals after warm-up (includes requests still in flight at the end)
        self.requests_completed = 0
        self.requests_failed = 0
        self.failure_kinds: Counter[str] = Counter()
        self.failure_components: Counter[str] = Counter()
        self.async_latency = Reservoir(50_000, seed + 9)
        self.counters: Counter[str] = Counter()  # tokens, workflows, llm calls ...
        self.inflight = 0
        # windows
        self._win_latencies: list[float] = []
        self._win_ok = 0
        self._win_err = 0
        self._win_arrivals = 0
        self._win_counters_prev: Counter[str] = Counter()
        self.series: dict[str, Any] = {"t": [], "global": {k: [] for k in (
            "arrival_rps", "throughput_rps", "error_rps", "p50_ms", "p95_ms", "p99_ms", "inflight", "tokens_per_s")},
            "components": {}}
        self.events: list[dict[str, Any]] = []
        self.max_events = max_events
        self.traces: list[dict[str, Any]] = []

    # -- registration -----------------------------------------------------
    def component(self, cid: str) -> ComponentStats:
        st = self.components.get(cid)
        if st is None:
            st = ComponentStats(cid, self.seed + len(self.components) * 13)
            self.components[cid] = st
        return st

    def edge(self, eid: str) -> Counter:
        c = self.edge_stats.get(eid)
        if c is None:
            c = Counter()
            self.edge_stats[eid] = c
        return c

    def event(self, t: float, etype: str, component: str | None = None, **payload: Any) -> None:
        if len(self.events) < self.max_events:
            self.events.append({"t": round(t, 4), "type": etype, "component": component, "payload": payload})

    # -- request outcomes -------------------------------------------------
    def request_started(self, now: float = 0.0) -> None:
        self.requests_created += 1
        if now >= self.warmup_s:
            self.requests_offered += 1
        self.inflight += 1
        self._win_arrivals += 1

    def request_finished(self, now: float, created: float, ok: bool, workload: str,
                         kind: str | None = None, component: str | None = None) -> None:
        self.inflight -= 1
        lat = now - created
        if ok:
            self._win_ok += 1
            self._win_latencies.append(lat)
        else:
            self._win_err += 1
        if created < self.warmup_s:
            return
        if ok:
            self.requests_completed += 1
            self.request_latency.add(lat)
            r = self.request_latency_by_workload.get(workload)
            if r is None:
                r = self.request_latency_by_workload[workload] = Reservoir(50_000, self.seed + 11)
            r.add(lat)
        else:
            self.requests_failed += 1
            self.failure_kinds[kind or "unknown"] += 1
            if component:
                self.failure_components[component] += 1

    # -- windows ----------------------------------------------------------
    def sample(self, now: float, models: dict[str, "ComponentModel"]) -> dict[str, Any]:
        w = self.window_s
        lats = sorted(self._win_latencies)
        g = self.series["global"]
        self.series["t"].append(round(now, 4))
        g["arrival_rps"].append(self._win_arrivals / w)
        g["throughput_rps"].append(self._win_ok / w)
        g["error_rps"].append(self._win_err / w)
        g["p50_ms"].append(percentile(lats, 50) * 1000)
        g["p95_ms"].append(percentile(lats, 95) * 1000)
        g["p99_ms"].append(percentile(lats, 99) * 1000)
        g["inflight"].append(self.inflight)
        tok = self.counters["output_tokens"] - self._win_counters_prev["output_tokens"]
        g["tokens_per_s"].append(tok / w)
        self._win_counters_prev = Counter(self.counters)
        self._win_latencies = []
        self._win_ok = self._win_err = self._win_arrivals = 0

        snapshot: dict[str, Any] = {}
        for cid, model in models.items():
            st = self.component(cid)
            prev = st._prev
            busy, cap = model.util_integrals()
            qlen = model.queue_length()
            d_busy = busy - prev.get("busy", 0.0)
            d_cap = cap - prev.get("cap", 0.0)
            util = (d_busy / d_cap) if d_cap > 0 else 0.0
            d_arr = st.arrivals - prev.get("arrivals", 0)
            d_done = st.completed - prev.get("completed", 0)
            d_err = st.errors - prev.get("errors", 0)
            d_lat = st.service_sum - prev.get("service_sum", 0.0)
            d_q = st.queue_sum - prev.get("queue_sum", 0.0)
            st._prev = {"busy": busy, "cap": cap, "arrivals": st.arrivals, "completed": st.completed,
                        "errors": st.errors, "service_sum": st.service_sum, "queue_sum": st.queue_sum}
            row = {
                "util": min(1.0, util),
                "queue": qlen,
                "rps": d_arr / w,
                "done_rps": d_done / w,
                "err_rps": d_err / w,
                "latency_ms": (d_lat / d_done * 1000) if d_done else 0.0,
                "queue_wait_ms": (d_q / d_done * 1000) if d_done else 0.0,
                "up": 1.0 if model.up else 0.0,
            }
            row.update(model.gauges())
            ser = self.series["components"].setdefault(cid, {})
            for k, v in row.items():
                ser.setdefault(k, [0.0] * (len(self.series["t"]) - 1)).append(float(v))
            snapshot[cid] = row
        return snapshot

    # -- summary ----------------------------------------------------------
    def latency_summary(self) -> dict[str, float]:
        return summarize(self.request_latency.values, 1000.0)

    def window_mean(self, cid: str, key: str, from_t: float = 0.0) -> float:
        ser = self.series["components"].get(cid, {}).get(key)
        if not ser:
            return 0.0
        vals = [v for t, v in zip(self.series["t"], ser) if t > from_t]
        return sum(vals) / len(vals) if vals else 0.0

    def window_max(self, cid: str, key: str, from_t: float = 0.0) -> float:
        ser = self.series["components"].get(cid, {}).get(key)
        if not ser:
            return 0.0
        vals = [v for t, v in zip(self.series["t"], ser) if t > from_t]
        return max(vals) if vals else 0.0
