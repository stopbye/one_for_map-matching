"""Bounded Dijkstra and directed distances between linear-referenced projections."""

import heapq
import math
from collections import OrderedDict
from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class Span:
    edge: str
    start: float
    end: float


class Router:
    def __init__(self, graph, optimized=True, cache_size=4096):
        self.graph = graph
        self.optimized = optimized
        self.cache_size = cache_size
        self.cache = OrderedDict()
        self.searches = self.hits = 0

    def _search(self, source, target, limit, excluded=None):
        self.searches += 1
        queue = [(0.0, source)]
        costs, parent = {source: 0.0}, {}
        while queue:
            cost, node = heapq.heappop(queue)
            if costs[node] < cost:
                continue
            if node == target:
                path = []
                while node != source:
                    edge = parent[node]
                    path.append(edge.id)
                    node = edge.start
                return cost, tuple(reversed(path))
            for edge in self.graph.adj.get(node, ()):
                if edge.id == excluded:
                    continue
                new = cost + edge.length
                if new <= limit and new < costs.get(edge.end, math.inf):
                    costs[edge.end] = new
                    parent[edge.end] = edge
                    heapq.heappush(queue, (new, edge.end))
        return math.inf, ()

    def nodes(self, source, target, limit=math.inf):
        if limit < 0:
            return math.inf, ()
        if source == target:
            return 0.0, ()
        key = source, target
        if self.optimized and key in self.cache:
            distance, path, searched_to = self.cache[key]
            if math.isfinite(distance) or searched_to >= limit:
                self.cache.move_to_end(key)
                self.hits += 1
                return (distance, path) if distance <= limit else (math.inf, ())
        bound = limit if self.optimized else math.inf
        distance, path = self._search(source, target, bound)
        if self.optimized and self.cache_size:
            self.cache[key] = distance, path, bound
            self.cache.move_to_end(key)
            if len(self.cache) > self.cache_size:
                self.cache.popitem(last=False)
        return (distance, path) if distance <= limit else (math.inf, ())

    def layer_distance(self, previous, current, limit):
        """Share one bounded distance search across destination candidates in a dense layer."""
        if not self.optimized or len(previous) * len(current) < 64:
            return lambda a, b: self.connect(a, b, limit)[0]
        targets = {self.graph.edges[c.edge].start for c in current}
        distances = {}

        def distance(a, b):
            if a.edge == b.edge and a.offset <= b.offset:
                length = b.offset - a.offset
                return length if length <= limit else math.inf
            first, last = self.graph.edges[a.edge], self.graph.edges[b.edge]
            tails = first.length - a.offset + b.offset
            if tails > limit:
                return math.inf
            if first.end == last.start:
                return tails
            if first.end not in distances:
                # Viterbi needs lengths only. Reconstruct edge intervals after backtracking.
                costs = {first.end: 0.0}
                queue = [(0.0, first.end)]
                pending = targets.copy()
                while queue and pending:
                    cost, node = heapq.heappop(queue)
                    if cost > costs[node]:
                        continue
                    pending.discard(node)
                    for edge in self.graph.adj.get(node, ()):
                        new = cost + edge.length
                        if new <= limit and new < costs.get(edge.end, math.inf):
                            costs[edge.end] = new
                            heapq.heappush(queue, (new, edge.end))
                distances[first.end] = {t: costs[t] for t in targets if t in costs}
            middle = distances[first.end].get(last.start, math.inf)
            return tails + middle if middle <= limit - tails else math.inf

        return distance

    def connect(self, a, b, limit=math.inf, spans=False):
        """Return distance and optionally the exact directed edge intervals traversed."""
        if a.edge == b.edge and a.offset <= b.offset:
            length = b.offset-a.offset
            if length > limit:
                return math.inf, ()
            return length, (Span(a.edge, a.offset, b.offset),) if spans else ()
        first, last = self.graph.edges[a.edge], self.graph.edges[b.edge]
        tails = first.length-a.offset + b.offset
        middle, path = self.nodes(first.end, last.start, limit-tails)
        if not math.isfinite(middle):
            return math.inf, ()
        if not spans:
            return tails+middle, ()
        parts = [Span(a.edge, a.offset, first.length)]
        parts.extend(Span(e, 0.0, self.graph.edges[e].length) for e in path)
        parts.append(Span(b.edge, 0.0, b.offset))
        return tails+middle, tuple(s for s in parts if s.end > s.start)


@dataclass
class Match:
    states: list
    segments: list
    legs: list  # One tuple of routed spans per arrival fix, empty at a break.
    break_reasons: list = field(default_factory=list)
    tied_edges: dict[int, list[str]] = field(default_factory=dict)

    road_margins: dict[int, float | None] = field(default_factory=dict)

    @property
    def route(self):
        return [span for leg in self.legs for span in leg]


def reconstruct(states, starts, fixes, router, limit_for, leg_limit=None):
    segments, legs, reasons = [], [], []
    segment = -1
    for i, state in enumerate(states):
        parts = ()
        reason = None
        if state is None:
            segments.append(None)
            reason = "no_candidate"
        else:
            if i == 0 or states[i-1] is None:
                reason = "start" if i == 0 else "after_gap"
            else:
                before, after = fixes[i-1], fixes[i]
                spatial = limit_for(before.distance(after))
                limit = leg_limit(before, after) if leg_limit else spatial
                distance, parts = router.connect(states[i-1], state, limit, spans=True)
                if not math.isfinite(distance):
                    reason = "no_route_within_budget"
                    # Attribute a break to time only when relaxing that constraint restores a route.
                    if limit < spatial and math.isfinite(router.connect(states[i-1], state, spatial)[0]):
                        reason = "speed_limit"
                elif i in starts:
                    reason, parts = "restart", ()
            if reason:
                segment += 1
            segments.append(segment)
        legs.append(parts)
        reasons.append(reason)
    return Match(states, segments, legs, reasons)
