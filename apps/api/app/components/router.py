from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from engine.components import registry
from engine.graph.models import EdgeType

router = APIRouter(prefix="/components", tags=["components"])


@router.get("/catalog")
def catalog():
    return {"categories": registry.CATEGORIES, "edge_types": [e.value for e in EdgeType],
            "components": registry.catalog()}


@router.get("/catalog/{component_type}")
def component(component_type: str):
    try:
        return registry.get(component_type).describe()
    except KeyError:
        raise HTTPException(404, "unknown component type")


class ValidateIn(BaseModel):
    type: str
    config: dict[str, Any] = {}


@router.post("/validate")
def validate(body: ValidateIn):
    if not registry.has(body.type):
        return {"valid": False, "errors": [f"unknown component type {body.type}"]}
    cls = registry.get(body.type)
    errs = cls.validate_config(body.config)
    return {"valid": not errs, "errors": errs,
            "normalized": cls.parse_config(body.config).model_dump(mode="json") if not errs else None}
