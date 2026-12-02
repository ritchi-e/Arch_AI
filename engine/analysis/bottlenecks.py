"""Bottleneck detection and root-cause attribution over simulation results.

Everything reported here is an *observed* fact from the simulation run (with the
metric that supports it). Interpretation lives in ``engine.analysis.advisor``.
"""
from __future__ import annotations

from typing import Any

from engine.graph.models import Architecture, EdgeType


def _slope(ts: list[float], ys: list[float]) -> float:
    n = len(ts)
    if n < 3:
        return 0.0
    mt, my = sum(ts) / n, sum(ys) / n
    den = sum((t - mt) ** 2 for t in ts)
    return sum((t - mt) * (y - my) for t, y in zip(ts, ys)) / den if den else 0.0


def detect_bottlenecks(result: dict[str, Any], arch: Architecture) -> list[dict[str, Any]]:
    comps = result["components"]
    series = result["timeseries"]
    t = series["t"]
    warm = result["run"]["warmup_s"]
    e2e = max(1e-9, result["summary"]["latency_ms"]["mean"])
    findings: list[dict[str, Any]] = []
    saturated: set[str] = set()
    for cid, c in comps.items():
        cs = series["components"].get(cid, {})
        idx = [i for i, x in enumerate(t) if x > warm]
        half = idx[len(idx) // 2:] if idx else []
        q = cs.get("queue", [])
        qslope = _slope([t[i] for i in half], [q[i] for i in half]) if q and half else 0.0
        contrib = c["latency_contribution_ms"]
        share = (contrib["queue"] + contrib["service"]) / e2e
        err_rate = c["errors"] / c["arrivals"] if c["arrivals"] else 0.0
        # errors raised by this component itself (not failures propagated up from its dependencies)
        own_errors = c.get("counters", {}).get("errors_originated", 0)
        own_rate = own_errors / c["arrivals"] if c["arrivals"] else 0.0
        evidence = {
            "utilisation_avg": round(c["utilisation_avg"], 4),
            "utilisation_peak": round(c["utilisation_peak"], 4),
            "queue_peak": c["queue_peak"],
            "queue_growth_per_s": round(qslope, 3),
            "queue_wait_p95_ms": round(c["queue_wait_ms"]["p95"], 3),
            "latency_contribution_ms": round(contrib["queue"] + contrib["service"], 3),
            "latency_share": round(share, 4),
            "error_rate": round(err_rate, 4),
            "errors_originated": own_errors,
        }
        reasons = []
        severity = 0.0
        if c["utilisation_avg"] >= 0.9 or (qslope > 1 and c["utilisation_avg"] >= 0.75):
            reasons.append("saturated")
            severity = max(severity, 0.9 + min(0.1, qslope / 100))
            saturated.add(cid)
        elif c["utilisation_avg"] >= 0.75:
            reasons.append("high_utilisation")
            severity = max(severity, 0.6)
        if qslope > 1:
            reasons.append("queue_growing")
            severity = max(severity, 0.85)
        if share >= 0.35 and contrib["queue"] > contrib["service"]:
            reasons.append("queueing_dominates_latency")
            severity = max(severity, 0.7)
        elif share >= 0.5:
            reasons.append("latency_dominant")
            severity = max(severity, 0.5)
        if own_rate >= 0.01 and own_errors >= 5:
            reasons.append("error_source")
            severity = max(severity, 0.65 + min(0.3, own_rate))
        d = c.get("details", {})
        if d.get("kv_blocked_iterations", 0) > 0:
            kv = cs.get("kv_cache_util", [])
            if kv and max(kv) > 0.85:
                reasons.append("kv_cache_bound")
                evidence["kv_cache_util_peak"] = round(max(kv), 4)
                evidence["kv_blocked_iterations"] = d["kv_blocked_iterations"]
                severity = max(severity, 0.8)
        lag = cs.get("consumer_lag")
        if lag:
            ls = _slope([t[i] for i in half], [lag[i] for i in half]) if half else 0.0
            if ls > 1:
                reasons.append("consumer_lag_growing")
                evidence["consumer_lag_peak"] = max(lag)
                evidence["consumer_lag_growth_per_s"] = round(ls, 3)
                severity = max(severity, 0.8)
        if reasons:
            findings.append({"component_id": cid, "component_type": c["type"], "name": c["name"],
                             "reasons": reasons, "severity": round(severity, 3), "evidence": evidence,
                             "provenance": c["provenance"]})

    # Root cause: a saturated component whose blocking downstream dependency is also
    # saturated is usually a symptom (its workers are stuck waiting).
    for f in findings:
        cid = f["component_id"]
        if cid not in saturated:
            continue
        downstream = [e.target for e in arch.out_edges(cid) if e.type != EdgeType.contains]
        causes = [d for d in downstream if d in saturated]
        if causes:
            f["likely_symptom_of"] = causes
            f["severity"] = round(f["severity"] * 0.8, 3)
        else:
            f["likely_root_cause"] = True
    findings.sort(key=lambda f: -f["severity"])
    return findings
