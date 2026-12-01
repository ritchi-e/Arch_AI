"""Exportable engineering report (Markdown)."""
from __future__ import annotations

from typing import Any


def _ms(v: float) -> str:
    return f"{v:,.1f} ms"


def build_report(run: Any, result: dict[str, Any], arch: dict[str, Any], recs: list[dict]) -> str:
    s = result["summary"]
    lat = s["latency_ms"]
    c = result.get("costs", {})
    lines = [
        f"# Engineering report: {run.name or arch.get('name', 'simulation')}",
        "",
        f"- Architecture: **{arch.get('name')}** ({len(arch.get('nodes', []))} components)",
        f"- Run: `{run.id}`, seed {result['run']['seed']}, {result['run']['duration_s']} s virtual time "
        f"(warm-up {result['run']['warmup_s']} s), engine {result['run']['engine_version']}",
        f"- Basis: {result['run']['basis']}",
        "",
        "## Outcome",
        "",
        "| Metric | Value |", "|---|---|",
        f"| Throughput | {s['throughput_rps']:,.1f} req/s (offered {s['offered_rps']:,.1f}) |",
        f"| Error rate | {s['error_rate']:.2%} |",
        f"| Latency p50 / p95 / p99 | {_ms(lat['p50'])} / {_ms(lat['p95'])} / {_ms(lat['p99'])} |",
    ]
    if c:
        lines += [f"| Cost | ${c['hourly_cost']:,.2f}/h (${c['monthly_cost']:,.0f}/month) |"]
        ue = c.get("unit_economics", {})
        if ue.get("cost_per_million_successful_requests"):
            lines += [f"| Cost per 1M successful requests | ${ue['cost_per_million_successful_requests']:,.2f} |"]
        if ue.get("cost_per_million_generated_tokens"):
            lines += [f"| Cost per 1M generated tokens | ${ue['cost_per_million_generated_tokens']:,.2f} |"]
    lines += ["", "## Components", "", "| Component | Type | Util avg | Queue peak | Queue wait p95 | Errors |",
              "|---|---|---|---|---|---|"]
    for cid, cm in result["components"].items():
        lines.append(f"| {cm['name']} | {cm['type']} | {cm['utilisation_avg']:.0%} | {cm['queue_peak']:.0f} | "
                     f"{_ms(cm['queue_wait_ms']['p95'])} | {cm['errors']} |")
    lines += ["", "## Bottlenecks (observed)", ""]
    for b in result["bottlenecks"] or [{"component_id": "none"}]:
        if b["component_id"] == "none":
            lines.append("No bottlenecks detected.")
            break
        tag = " - likely root cause" if b.get("likely_root_cause") else (
            f" - likely symptom of {', '.join(b['likely_symptom_of'])}" if b.get("likely_symptom_of") else "")
        ev = ", ".join(f"{k}={v}" for k, v in b["evidence"].items())
        lines.append(f"- **{b['name']}**: {', '.join(b['reasons'])}{tag}. Evidence: {ev}")
    lines += ["", "## Recommendations", "", "_Expected effects are model-based estimates, not measurements. "
              "Validate each one with the attached experiment._", ""]
    for r in recs:
        lines += [f"### {r['suggested_change']}", "", f"- Problem: {r['problem']}",
                  f"- Expected effect (estimate): {r['expected_effect']['text']}",
                  f"- Cost implication: {r['cost_implication']}", f"- Confidence: {r['confidence']}",
                  f"- Assumptions: {'; '.join(r['assumptions'])}", ""]
    if result.get("failures"):
        lines += ["## Failure timeline", ""]
        lines += [f"- t={f['t']:.1f}s {f['type']} {f['target']} ({f['kind']})" for f in result["failures"]]
    if result.get("measurements"):
        lines += ["", "## Measured components (real execution)", ""]
        for cid, m in result["measurements"].items():
            if "latency_ms" in m:
                lines.append(f"- {cid}: {m['requests']} real requests, p50 {_ms(m['latency_ms']['p50'])}, "
                             f"p95 {_ms(m['latency_ms']['p95'])}, error rate {m['error_rate']:.1%} (measured)")
    return "\n".join(lines) + "\n"
