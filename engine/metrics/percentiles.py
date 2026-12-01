"""Percentile and summary helpers (dependency free)."""
from __future__ import annotations

import math
import random
from typing import Iterable, Sequence


def percentile(sorted_values: Sequence[float], q: float) -> float:
    """Linear-interpolated percentile of pre-sorted data, q in [0, 100]."""
    n = len(sorted_values)
    if n == 0:
        return 0.0
    if n == 1:
        return float(sorted_values[0])
    pos = (q / 100.0) * (n - 1)
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return float(sorted_values[lo])
    return float(sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo))


def summarize(values: Iterable[float], scale: float = 1.0) -> dict[str, float]:
    vals = sorted(v * scale for v in values)
    if not vals:
        return {"count": 0, "mean": 0.0, "p50": 0.0, "p90": 0.0, "p95": 0.0, "p99": 0.0, "max": 0.0, "min": 0.0}
    return {
        "count": len(vals),
        "mean": sum(vals) / len(vals),
        "min": vals[0],
        "p50": percentile(vals, 50),
        "p90": percentile(vals, 90),
        "p95": percentile(vals, 95),
        "p99": percentile(vals, 99),
        "max": vals[-1],
    }


class Reservoir:
    """Fixed-size uniform reservoir sample (Algorithm R) with a deterministic RNG."""

    def __init__(self, size: int = 50_000, seed: int = 0):
        self.size = size
        self.values: list[float] = []
        self.seen = 0
        self._rng = random.Random(seed)

    def add(self, v: float) -> None:
        self.seen += 1
        if len(self.values) < self.size:
            self.values.append(v)
        else:
            j = self._rng.randrange(self.seen)
            if j < self.size:
                self.values[j] = v


def mean_ci95(samples: Sequence[float]) -> dict[str, float]:
    """Mean and 95% confidence interval using Student's t for small n."""
    n = len(samples)
    if n == 0:
        return {"mean": 0.0, "low": 0.0, "high": 0.0, "std": 0.0, "n": 0}
    m = sum(samples) / n
    if n == 1:
        return {"mean": m, "low": m, "high": m, "std": 0.0, "n": 1}
    var = sum((x - m) ** 2 for x in samples) / (n - 1)
    sd = math.sqrt(var)
    t_table = {2: 12.706, 3: 4.303, 4: 3.182, 5: 2.776, 6: 2.571, 7: 2.447, 8: 2.365, 9: 2.306, 10: 2.262,
               15: 2.145, 20: 2.093, 30: 2.045}
    t = 1.96
    for k in sorted(t_table):
        if n <= k:
            t = t_table[k]
            break
    half = t * sd / math.sqrt(n)
    return {"mean": m, "low": m - half, "high": m + half, "std": sd, "n": n}
