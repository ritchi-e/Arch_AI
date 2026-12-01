"""Controlled tools the assistant may call. All are read-only or produce *proposals*;
nothing here modifies an architecture or starts real execution."""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.auth.deps import require_architecture, require_simulation
from app.database.models import (
    ArchitectureRow, ArchitectureVersion, Recommendation, SimulationResult, SimulationRun, User,
)
from engine.analysis.advisor import compare_results, generate_experiments, review_architecture
from engine.graph.models import Architecture
from engine.graph.validator import validate_architecture

TOOL_SPECS: list[dict[str, Any]] = [
    {"name": "get_architecture", "description": "Return the architecture graph (components, configs, edges). "
     "Defaults to the architecture in the conversation context.",
     "input_schema": {"type": "object", "properties": {"architecture_id": {"type": "string"}}}},
    {"name": "validate_architecture", "description": "Validate the architecture and run the static review "
     "(single points of failure, missing dependencies, anti-patterns, missing timeouts).",
     "input_schema": {"type": "object", "properties": {"architecture_id": {"type": "string"}}}},
    {"name": "list_simulations", "description": "List recent simulation runs in this project with headline metrics.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "get_simulation_summary", "description": "Summary of a simulation run: throughput, latency percentiles, "
     "error kinds, workload/config snapshot, per-component utilisation and queueing.",
     "input_schema": {"type": "object", "properties": {"simulation_id": {"type": "string"}}}},
    {"name": "get_component_metrics", "description": "Detailed metrics and a downsampled time series for one component "
     "in a run (utilisation, queue, latency, errors and component-specific gauges such as kv_cache_util or consumer_lag).",
     "input_schema": {"type": "object", "properties": {"simulation_id": {"type": "string"},
                                                       "component_id": {"type": "string"}},
                      "required": ["component_id"]}},
    {"name": "get_bottlenecks", "description": "Observed bottlenecks with evidence and root-cause vs symptom attribution.",
     "input_schema": {"type": "object", "properties": {"simulation_id": {"type": "string"}}}},
    {"name": "get_cost_breakdown", "description": "Cost, energy and unit economics for a run (model-based estimate).",
     "input_schema": {"type": "object", "properties": {"simulation_id": {"type": "string"}}}},
    {"name": "compare_simulations", "description": "Compare two runs: latency, throughput, errors, utilisation, cost deltas.",
     "input_schema": {"type": "object", "properties": {"simulation_a": {"type": "string"},
                                                       "simulation_b": {"type": "string"}},
                      "required": ["simulation_a", "simulation_b"]}},
    {"name": "propose_architecture_changes", "description": "Rule-based recommendations for a run, each with evidence, "
     "a concrete patch, an estimated effect, cost implication, confidence and assumptions. The user can apply a "
     "recommendation (creating a NEW architecture version) from the UI; you cannot apply it yourself.",
     "input_schema": {"type": "object", "properties": {"simulation_id": {"type": "string"}}}},
    {"name": "create_experiment", "description": "Draft experiments (stress, capacity, failure injection, or validation "
     "of a recommendation). Drafts are shown to the user with a Run button; they are not started automatically.",
     "input_schema": {"type": "object", "properties": {
         "simulation_id": {"type": "string", "description": "Base run (optional)"},
         "kinds": {"type": "array", "items": {"type": "string", "enum": ["stress", "capacity", "failure", "comparison"]}}}}},
]


