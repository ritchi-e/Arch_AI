"""Recovery mechanisms: circuit breakers (retries live in Simulation.call)."""
from __future__ import annotations

from collections import deque

from engine.graph.models import CircuitBreakerConfig


class CircuitBreaker:
    def __init__(self, cfg: CircuitBreakerConfig):
        self.cfg = cfg
        self.state = "closed"
        self.window: deque[tuple[float, bool]] = deque()
        self.opened_at = 0.0
        self.trial_in_flight = False
        self.opens = 0

    def allow(self, now: float) -> bool:
        if self.state == "open":
            if now - self.opened_at >= self.cfg.open_duration_s:
                self.state = "half_open"
                self.trial_in_flight = False
            else:
                return False
        if self.state == "half_open":
            if self.trial_in_flight:
                return False
            self.trial_in_flight = True
        return True

    def record(self, now: float, ok: bool) -> str | None:
        """Record an outcome; returns 'opened'/'closed' on a state transition."""
        if self.state == "half_open":
            self.trial_in_flight = False
            if ok:
                self.state = "closed"
                self.window.clear()
                return "closed"
            self._open(now)
            return "opened"
        self.window.append((now, ok))
        while self.window and now - self.window[0][0] > self.cfg.window_s:
            self.window.popleft()
        if self.state == "closed" and len(self.window) >= self.cfg.min_requests:
            errs = sum(1 for _, o in self.window if not o)
            if errs / len(self.window) >= self.cfg.failure_threshold:
                self._open(now)
                return "opened"
        return None

    def _open(self, now: float) -> None:
        self.state = "open"
        self.opened_at = now
        self.opens += 1
        self.window.clear()
