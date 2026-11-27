"""Sample truth paths are specified independently of the matching and routing code."""

import json
import random
from bisect import bisect_right
from itertools import accumulate, pairwise

from hmm_mm.preprocess import Fix
from hmm_mm.routing import Span


def scenarios(graph, sample):
    for spec in json.loads((sample/"routes.json").read_text()):
        edges = [graph.edges[e] for e in spec["edges"]]
        if any(a.end != b.start for a, b in pairwise(edges)):
            raise ValueError("Disconnected truth path")
        spans = [Span(e.id, 0, e.length) for e in edges]
        spans[0] = Span(edges[0].id, spec["start_m"], edges[0].length)
        spans[-1] = Span(edges[-1].id, 0, spec["end_m"])
        cumulative = list(accumulate((s.end-s.start for s in spans), initial=0.0))
        rng = random.Random(spec["seed"])
        ticks = []
        duration = spec["duration_s"]
        for t in range(duration+1):
            distance = cumulative[-1]*t/duration
            i = min(len(edges)-1, bisect_right(cumulative, distance)-1)
            offset = spans[i].start + distance-cumulative[i]
            geom = edges[i].line.interpolate(offset/edges[i].length, normalized=True)
            ticks.append((t, geom.x, geom.y, rng.gauss(0, 1), rng.gauss(0, 1), edges[i].id))
        yield spec["name"], spans, ticks


def degrade(ticks, sigma, interval):
    sampled = ticks[::interval]
    if sampled[-1][0] != ticks[-1][0]:
        sampled.append(ticks[-1])
    return ([Fix(t, x+sigma*dx, y+sigma*dy) for t, x, y, dx, dy, _ in sampled],
            [row[-1] for row in sampled])
