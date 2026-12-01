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

For variants of an existing model, register them with `registry.variant(Base, "type", "Label", "description", defaults={...})`.
Add a test in `engine/tests`.
