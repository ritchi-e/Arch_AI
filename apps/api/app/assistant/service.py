"""AI Engineering Assistant.

With Anthropic credentials available it runs a tool-calling loop (Claude Messages
API) over the controlled tools in ``assistant.tools``. Without credentials it
falls back to a deterministic analyst built on the same tools, so the feature
works offline and in tests.
"""
from __future__ import annotations

import json
import os
from typing import Any

from app.assistant.tools import TOOL_SPECS, ToolContext
from app.config import settings

SYSTEM_PROMPT = """You are the ArchSim AI engineering assistant, an expert in distributed systems, \
LLM serving, GPU infrastructure and data-centre economics. You analyse the user's architecture and \
simulation results inside ArchSim using the provided tools.

Ground every claim in tool output. Structure answers with these labels where relevant:
- **Observed** - facts read from the architecture or a simulation run, citing the metric, its value and \
the component id (e.g. "db utilisation_avg 0.96").
- **Estimate** - model-based projections (queueing arithmetic, catalogue prices). Say they are estimates.
- **Hypothesis** - plausible explanations that the data does not directly show.
- **Suggested change** - concrete, reviewable changes, preferably referencing a recommendation_id.

Rules:
- Never invent measured performance. Simulation outputs are simulated; only components with \
provenance "measured" / "measured-derived" come from real execution. Say which is which.
- Prefer identifying the root cause over symptoms (a saturated upstream service whose workers wait on a \
saturated database is a symptom).
- You cannot modify the architecture or start runs. Point the user to the recommendation's Apply button \
(it creates a new architecture version) and offer an experiment (via create_experiment) to validate it.
- Be concise: lead with the answer, then the evidence. Use short markdown sections and tables."""


def _anthropic_available() -> bool:
    if os.environ.get("ARCHSIM_ASSISTANT_OFFLINE") == "1":
        return False
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return False
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")
                or os.environ.get("ANTHROPIC_PROFILE") or os.path.exists(os.path.expanduser("~/.config/anthropic")))


def _jsonable(x: Any) -> str:
    s = json.dumps(x, default=str)
    return s if len(s) < 60_000 else s[:60_000] + "...(truncated)"


