"""Graph traversal helpers: region resolution, grouping and dependency paths."""
from __future__ import annotations

import networkx as nx

from engine.graph.models import Architecture, EdgeType


def parent_chain(arch: Architecture, node_id: str) -> list[str]:
    by_id = arch.node_map()
    contains_parent = {e.target: e.source for e in arch.edges if e.type == EdgeType.contains}
    chain, cur, seen = [], node_id, set()
    while True:
        n = by_id.get(cur)
        if n is None:
            break
        p = n.parent_id or contains_parent.get(cur)
        if not p or p in seen:
            break
        seen.add(p)
        chain.append(p)
        cur = p
    return chain


def resolve_regions(arch: Architecture) -> dict[str, str | None]:
    """Region of each component: own metadata/config region, else nearest ancestor's."""
    by_id = arch.node_map()

    def own(nid: str) -> str | None:
        n = by_id[nid]
        return n.metadata.get("region") or (n.config.get("region") if isinstance(n.config, dict) else None)

    out: dict[str, str | None] = {}
    for n in arch.nodes:
        r = own(n.id)
        if not r:
            for p in parent_chain(arch, n.id):
                r = own(p)
                if r:
                    break
        out[n.id] = r
    return out


def resolve_zones(arch: Architecture) -> dict[str, str | None]:
    by_id = arch.node_map()
    out: dict[str, str | None] = {}
    for n in arch.nodes:
        z = n.metadata.get("availability_zone")
        if not z:
            for p in parent_chain(arch, n.id):
                if by_id[p].type == "availability_zone":
                    z = by_id[p].config.get("zone", p)
                    break
        out[n.id] = z
    return out


def request_graph(arch: Architecture) -> nx.DiGraph:
    g = nx.DiGraph()
    for n in arch.nodes:
        g.add_node(n.id, type=n.type)
    for e in arch.edges:
        if e.type != EdgeType.contains:
            g.add_edge(e.source, e.target, id=e.id, type=e.type.value)
    return g


def dependents(arch: Architecture, node_id: str) -> set[str]:
    """Components whose requests transitively depend on node_id."""
    return nx.ancestors(request_graph(arch), node_id)
