"""Architecture patches: small, reviewable change sets applied to produce a NEW version."""
from __future__ import annotations

import copy
from typing import Any

from engine.graph.models import Architecture


class PatchError(ValueError):
    pass


def _set_path(d: dict, path: str, value: Any) -> None:
    keys = path.split(".")
    for k in keys[:-1]:
        d = d.setdefault(k, {})
    d[keys[-1]] = value


def _get_path(d: dict, path: str, default: Any = None) -> Any:
    for k in path.split("."):
        if not isinstance(d, dict) or k not in d:
            return default
        d = d[k]
    return d


def apply_patch(arch: Architecture, ops: list[dict[str, Any]]) -> Architecture:
    data = copy.deepcopy(arch.model_dump(mode="json"))
    nodes = {n["id"]: n for n in data["nodes"]}
    for op in ops:
        kind = op.get("op")
        if kind == "set_config":
            n = nodes.get(op["node_id"])
            if n is None:
                raise PatchError(f"unknown node {op['node_id']}")
            _set_path(n.setdefault(op.get("section", "config"), {}), op["path"], op["value"])
        elif kind == "add_node":
            node = op["node"]
            if node["id"] in nodes:
                raise PatchError(f"node {node['id']} already exists")
            data["nodes"].append(node)
            nodes[node["id"]] = node
        elif kind == "remove_node":
            data["nodes"] = [n for n in data["nodes"] if n["id"] != op["node_id"]]
            data["edges"] = [e for e in data["edges"] if op["node_id"] not in (e["source"], e["target"])]
            nodes.pop(op["node_id"], None)
        elif kind == "add_edge":
            data["edges"].append(op["edge"])
        elif kind == "remove_edge":
            data["edges"] = [e for e in data["edges"] if e["id"] != op["edge_id"]]
        elif kind == "set_edge_config":
            for e in data["edges"]:
                if e["id"] == op["edge_id"]:
                    _set_path(e.setdefault("config", {}), op["path"], op["value"])
                    break
            else:
                raise PatchError(f"unknown edge {op['edge_id']}")
        else:
            raise PatchError(f"unknown patch op {kind!r}")
    return Architecture(**data)


def describe_patch(ops: list[dict[str, Any]]) -> list[str]:
    out = []
    for op in ops:
        k = op.get("op")
        if k == "set_config":
            out.append(f"Set {op['node_id']}.{op.get('section', 'config')}.{op['path']} = {op['value']}")
        elif k == "add_node":
            out.append(f"Add {op['node']['type']} '{op['node']['id']}'")
        elif k == "add_edge":
            e = op["edge"]
            out.append(f"Connect {e['source']} -> {e['target']} ({e.get('type', 'http')})")
        elif k == "remove_edge":
            out.append(f"Remove edge {op['edge_id']}")
        elif k == "remove_node":
            out.append(f"Remove {op['node_id']}")
        elif k == "set_edge_config":
            out.append(f"Set edge {op['edge_id']}.{op['path']} = {op['value']}")
    return out
