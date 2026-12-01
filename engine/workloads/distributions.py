"""Seeded sampling for ``Distribution`` specs.

All randomness in a simulation flows through ``Sampler`` instances derived from
the run seed, so a (seed, architecture, config) triple is fully reproducible.
"""
from __future__ import annotations

import math
import random
from typing import Any

from engine.graph.models import Distribution


def as_distribution(value: Any) -> Distribution:
    if isinstance(value, Distribution):
        return value
    if isinstance(value, (int, float)):
        return Distribution.const(float(value))
    if isinstance(value, dict):
        return Distribution(**value)
    raise TypeError(f"cannot interpret {value!r} as a distribution")


class Sampler:
    def __init__(self, seed: int | str):
        self.seed = seed
        self.rng = random.Random(seed)

    def child(self, name: str) -> "Sampler":
        # Derive an independent, stable stream per component so adding a node
        # does not perturb the random sequence seen by the others.
        return Sampler(f"{self.seed}:{name}")

    def random(self) -> float:
        return self.rng.random()

    def choice_weighted(self, items: list, weights: list[float]):
        total = sum(weights)
        if total <= 0:
            return self.rng.choice(items)
        r = self.rng.random() * total
        acc = 0.0
        for it, w in zip(items, weights):
            acc += w
            if r <= acc:
                return it
        return items[-1]

    def expovariate(self, rate: float) -> float:
        return self.rng.expovariate(rate)

    def sample(self, dist: Distribution | float | dict) -> float:
        d = as_distribution(dist)
        t = d.type
        if t == "constant":
            v = d.mean
        elif t == "exponential":
            v = self.rng.expovariate(1.0 / d.mean) if d.mean > 0 else 0.0
        elif t == "normal":
            v = self.rng.gauss(d.mean, d.mean * d.cv)
        elif t == "lognormal":
            if d.mean <= 0:
                v = 0.0
            elif d.cv <= 0:
                v = d.mean
            else:
                sigma2 = math.log(1 + d.cv**2)
                mu = math.log(d.mean) - sigma2 / 2
                v = self.rng.lognormvariate(mu, math.sqrt(sigma2))
        elif t == "uniform":
            v = self.rng.uniform(d.min or 0.0, d.max or 0.0)
        elif t == "empirical":
            v = self.rng.choice(d.samples or [0.0])
        else:  # pragma: no cover - guarded by the model
            raise ValueError(t)
        if d.min is not None and t != "uniform":
            v = max(v, d.min)
        if d.max is not None and t != "uniform":
            v = min(v, d.max)
        return max(0.0, v)
