"""Continuous-batching scheduler for one model replica.

Iteration-level scheduling in the style of vLLM/Orca:

* each iteration admits waiting sequences while KV-cache and ``max_num_seqs`` allow
  (KV is reserved for input + max output tokens, i.e. no preemption),
* newly admitted sequences are prefilled in that iteration and emit their first token,
* every active sequence emits one token per decode step,
* finished sequences release their KV reservation.

When the batch is stable (nothing waiting that could be admitted) the scheduler
jumps several decode steps at once and is woken early by new arrivals, keeping
event counts low without changing timing semantics beyond step granularity.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from typing import Any

import simpy

from engine.core.context import Request, SimError
from engine.inference.model_profiles import ServingProfile
from engine.resources.pool import ResourcePool


@dataclass
class Sequence:
    req: Request
    in_tokens: int
    out_tokens: int
    arrived: float
    done: simpy.Event
    generated: int = 0
    admitted_at: float | None = None
    first_token_at: float | None = None
    cached_tokens: int = 0  # prompt tokens served from the prefix cache (no prefill compute)
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def reserve(self) -> int:
        return self.in_tokens + self.out_tokens


class ReplicaScheduler:
    def __init__(self, env: simpy.Environment, profile: ServingProfile, max_num_seqs: int, name: str,
                 policy: str = "continuous_batching", ready_at: float = 0.0, owner: str = "",
                 decode_speedup: float = 1.0):
        self.env = env
        self.decode_speedup = decode_speedup
        self.p = profile
        self.max_num_seqs = max_num_seqs
        self.name = name
        self.owner = owner or name
        self.policy = policy
        self.waiting: deque[Sequence] = deque()
        self.active: list[Sequence] = []
        self.kv_used = 0
        self.busy = ResourcePool(env, 1, name + ":gpu")
        self.wake = env.event()
        self.up = True
        self.ready_at = ready_at
        self.epoch = 0
        self.tokens_emitted = 0
        self.prefill_tokens = 0
        self.kv_blocked_iterations = 0
        self.iterations = 0
        self.occ_integral = 0.0  # time-integral of batch/KV occupancy (utilisation numerator)
        self._step_start: float | None = None
        self._step_occ = 0.0
        env.process(self._loop())

    # -- external API -----------------------------------------------------
    @property
    def load(self) -> int:
        return len(self.waiting) + len(self.active)

    def occupancy_integral(self) -> float:
        partial = (self.env.now - self._step_start) * self._step_occ if self._step_start is not None else 0.0
        return self.occ_integral + partial

    def submit(self, seq: Sequence) -> None:
        if not self.up:
            raise SimError("unavailable", self.owner, f"{self.name} down")
        self.waiting.append(seq)
        self._poke()

    def _poke(self) -> None:
        if not self.wake.triggered:
            self.wake.succeed()

    def fail(self) -> None:
        self.up = False
        self.epoch += 1
        exc = SimError("unavailable", self.owner, f"{self.name} failed")
        for s in list(self.waiting) + self.active:
            if not s.done.triggered:
                s.done.fail(exc)
                s.done.defused = True
        self.waiting.clear()
        self.active = []
        self.kv_used = 0
        self._poke()

    def recover(self, load_s: float = 0.0) -> None:
        self.up = True
        self.ready_at = self.env.now + load_s
        self._poke()

    # -- scheduling loop --------------------------------------------------
    def _admit(self) -> list[Sequence]:
        new: list[Sequence] = []
        if self.policy == "static_batching" and self.active:
            return new
        cap = self.p.kv_capacity_tokens
        while self.waiting and len(self.active) + len(new) < self.max_num_seqs:
            s = self.waiting[0]
            if s.reserve > cap:
                self.waiting.popleft()
                if not s.done.triggered:
                    s.done.fail(SimError("oom", self.owner, f"sequence of {s.reserve} tokens exceeds KV capacity {cap}"))
                    s.done.defused = True
                continue
            if self.kv_used + s.reserve > cap:
                self.kv_blocked_iterations += 1
                break
            self.waiting.popleft()
            self.kv_used += s.reserve
            s.admitted_at = self.env.now
            new.append(s)
        return new

    def _loop(self):
        env = self.env
        while True:
            if not self.up or (not self.waiting and not self.active):
                self.wake = env.event()
                yield self.wake
                continue
            if env.now < self.ready_at:
                yield env.timeout(self.ready_at - env.now)
                continue
            epoch = self.epoch
            new = self._admit()
            batch = self.active + new
            if not batch:
                self.wake = env.event()
                yield self.wake
                continue
            ctx = sum(s.in_tokens + s.generated for s in self.active) + sum(s.in_tokens for s in new)
            prefill_tokens = sum(s.in_tokens - s.cached_tokens for s in new)
            can_admit_more = bool(self.waiting) and len(batch) < self.max_num_seqs and \
                self.kv_used + self.waiting[0].reserve <= self.p.kv_capacity_tokens
            if new or can_admit_more:
                k = 1
            else:
                k = max(1, min(s.out_tokens - s.generated for s in batch))
            if k == 1:
                step_t = self.p.mixed_step_s(len(self.active), ctx, prefill_tokens)
            else:
                step_t = self.p.mixed_step_s(len(batch), ctx + len(batch) * (k - 1) / 2, 0)
                # cap jumps at ~0.5 s of virtual time so metrics stay smooth
                k = max(1, min(k, int(0.5 / max(step_t, 1e-6))))
            if prefill_tokens == 0 and self.decode_speedup != 1.0:
                # speculative decoding: each verify step yields `decode_speedup` tokens on average
                step_t /= self.decode_speedup
            occ = max(len(batch) / self.max_num_seqs,
                      self.kv_used / self.p.kv_capacity_tokens if self.p.kv_capacity_tokens else 1.0)
            self.wake = env.event()
            self.busy.acquire()
            start = env.now
            self._step_start, self._step_occ = start, min(1.0, occ)
            if k == 1:
                yield env.timeout(step_t)
                steps = 1
            else:
                to = env.timeout(k * step_t)
                yield to | self.wake
                if to.processed or env.now - start >= k * step_t - 1e-12:
                    steps = k
                else:
                    steps = min(k, max(1, math.ceil((env.now - start) / step_t - 1e-9)))
                    end = start + steps * step_t
                    if end > env.now:
                        yield env.timeout(end - env.now)
            self.busy.release()
            self.occ_integral += (env.now - start) * min(1.0, occ)
            self._step_start = None
            self.iterations += steps
            if epoch != self.epoch or not self.up:
                continue
            now = env.now
            self.prefill_tokens += prefill_tokens
            for s in new:
                s.first_token_at = start + step_t
            self.tokens_emitted += steps * len(batch)
            still: list[Sequence] = []
            for s in batch:
                s.generated += steps
                if s.generated >= s.out_tokens:
                    self.kv_used -= s.reserve
                    if not s.done.triggered:
                        s.done.succeed(now)
                else:
                    still.append(s)
            self.active = still
