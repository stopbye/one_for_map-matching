"""Whole-window comparison of two registered, directed corridor branches."""

import math
from dataclasses import dataclass
from itertools import pairwise

from hmm_mm.graph import Candidate, RoadGraph
from hmm_mm.hmm import DEFAULT_CONFIG, _observation_layer, _positions, _transition_target
from hmm_mm.routing import Router


@dataclass(frozen=True)
class Branch:
    name: str
    gates: tuple[Candidate, Candidate]
    exclusive_edges: frozenset[str]


def gate(graph, edge_id, fraction):
    edge = graph.edges[edge_id]
    point = edge.line.interpolate(fraction, normalized=True)
    return graph.project(edge, point.x, point.y)


def crossed_gates(spans, branch):
    index = 0
    for span in spans:
        if span.end <= span.start:
            continue
        last_offset = span.start
        for position in branch.gates[index:]:
            if span.edge != position.edge or not last_offset <= position.offset <= span.end:
                break
            index += 1
            last_offset = position.offset
    return index == len(branch.gates)


def classify_route(result, branches):
    if any(result.break_reasons[1:]):
        return None
    used = {s.edge for s in result.route if s.end > s.start}
    eligible = [branch.name for branch, other in (branches, branches[::-1])
                if not used.intersection(other.exclusive_edges) and crossed_gates(result.route, branch)]
    return eligible[0] if len(eligible) == 1 else None


class Corridor:
    def __init__(self, graph, branches):
        self.graph, self.branches = graph, branches
        if (branches[0].name == branches[1].name
                or branches[0].exclusive_edges & branches[1].exclusive_edges):
            raise ValueError("Provide two distinct branches with disjoint exclusive edges")
        self.routers = [Router(RoadGraph([e for e in graph.edges.values()
                                         if e.id not in other.exclusive_edges], graph.plane))
                        for other in branches[::-1]]

    def score(self, fixes, cfg=DEFAULT_CONFIG):
        nearby, positions = _positions(self.graph, fixes, cfg)
        if len(fixes) < 2 or not all(nearby):
            return dict.fromkeys(branch.name for branch in self.branches)
        observations = [_observation_layer(self.graph, fixes, nearby, positions, i, cfg)
                        for i in range(len(fixes))]
        legs = [(cfg.leg_limit(a, b), _transition_target(a, b, p.distance(q), cfg))
                for (a, b), (p, q) in zip(pairwise(fixes), pairwise(positions), strict=True)]
        return {branch.name: _branch_score(router, branch.gates, observations, legs, cfg.beta)
                for branch, router in zip(self.branches, self.routers, strict=True)}


def _ordered_distance(router, source, dest, gates, limit):
    # Require the original direction and along-edge position at each fixed section.
    distance = 0.0
    for a, b in pairwise((source, *gates, dest)):
        distance += router.connect(a, b, limit - distance)[0]
        if not math.isfinite(distance):
            break
    return distance


def _branch_score(router, gates, observations, legs, beta):
    def usable(layer):
        candidates, scores = layer
        return [(c, s) for c, s in zip(candidates, scores, strict=True)
                if c.edge in router.graph.edges]

    previous = {(candidate, 0): score for candidate, score in usable(observations[0])}
    log_beta = math.log(beta)
    stages = len(gates)
    for layer, (limit, chord) in zip(observations[1:], legs, strict=True):
        current = {}
        for dest, emission_score in usable(layer):
            for (source, progress), score in previous.items():
                for reached in range(progress, stages + 1):
                    distance = _ordered_distance(router, source, dest, gates[progress:reached], limit)
                    if math.isfinite(distance):
                        state = dest, reached
                        weight = score + emission_score - abs(distance - chord) / beta - log_beta
                        current[state] = max(current.get(state, -math.inf), weight)
        if not current:
            return None
        previous = current
    return max((score for (_, progress), score in previous.items() if progress == stages),
               default=None)
