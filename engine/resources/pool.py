"""Capacity-constrained resource pools.

``ResourcePool`` is a FIFO counting semaphore over SimPy events with:

* dynamic capacity (autoscaling, capacity loss, failover)
* bounded queues (overflow raises ``QueueFull``)
* exact time-integrals of busy units and queue length, used for utilisation
  and Little's-law style metrics.

It deliberately avoids ``simpy.Resource`` because that class cannot change
capacity at runtime.
"""
from __future__ import annotations

from collections import deque

import simpy


class QueueFull(Exception):
    pass


class ResourcePool:
    def __init__(self, env: simpy.Environment, capacity: float, name: str = "", max_queue: int | None = None):
        self.env = env
        self.name = name
        self._capacity = float(capacity)
        self.max_queue = max_queue
        self.in_use = 0.0
        self.waiters: deque[tuple[simpy.Event, float]] = deque()
        # integrals
        self._last_t = env.now
        self.busy_integral = 0.0
        self.queue_integral = 0.0
        self.capacity_integral = 0.0
        self.peak_queue = 0
        self.total_acquired = 0
        self.total_rejected = 0

    # -- accounting -----------------------------------------------------
    def _advance(self) -> None:
        now = self.env.now
        dt = now - self._last_t
        if dt > 0:
            self.busy_integral += min(self.in_use, self._capacity) * dt
            self.queue_integral += len(self.waiters) * dt
            self.capacity_integral += self._capacity * dt
            self._last_t = now

    def snapshot(self) -> tuple[float, float, float]:
        self._advance()
        return self.busy_integral, self.queue_integral, self.capacity_integral

    # -- API ------------------------------------------------------------
    @property
    def capacity(self) -> float:
        return self._capacity

    @property
    def queue_length(self) -> int:
        return len(self.waiters)

    @property
    def available(self) -> float:
        return self._capacity - self.in_use

    def set_capacity(self, capacity: float) -> None:
        self._advance()
        self._capacity = max(0.0, float(capacity))
        self._dispatch()

    def acquire(self, amount: float = 1.0) -> simpy.Event:
        self._advance()
        ev = self.env.event()
        if not self.waiters and self.in_use + amount <= self._capacity + 1e-9:
            self.in_use += amount
            self.total_acquired += 1
            ev.succeed()
            return ev
        if self.max_queue is not None and len(self.waiters) >= self.max_queue:
            self.total_rejected += 1
            raise QueueFull(self.name)
        self.waiters.append((ev, amount))
        self.peak_queue = max(self.peak_queue, len(self.waiters))
        return ev

    def cancel(self, ev: simpy.Event) -> None:
        """Remove a waiter that gave up (timeout)."""
        self._advance()
        for i, (w, _amt) in enumerate(self.waiters):
            if w is ev:
                del self.waiters[i]
                return

    def release(self, amount: float = 1.0) -> None:
        self._advance()
        self.in_use = max(0.0, self.in_use - amount)
        self._dispatch()

    def _dispatch(self) -> None:
        while self.waiters:
            ev, amt = self.waiters[0]
            if self.in_use + amt <= self._capacity + 1e-9:
                self.waiters.popleft()
                self.in_use += amt
                self.total_acquired += 1
                ev.succeed()
            else:
                break

    def fail_waiters(self, exc: Exception) -> None:
        """Fail all queued waiters, e.g. when the owning component crashes."""
        self._advance()
        while self.waiters:
            ev, _ = self.waiters.popleft()
            if not ev.triggered:
                ev.fail(exc)
                ev.defused = True
