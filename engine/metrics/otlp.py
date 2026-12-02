"""OpenTelemetry export of sampled simulation traces.

``to_otlp`` converts the sampled request traces of a simulation result into an OTLP/JSON
``ExportTraceServiceRequest`` that Jaeger, Grafana Tempo or any OpenTelemetry collector
accepts on ``POST /v1/traces``. Each component becomes its own ``service.name`` so the
backend draws the architecture as a service graph; virtual time is anchored at
``epoch_s`` so traces line up on a real timeline.

Span parentage is reconstructed from time containment: a span's parent is the
innermost span of the same request that fully encloses it. Every span carries
``archsim.provenance`` so simulated spans are never mistaken for production telemetry.
"""
from __future__ import annotations

import hashlib
import os
from typing import Any

SPAN_KIND_SERVER = 2
STATUS_OK, STATUS_ERROR = 1, 2


def _hex_id(seed: str, n_bytes: int) -> str:
    return hashlib.sha256(seed.encode()).hexdigest()[: n_bytes * 2]


def trace_id_for(correlation_id: str, run_id: str = "") -> str:
    """Deterministic 16-byte trace id for a simulated request."""
    return _hex_id(f"{run_id}:{correlation_id}", 16)


def traceparent(trace_id: str | None = None, span_id: str | None = None) -> str:
    """W3C trace-context header value (version 00, sampled)."""
    return f"00-{trace_id or os.urandom(16).hex()}-{span_id or os.urandom(8).hex()}-01"


def _attr(key: str, value: Any) -> dict[str, Any]:
    if isinstance(value, bool):
        v = {"boolValue": value}
    elif isinstance(value, int):
        v = {"intValue": str(value)}
    elif isinstance(value, float):
        v = {"doubleValue": value}
    else:
        v = {"stringValue": str(value)}
    return {"key": key, "value": v}


def to_otlp(result: dict[str, Any], run_id: str = "", epoch_s: float = 0.0,
            component_types: dict[str, str] | None = None) -> dict[str, Any]:
    types = component_types or {}
    base_ns = int(epoch_s * 1e9)
    by_service: dict[str, list[dict[str, Any]]] = {}

    def ns(ms: float) -> str:
        return str(base_ns + int(ms * 1e6))

    for tr in result.get("traces", []):
        tid = trace_id_for(tr["correlation_id"], run_id)
        root_id = _hex_id(f"{tid}:root", 8)
        start, end = tr["start_ms"], tr["start_ms"] + tr["latency_ms"]
        failed = not str(tr.get("status", "ok")).startswith("ok")
        by_service.setdefault("workload", []).append({
            "traceId": tid, "spanId": root_id, "name": f"request {tr.get('workload', '')}".strip(),
            "kind": SPAN_KIND_SERVER, "startTimeUnixNano": ns(start), "endTimeUnixNano": ns(end),
            "attributes": [_attr("archsim.correlation_id", tr["correlation_id"]), _attr("archsim.op", tr.get("op", "")),
                           _attr("archsim.retries", int(tr.get("retries", 0))),
                           _attr("archsim.provenance", "simulated")],
            "status": {"code": STATUS_ERROR if failed else STATUS_OK,
                       **({"message": tr["status"]} if failed else {})},
        })
        spans = sorted(tr.get("spans", []), key=lambda s: (s["start_ms"], -(s["end_ms"] - s["start_ms"])))
        ids = [_hex_id(f"{tid}:{i}:{s['component']}", 8) for i, s in enumerate(spans)]
        for i, s in enumerate(spans):
            dur = s["end_ms"] - s["start_ms"]
            best, best_dur = None, float("inf")
            for j, p in enumerate(spans):  # innermost enclosing span (ties broken by order, so no cycles)
                p_dur = p["end_ms"] - p["start_ms"]
                encloses = p["start_ms"] <= s["start_ms"] and p["end_ms"] >= s["end_ms"]
                if j != i and encloses and (p_dur > dur or (p_dur == dur and j < i)) and p_dur < best_dur:
                    best, best_dur = j, p_dur
            parent = ids[best] if best is not None else root_id
            err = s.get("status") == "error"
            comp = s["component"]
            by_service.setdefault(comp, []).append({
                "traceId": tid, "spanId": ids[i], "parentSpanId": parent, "name": comp, "kind": SPAN_KIND_SERVER,
                "startTimeUnixNano": ns(s["start_ms"]), "endTimeUnixNano": ns(s["end_ms"]),
                "attributes": [_attr("archsim.component", comp), _attr("archsim.component_type", types.get(comp, "")),
                               _attr("archsim.queue_ms", float(s.get("queue_ms", 0.0))),
                               _attr("archsim.provenance", "simulated")],
                "status": {"code": STATUS_ERROR if err else STATUS_OK,
                           **({"message": s.get("detail", "")} if err else {})},
            })

    return {"resourceSpans": [{
        "resource": {"attributes": [_attr("service.name", svc), _attr("service.namespace", "archsim"),
                                    _attr("archsim.run_id", run_id)]},
        "scopeSpans": [{"scope": {"name": "archsim.engine"}, "spans": spans}],
    } for svc, spans in by_service.items()]}