class ToolContext:
    def __init__(self, db: Session, user: User, project_id: str, context: dict[str, Any]):
        self.db = db
        self.user = user
        self.project_id = project_id
        self.context = context
        self.drafts: list[dict[str, Any]] = []

    # -- helpers ---------------------------------------------------------
    def _arch(self, architecture_id: str | None) -> tuple[ArchitectureRow, ArchitectureVersion]:
        aid = architecture_id or self.context.get("architecture_id")
        if not aid and self.context.get("simulation_id"):
            run = self._run(None)
            v = self.db.get(ArchitectureVersion, run.architecture_version_id)
            return self.db.get(ArchitectureRow, v.architecture_id), v
        if not aid:
            raise ValueError("no architecture in context; ask the user to open one")
        row = require_architecture(self.db, aid, self.user)
        return row, self.db.get(ArchitectureVersion, row.active_version_id)

    def _run(self, sid: str | None) -> SimulationRun:
        sid = sid or self.context.get("simulation_id")
        if not sid:
            latest = self.db.query(SimulationRun).filter_by(project_id=self.project_id, status="completed") \
                .order_by(SimulationRun.created_at.desc()).first()
            if not latest:
                raise ValueError("no completed simulation in this project yet")
            return latest
        return require_simulation(self.db, sid, self.user)

    def _result(self, sid: str | None) -> tuple[SimulationRun, dict]:
        run = self._run(sid)
        res = self.db.query(SimulationResult).filter_by(simulation_run_id=run.id).first()
        if not res:
            raise ValueError(f"simulation {run.id} is {run.status}; no results")
        return run, res.full_result_json

    # -- tools -----------------------------------------------------------
    def get_architecture(self, architecture_id: str | None = None) -> dict:
        row, v = self._arch(architecture_id)
        g = v.graph_json
        return {"architecture_id": row.id, "version": v.version_number, "name": row.name,
                "components": [{"id": n["id"], "type": n["type"], "name": n.get("name"), "config": n.get("config"),
                                "behaviour": n.get("behaviour"), "region": n.get("metadata", {}).get("region"),
                                "parent_id": n.get("parent_id"), "execution_mode": n.get("execution_mode")}
                               for n in g["nodes"]],
                "edges": [{"id": e["id"], "source": e["source"], "target": e["target"], "type": e["type"],
                           "config": {k: v for k, v in (e.get("config") or {}).items() if v not in (None, 0)}}
                          for e in g["edges"]]}

    def validate_architecture(self, architecture_id: str | None = None) -> dict:
        _, v = self._arch(architecture_id)
        arch = Architecture(**v.graph_json)
        rep = validate_architecture(arch, for_simulation=True).to_dict()
        rep["review"] = review_architecture(arch) if rep["valid"] else []
        return rep

    def list_simulations(self) -> list:
        runs = self.db.query(SimulationRun).filter_by(project_id=self.project_id) \
            .order_by(SimulationRun.created_at.desc()).limit(15)
        out = []
        for r in runs:
            res = self.db.query(SimulationResult).filter_by(simulation_run_id=r.id).first()
            out.append({"simulation_id": r.id, "name": r.name, "status": r.status, "created_at": str(r.created_at),
                        "p99_ms": res.summary_json["latency_ms"]["p99"] if res else None,
                        "throughput_rps": res.summary_json["throughput_rps"] if res else None,
                        "error_rate": res.summary_json["error_rate"] if res else None})
        return out

    def get_simulation_summary(self, simulation_id: str | None = None) -> dict:
        run, r = self._result(simulation_id)
        comps = {cid: {"type": c["type"], "utilisation_avg": round(c["utilisation_avg"], 3),
                       "utilisation_peak": round(c["utilisation_peak"], 3), "queue_peak": c["queue_peak"],
                       "queue_wait_p95_ms": round(c["queue_wait_ms"]["p95"], 2),
                       "latency_contribution_ms": {k: round(v, 2) for k, v in c["latency_contribution_ms"].items()},
                       "errors": c["errors"], "error_kinds": c["error_kinds"], "counters": c["counters"],
                       "provenance": c["provenance"]} for cid, c in r["components"].items()}
        return {"simulation_id": run.id, "provenance": r["run"]["basis"], "seed": r["run"]["seed"],
                "duration_s": r["run"]["duration_s"], "warmup_s": r["run"]["warmup_s"],
                "workloads": r["run"]["workloads"], "failures_injected": r["run"]["config"]["failures"],
                "summary": {k: v for k, v in r["summary"].items() if k not in ("latency_by_workload",)},
                "components": comps, "measurements": r.get("measurements")}

    def get_component_metrics(self, component_id: str, simulation_id: str | None = None) -> dict:
        run, r = self._result(simulation_id)
        c = r["components"].get(component_id)
        if not c:
            raise ValueError(f"component {component_id} not in run {run.id}")
        ts = r["timeseries"]
        series = ts["components"].get(component_id, {})
        step = max(1, len(ts["t"]) // 40)
        return {"simulation_id": run.id, "component": c,
                "series_t": ts["t"][::step],
                "series": {k: [round(x, 4) for x in v[::step]] for k, v in series.items()}}

    def get_bottlenecks(self, simulation_id: str | None = None) -> dict:
        run, r = self._result(simulation_id)
        return {"simulation_id": run.id, "e2e_latency_ms": r["summary"]["latency_ms"],
                "bottlenecks": r["bottlenecks"]}

    def get_cost_breakdown(self, simulation_id: str | None = None) -> dict:
        run, r = self._result(simulation_id)
        c = dict(r.get("costs") or {})
        c["lines"] = c.get("lines", [])[:20]
        return {"simulation_id": run.id, **c}

    def compare_simulations(self, simulation_a: str, simulation_b: str) -> dict:
        _, a = self._result(simulation_a)
        _, b = self._result(simulation_b)
        out = compare_results(a, b, a.get("costs"), b.get("costs"))
        out["components"] = {k: v for k, v in out["components"].items()
                             if abs(v["utilisation_avg"]["delta"]) > 0.02 or abs(v["queue_wait_p95_ms"]["delta"]) > 1}
        return out

    def propose_architecture_changes(self, simulation_id: str | None = None) -> dict:
        run, _ = self._result(simulation_id)
        recs = self.db.query(Recommendation).filter_by(simulation_run_id=run.id).all()
        return {"simulation_id": run.id, "recommendations": [{"recommendation_id": x.id, "status": x.status,
                                                               **{k: v for k, v in x.details_json.items() if k != "id"}}
                                                              for x in recs],
                "note": "The user applies a recommendation from the UI; it creates a new architecture version."}

    def create_experiment(self, simulation_id: str | None = None, kinds: list[str] | None = None) -> dict:
        try:
            run, r = self._result(simulation_id)
            v = self.db.get(ArchitectureVersion, run.architecture_version_id)
            base = {k: r["run"]["config"][k] for k in ("duration_s", "warmup_s", "seed", "workloads")}
        except ValueError:
            r = None
            _, v = self._arch(None)
            base = {"duration_s": 120}
        exps = generate_experiments(Architecture(**v.graph_json), base, r)
        if kinds:
            exps = [e for e in exps if e["kind"] in kinds]
        for e in exps:
            e["architecture_id"] = v.architecture_id
            e["version_id"] = v.id
        self.drafts.extend(exps)
        return {"drafted": [{"name": e["name"], "kind": e["kind"], "description": e["description"]} for e in exps],
                "note": "Drafts are shown to the user with Run buttons."}

    def call(self, name: str, args: dict[str, Any]) -> Any:
        if name not in {t["name"] for t in TOOL_SPECS}:
            raise ValueError(f"unknown tool {name}")
        return getattr(self, name)(**args)
