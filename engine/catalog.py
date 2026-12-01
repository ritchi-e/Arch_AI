"""Versioned hardware, model and pricing catalogues.

Catalogues are loaded from ``data/`` (or ``ARCHSIM_DATA_DIR``) and can be
overridden per simulation via ``Catalog.with_overrides`` so that a project's
own pricing or hardware assumptions are used and recorded in the run snapshot.
"""
from __future__ import annotations

import copy
import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

DATA_DIR = Path(os.environ.get("ARCHSIM_DATA_DIR", Path(__file__).resolve().parents[1] / "data"))


def _deep_merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


class Catalog:
    def __init__(self, gpus: dict, models: dict, pricing: dict):
        self.gpus_doc = gpus
        self.models_doc = models
        self.pricing_doc = pricing

    @property
    def gpus(self) -> dict[str, dict]:
        return self.gpus_doc["items"]

    @property
    def self_hosted_models(self) -> dict[str, dict]:
        return self.models_doc["self_hosted"]

    @property
    def hosted_models(self) -> dict[str, dict]:
        return self.models_doc["hosted"]

    @property
    def precision_bytes(self) -> dict[str, float]:
        return self.models_doc["precision_bytes"]

    @property
    def instances(self) -> dict[str, dict]:
        return self.pricing_doc["instances"]

    @property
    def managed(self) -> dict[str, float]:
        return self.pricing_doc["managed"]

    @property
    def regions(self) -> dict[str, dict]:
        return self.pricing_doc["regions"]

    def gpu(self, name: str) -> dict:
        if name not in self.gpus:
            raise KeyError(f"unknown GPU model '{name}'. Known: {', '.join(sorted(self.gpus))}")
        return self.gpus[name]

    def versions(self) -> dict[str, str]:
        return {"gpus": self.gpus_doc.get("version", "?"), "llm_profiles": self.models_doc.get("version", "?"),
                "cloud_pricing": self.pricing_doc.get("version", "?")}

    def with_overrides(self, overrides: dict[str, Any] | None) -> "Catalog":
        if not overrides:
            return self
        return Catalog(
            _deep_merge(self.gpus_doc, {"items": overrides.get("gpus", {})}),
            _deep_merge(self.models_doc, {k: v for k, v in overrides.items() if k in ("self_hosted", "hosted")}),
            _deep_merge(self.pricing_doc, {k: v for k, v in overrides.items() if k in ("instances", "managed", "regions")}),
        )

    def to_dict(self) -> dict[str, Any]:
        return {"gpus": self.gpus_doc, "llm_profiles": self.models_doc, "cloud_pricing": self.pricing_doc}


@lru_cache(maxsize=1)
def default_catalog() -> Catalog:
    def load(rel: str) -> dict:
        with open(DATA_DIR / rel) as f:
            return json.load(f)

    return Catalog(load("hardware/gpus.json"), load("llm_profiles/models.json"), load("cloud_pricing/instances.json"))
