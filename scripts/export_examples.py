"""Export built-in templates to examples/*.json and JSON Schemas to schemas/."""
import json
from pathlib import Path

from engine.components import registry
from engine.graph.models import Architecture, Edge, Component, SimulationConfig, WorkloadSource, FailureSpec
from engine.templates import TEMPLATES, get_template

root = Path(__file__).resolve().parents[1]
(root / "examples").mkdir(exist_ok=True)
for name in TEMPLATES:
    (root / "examples" / f"{name}.json").write_text(json.dumps(get_template(name), indent=2))
schemas = {
    "architecture/architecture.schema.json": Architecture,
    "architecture/component.schema.json": Component,
    "architecture/edge.schema.json": Edge,
    "simulations/simulation_config.schema.json": SimulationConfig,
    "workloads/workload_source.schema.json": WorkloadSource,
    "simulations/failure.schema.json": FailureSpec,
}
for rel, model in schemas.items():
    p = root / "schemas" / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(model.model_json_schema(), indent=2))
p = root / "schemas" / "components" / "catalog.json"
p.parent.mkdir(parents=True, exist_ok=True)
p.write_text(json.dumps(registry.catalog(), indent=2))
print("exported", len(TEMPLATES), "templates,", len(registry.catalog()), "component types")
