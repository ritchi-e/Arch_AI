"""Agents and agent orchestrators as first-class infrastructure components.

An agent execution is a loop of model calls interleaved with tool calls. The
context window grows with each step (previous output + tool results), which is
what makes long agent loops increasingly slow and expensive.

Orchestrators compose agents: sequential, parallel (critical path),
supervisor-worker, hierarchical (orchestrators of orchestrators) and
conditional routing. Agents can hand off to other agents via ``agent_handoff``
edges.
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from engine.components.base import BaseConfig, ComponentModel, Gen
from engine.core.context import Request, SimError
from engine.graph.models import Distribution, Edge, EdgeType
from engine.metrics.percentiles import Reservoir, summarize
from engine.resources.pool import ResourcePool

AGENT_TYPES = {"ai_agent", "agent_orchestrator"}


class RetryPolicy(BaseConfig):
    max_retries: int = Field(1, ge=0, le=10)
    backoff_ms: float = Field(200, ge=0)


class AgentConfig(BaseConfig):
    model_calls: Distribution = Field(default_factory=lambda: Distribution.const(3),
                                      description="LLM calls per execution (reasoning steps)")
    input_tokens: Distribution | None = Field(None, description="Initial prompt tokens (default: from workload)")
    output_tokens: Distribution = Field(default_factory=lambda: Distribution.lognormal(350, 0.5))
    context_growth_tokens: Distribution = Field(default_factory=lambda: Distribution.lognormal(600, 0.5),
                                                description="Tokens appended to context per step (tool results)")
    tool_calls_per_step: Distribution = Field(default_factory=lambda: Distribution.const(1))
    tool_latency_ms: Distribution = Field(default_factory=lambda: Distribution.lognormal(150, 0.6),
                                          description="Used when no tool component is connected")
    tool_failure_rate: float = Field(0.0, ge=0, le=1)
    max_concurrency: int = Field(200, ge=1)
    max_queue: int | None = Field(10_000, ge=0)
    timeout_s: float = Field(180, gt=0)
    retry: RetryPolicy = Field(default_factory=RetryPolicy)
    memory_mb: int = 256
    orchestration_overhead_ms: Distribution = Field(default_factory=lambda: Distribution.const(5))
    execution_profile: Literal["react", "plan_execute", "single_shot"] = "react"


class AgentModel(ComponentModel):
    type = "ai_agent"
    label = "AI Agent"
    category = "ai"
    icon = "bot"
    description = "LLM-driven agent: model calls interleaved with tool calls; context grows each step."
    Config = AgentConfig
    incoming = {"agent_handoff", "http", "rpc", "tool_call", "message_consume"}
    default_incoming_edge = "agent_handoff"

    def initialize(self) -> None:
        self.inference = [e for e in self.deps if e.type == EdgeType.inference]
        self.handoffs = [e for e in self.deps if e.type == EdgeType.agent_handoff]
        self.tools = [e for e in self.deps if e not in self.inference and e not in self.handoffs]
        self.pool = ResourcePool(self.env, self.cfg.max_concurrency, self.id, self.cfg.max_queue)
        self.exec_latency = Reservoir(20_000, 8)
        self._tool_rr = 0

    def pools(self) -> list[ResourcePool]:
        return [self.pool]

    def summary(self) -> dict[str, Any]:
        return {"execution_ms": summarize(self.exec_latency.values, 1000),
                "llm_calls": self.stats.extra["llm_calls"], "tool_calls": self.stats.extra["tool_calls"],
                "tokens_in": self.stats.extra["input_tokens"], "tokens_out": self.stats.extra["output_tokens"],
                "timeouts": self.stats.error_kinds.get("timeout", 0), "retries": self.stats.retries}

    def handle(self, req: Request, edge: Edge | None) -> Gen:
        if not self.inference:
            raise SimError("failed", self.id, "agent has no inference dependency")
        attempts = self.cfg.retry.max_retries + 1
        last: SimError | None = None
        for attempt in range(attempts):
            try:
                yield from self.sim.with_timeout(self._execute(req), self.cfg.timeout_s, self.id)
                last = None
                break
            except SimError as e:
                last = e
                if attempt + 1 < attempts:
                    self.stats.retries += 1
                    self.sim.metrics.counters["agent_retries"] += 1
                    yield self.env.timeout(self.cfg.retry.backoff_ms / 1000 * (2 ** attempt))
        if last:
            raise last
        self.sim.metrics.counters["agent_executions"] += 1
        for h in self.matching(self.handoffs, req):
            yield from self.sim.call(h, req)
        return {}

    def _execute(self, req: Request) -> Gen:
        t0 = self.env.now
        yield from self.acquire(self.pool, req)
        try:
            c = self.cfg
            ctx = int(self.rng.sample(c.input_tokens)) if c.input_tokens else max(1, int(req.input_tokens or 1000))
            n = 1 if c.execution_profile == "single_shot" else max(1, round(self.rng.sample(c.model_calls)))
            for step in range(n):
                yield from self.busy(req, self.sample_ms(c.orchestration_overhead_ms))
                out = max(1, int(self.rng.sample(c.output_tokens)))
                sub = req.child(self.sim.next_id(), op="ai", input_tokens=ctx, output_tokens=out)
                e = self.pick(self.inference, sub)
                yield from self.sim.call(e, sub)
                self.stats.extra["llm_calls"] += 1
                self.stats.extra["input_tokens"] += ctx
                self.stats.extra["output_tokens"] += out
                ctx += out
                if step < n - 1:
                    k = max(0, round(self.rng.sample(c.tool_calls_per_step)))
                    for _ in range(k):
                        yield from self._tool_call(req)
                    ctx += int(self.rng.sample(c.context_growth_tokens))
        finally:
            self.pool.release()
        self.exec_latency.add(self.env.now - t0)

    def _tool_call(self, req: Request) -> Gen:
        self.stats.extra["tool_calls"] += 1
        self.sim.metrics.counters["tool_calls"] += 1
        if self.cfg.tool_failure_rate and self.rng.random() < self.cfg.tool_failure_rate:
            raise SimError("failed", self.id, "tool call failed")
        tools = self.matching(self.tools, req)
        if not tools:
            yield from self.busy(req, self.sample_ms(self.cfg.tool_latency_ms))
            return
        self._tool_rr += 1
        e = tools[self._tool_rr % len(tools)]
        sub = req.child(self.sim.next_id(), op="read")
        yield from self.sim.call(e, sub)


class OrchestratorConfig(BaseConfig):
    pattern: Literal["sequential", "parallel", "supervisor", "hierarchical", "conditional"] = "sequential"
    supervisor_rounds: int = Field(1, ge=1, le=20)
    supervisor_input_tokens: Distribution = Field(default_factory=lambda: Distribution.lognormal(2000, 0.4))
    supervisor_output_tokens: Distribution = Field(default_factory=lambda: Distribution.lognormal(300, 0.4))
    max_concurrent_workflows: int = Field(1000, ge=1)
    max_queue: int | None = Field(20_000, ge=0)
    timeout_s: float = Field(600, gt=0)
    fail_fast: bool = Field(True, description="Fail the workflow if any worker fails (else tolerate partial results)")
    shared_state_ms: Distribution = Field(default_factory=lambda: Distribution.const(2),
                                          description="Shared-state read/write per agent step")


class OrchestratorModel(ComponentModel):
    type = "agent_orchestrator"
    label = "Agent Orchestrator"
    category = "ai"
    icon = "network"
    description = ("Runs a multi-agent workflow: sequential, parallel (critical path), supervisor-worker, "
                   "hierarchical or conditional routing.")
    Config = OrchestratorConfig
    incoming = {"http", "rpc", "agent_handoff", "message_consume", "tool_call"}

    def initialize(self) -> None:
        self.inference = [e for e in self.deps if e.type == EdgeType.inference]
        self.workers = [e for e in self.deps if e.type != EdgeType.inference]
        self.pool = ResourcePool(self.env, self.cfg.max_concurrent_workflows, self.id, self.cfg.max_queue)
        self.wf_latency = Reservoir(20_000, 9)

    def pools(self) -> list[ResourcePool]:
        return [self.pool]

    def summary(self) -> dict[str, Any]:
        return {"workflow_ms": summarize(self.wf_latency.values, 1000), "pattern": self.cfg.pattern,
                "workflows_completed": self.stats.extra["workflows_completed"],
                "workflows_failed": self.stats.extra["workflows_failed"]}

    def handle(self, req: Request, edge: Edge | None) -> Gen:
        t0 = self.env.now
        yield from self.acquire(self.pool, req)
        try:
            yield from self.sim.with_timeout(self._run(req), self.cfg.timeout_s, self.id)
        except SimError:
            self.stats.extra["workflows_failed"] += 1
            self.sim.metrics.counters["workflows_failed"] += 1
            raise
        finally:
            self.pool.release()
        self.wf_latency.add(self.env.now - t0)
        self.stats.extra["workflows_completed"] += 1
        self.sim.metrics.counters["workflows_completed"] += 1
        return {}

    def _supervise(self, req: Request) -> Gen:
        if not self.inference:
            return
        c = self.cfg
        sub = req.child(self.sim.next_id(), op="ai",
                        input_tokens=max(1, int(self.rng.sample(c.supervisor_input_tokens))),
                        output_tokens=max(1, int(self.rng.sample(c.supervisor_output_tokens))))
        yield from self.sim.call(self.pick(self.inference, sub), sub)

    def _run(self, req: Request) -> Gen:
        p = self.cfg.pattern
        workers = self.matching(self.workers, req)
        if p == "sequential":
            for e in workers:
                yield from self.busy(req, self.sample_ms(self.cfg.shared_state_ms))
                yield from self.sim.call(e, req)
        elif p == "parallel":
            yield from self._parallel(req, workers)
        elif p == "conditional":
            yield from self._supervise(req)
            e = self.pick(workers, req)
            if e:
                yield from self.sim.call(e, req)
        else:  # supervisor / hierarchical
            for _ in range(self.cfg.supervisor_rounds):
                yield from self._supervise(req)  # plan / delegate
                yield from self._parallel(req, workers)
            yield from self._supervise(req)  # synthesise

    def _parallel(self, req: Request, workers: list[Edge]) -> Gen:
        outcomes = yield from self.sim.parallel([self.sim.call(e, req) for e in workers], raise_first=False)
        errors = [o for o in outcomes if isinstance(o, SimError)]
        if errors and (self.cfg.fail_fast or len(errors) == len(outcomes)):
            raise errors[0]
        if errors:
            self.stats.extra["partial_results"] += 1
