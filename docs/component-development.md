# Writing a component plugin

```python
from pydantic import Field
from engine.components.base import BaseConfig, ComponentModel
from engine.components.registry import register
from engine.resources.pool import ResourcePool

class FeatureStoreConfig(BaseConfig):
    replicas: int = Field(2, ge=1)
    lookup_ms: float = 3.0
    instance_type: str = "memory-8vcpu-64gb"

@register
class FeatureStore(ComponentModel):
    type = "feature_store"
    label = "Feature Store"
    category = "ai"
    icon = "database"
    description = "Online feature lookups"
    Config = FeatureStoreConfig
    incoming = {"rpc", "tool_call"}
    default_incoming_edge = "rpc"

    def initialize(self):
        self.pool = ResourcePool(self.env, self.cfg.replicas * 64, self.id, max_queue=10_000)

    def pools(self):
        return [self.pool]          # utilisation + queue metrics come for free

    def handle(self, req, edge):
        yield from self.acquire(self.pool, req)          # queueing + attribution
        try:
            yield from self.busy(req, self.cfg.lookup_ms / 1000)
        finally:
            self.pool.release()
        for e in self.matching(self.deps, req):          # downstream calls
            yield from self.sim.call(e, req)
```

The plugin automatically gets:
- a catalogue entry with a JSON schema, and an inspector form in the UI;
- validation of incoming edge types;
- metrics, failure hooks, economics (when it has `instance_type`/`replicas`) and bottleneck detection.

## Variants

Most catalogue entries are variants of an existing behaviour model (see ADR-021):

```python
variant(trad.DatabaseModel, "cassandra", "Cassandra / ScyllaDB",
        "Wide-column store optimised for high write throughput.",
        group="Databases",                      # palette sub-group
        defaults={"max_connections": 2000, "write_query_ms": {"type": "lognormal", "mean": 1.2, "cv": 0.5}},
        behaviour=None)                         # optional failure defaults, e.g. spot preemption
```

A variant records its `base_type` (`registry.kind_of("cassandra") == "postgres"`), so economics, the
advisor, the validator and the canvas treat it like its base model without any extra code. When
writing analysis code, always compare `registry.kind_of(node.type)`, never the raw type name.

## Plugin flags

| Class attribute | Meaning |
|---|---|
| `category`, `group`, `icon` | Where the component appears in the palette (icons come from `apps/web/src/architecture/glyphs.tsx`) |
| `incoming` | Allowed incoming edge types. An empty set makes the component an entry point with no input handle |
| `is_source` | The component generates its own traffic (like `ScheduledJobModel`), so the validator treats it as an entry point |
| `request_path = False` | Structural or economic only (racks, power, cooling) |
| `default_behaviour` | Default failure behaviour (`failure_rate_per_hour`, `mttr_s`, `error_rate`) |

Errors your plugin raises with `SimError(kind, self.id, …)` are counted as *originated* by it
(ADR-024). Errors from dependencies just pass through.

After adding a type, run `make examples` to regenerate `schemas/` and
[COMPONENT_CATALOG.md](COMPONENT_CATALOG.md). The catalogue test simulates and prices every
registered type, so new plugins are covered automatically. Add a behavioural test in `engine/tests` for
anything new the plugin models.
