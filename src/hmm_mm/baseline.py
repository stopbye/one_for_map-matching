"""Independent nearest projections, with the common route reconstruction for scoring."""

from .hmm import DEFAULT_CONFIG
from .routing import Router, reconstruct


def nearest(graph, fixes, cfg=DEFAULT_CONFIG):
    states = []
    for fix in fixes:
        candidates = graph.candidates(fix.x, fix.y, cfg.radius)
        states.append(candidates[0] if candidates else None)
    return reconstruct(states, set(), fixes, Router(graph), cfg.limit, cfg.leg_limit)