def run_llm(history: list[dict[str, Any]], user_text: str, tools: ToolContext) -> dict[str, Any]:
    import anthropic

    client = anthropic.Anthropic()
    ctx_note = f"Conversation context: {json.dumps(tools.context)}"
    messages = list(history) + [{"role": "user", "content": f"{user_text}\n\n<context>{ctx_note}</context>"}]
    new_turns: list[dict[str, Any]] = [messages[-1]]
    calls: list[dict[str, Any]] = []
    text = ""
    for _ in range(12):
        resp = client.beta.messages.create(
            model=settings.assistant_model,
            max_tokens=16000,
            system=SYSTEM_PROMPT,
            tools=TOOL_SPECS,
            messages=messages,
            thinking={"type": "adaptive"},
            output_config={"effort": "high"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        content = [b.to_dict() for b in resp.content]
        turn = {"role": "assistant", "content": content}
        messages.append(turn)
        new_turns.append(turn)
        if resp.stop_reason == "refusal":
            text = "The model declined to answer this request."
            break
        text = "\n".join(b.text for b in resp.content if b.type == "text") or text
        if resp.stop_reason != "tool_use":
            break
        results = []
        for b in resp.content:
            if b.type != "tool_use":
                continue
            try:
                out = tools.call(b.name, dict(b.input or {}))
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": _jsonable(out)})
                calls.append({"name": b.name, "input": b.input, "ok": True})
            except Exception as e:  # noqa: BLE001 - reported back to the model
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": str(e), "is_error": True})
                calls.append({"name": b.name, "input": b.input, "ok": False, "error": str(e)})
        turn = {"role": "user", "content": results}
        messages.append(turn)
        new_turns.append(turn)
    return {"text": text, "tool_calls": calls, "api_turns": new_turns, "engine": settings.assistant_model}


# ---------------------------------------------------------------------------
# Deterministic fallback analyst
# ---------------------------------------------------------------------------


def _fmt_ev(ev: dict) -> str:
    keys = ["utilisation_avg", "queue_peak", "queue_wait_p95_ms", "latency_share", "error_rate",
            "kv_cache_util_peak", "consumer_lag_peak"]
    return ", ".join(f"{k} {ev[k]}" for k in keys if k in ev)


def run_offline(user_text: str, tools: ToolContext) -> dict[str, Any]:
    q = user_text.lower()
    calls: list[dict] = []
    parts: list[str] = []

    def call(name: str, **kw):
        calls.append({"name": name, "input": kw, "ok": True})
        return tools.call(name, kw)

    try:
        if any(w in q for w in ("review", "spof", "single point", "validate", "anti-pattern", "missing")):
            rep = call("validate_architecture")
            parts.append("## Architecture review\n")
            if not rep["valid"]:
                parts.append("**Observed** - the architecture is invalid:\n" +
                             "\n".join(f"- {e['message']}" for e in rep["errors"]))
            items = rep.get("review", [])
            if not items:
                parts.append("**Observed** - no issues found by the static review.")
            for f in items:
                line = f"- **{f['kind'].replace('_', ' ')}** ({f['severity']}): {f['observed']}"
                if f.get("hypothesis"):
                    line += f" _Hypothesis:_ {f['hypothesis']}"
                if f.get("suggested_change"):
                    line += f" _Suggested change:_ {f['suggested_change']}"
                parts.append(line)
            return {"text": "\n".join(parts), "tool_calls": calls, "engine": "offline-analyst"}

        if any(w in q for w in ("experiment", "stress", "chaos", "failure test", "what if")):
            out = call("create_experiment")
            parts.append("## Drafted experiments\n")
            parts += [f"- **{d['name']}** ({d['kind']}): {d['description']}" for d in out["drafted"]]
            parts.append("\nUse the Run buttons below to start any of them.")
            return {"text": "\n".join(parts), "tool_calls": calls, "engine": "offline-analyst"}

        summary = call("get_simulation_summary")
        s = summary["summary"]
        lat = s["latency_ms"]
        if any(w in q for w in ("cost", "price", "expensive", "cheap", "spend", "money", "$")):
            c = call("get_cost_breakdown")
            parts.append(f"## Cost (estimate)\n\n**Estimate** - ${c['hourly_cost']:,.2f}/h "
                         f"(${c['monthly_cost']:,.0f}/month) at catalogue prices. {c['basis']}.\n")
            parts.append("| Line | $/h | Basis |\n|---|---|---|")
            parts += [f"| {ln['name']} | {ln['hourly']:,.3f} | {ln['basis']} |" for ln in c["lines"][:8]]
            ue = c["unit_economics"]
            extras = []
            if ue.get("cost_per_million_successful_requests"):
                extras.append(f"${ue['cost_per_million_successful_requests']:,.2f} per million successful requests")
            if ue.get("cost_per_million_generated_tokens"):
                extras.append(f"${ue['cost_per_million_generated_tokens']:,.2f} per million generated tokens")
            if ue.get("cost_per_completed_workflow"):
                extras.append(f"${ue['cost_per_completed_workflow']:,.4f} per completed workflow")
            if extras:
                parts.append("\n**Estimate** - " + "; ".join(extras) + ".")
        b = call("get_bottlenecks")["bottlenecks"]
        parts.insert(0, f"## Run {summary['simulation_id'][:8]}\n\n**Observed** - throughput "
                        f"{s['throughput_rps']:,.1f} req/s, p50 {lat['p50']:,.1f} ms, p95 {lat['p95']:,.1f} ms, "
                        f"p99 {lat['p99']:,.1f} ms, error rate {s['error_rate']:.2%} "
                        f"(simulated, seed {summary['seed']}).\n")
        if b:
            root = [x for x in b if x.get("likely_root_cause")] or b
            top = root[0]
            parts.append(f"## Primary bottleneck: {top['name']}\n\n**Observed** - {', '.join(top['reasons'])}: "
                         f"{_fmt_ev(top['evidence'])}.")
            for x in b[1:4]:
                sym = f" (likely a symptom of {', '.join(x['likely_symptom_of'])})" if x.get("likely_symptom_of") else ""
                parts.append(f"- {x['name']}: {', '.join(x['reasons'])}{sym}; {_fmt_ev(x['evidence'])}")
            if top["evidence"].get("latency_share", 0) > 0.3:
                parts.append(f"\n**Observed** - {top['name']} accounts for about "
                             f"{top['evidence']['latency_share']:.0%} of mean end-to-end latency.")
        else:
            parts.append("**Observed** - no component is saturated or dominating latency in this run.")
        recs = call("propose_architecture_changes")["recommendations"]
        if recs:
            parts.append("\n## Suggested changes\n")
            for r in recs[:4]:
                parts.append(f"- **{r['suggested_change']}** (confidence {r['confidence']})\n"
                             f"  - Problem: {r['problem']}\n  - **Estimate**: {r['expected_effect']['text']}\n"
                             f"  - Cost: {r['cost_implication']}")
            parts.append("\nApply a recommendation to create a new architecture version, then re-run the same "
                         "workload and seed to validate it.")
        return {"text": "\n".join(parts), "tool_calls": calls, "engine": "offline-analyst"}
    except ValueError as e:
        return {"text": f"I can't analyse that yet: {e}.", "tool_calls": calls, "engine": "offline-analyst"}


def respond(history: list[dict[str, Any]], user_text: str, tools: ToolContext) -> dict[str, Any]:
    if _anthropic_available():
        try:
            return run_llm(history, user_text, tools)
        except Exception as e:  # noqa: BLE001 - degrade to the deterministic analyst
            out = run_offline(user_text, tools)
            out["text"] = f"_LLM unavailable ({type(e).__name__}); showing the built-in analysis._\n\n" + out["text"]
            return out
    return run_offline(user_text, tools)
