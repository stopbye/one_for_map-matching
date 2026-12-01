"""Regenerate the offline replay from real decoder outputs on controlled trajectories."""
import json
import math
from pathlib import Path

from shapely.geometry import LineString
from shapely.ops import substring

from hmm_mm.baseline import nearest
from hmm_mm.graph import Edge, RoadGraph
from hmm_mm.hmm import Config, match
from hmm_mm.preprocess import Fix


def motion_cases():
    arc = [(3.5*math.cos(i*math.pi/6), 3.5*math.sin(i*math.pi/6)) for i in range(7)]
    straight = [(i, 0) for i in range(7)]
    jitter = [(x, 0) for x in [3, 4, 2, 4, 2, 3, 3]]
    for name, coords, samples, truth in [
        ("Slow bend", arc, arc, arc),
        ("Slow straight", straight, straight, straight),
        ("Parked with jitter", straight, jitter, [(3, 0)]*7),
    ]:
        line = LineString(coords)
        graph = RoadGraph([Edge("out", "a", "b", line, line.length),
                           Edge("back", "b", "a", line.reverse(), line.length)])
        yield name, graph, [Fix(i, *xy) for i, xy in enumerate(samples)], truth


def frames(graph, result):
    # Follow routed edge intervals, including detours. Lines between snaps can hide them.
    rows = []
    distance = 0.0
    for state, leg in zip(result.states, result.legs, strict=True):
        paths = []
        for span in leg:
            edge = graph.edges[span.edge]
            part = substring(edge.line, span.start/edge.length, span.end/edge.length,
                             normalized=True)
            paths.append([[round(x, 6), round(y, 6)] for x, y in part.coords])
            distance += span.end-span.start
        rows.append(dict(snap=[state.x, state.y], paths=paths, meters=round(distance, 3)))
    return rows


def main():
    cases = []
    for name, graph, fixes, truth in motion_cases():
        methods = {"HMM": match(graph, fixes),
                   "Anchor off": match(graph, fixes, Config(anchor_stops=False)),
                   "Nearest": nearest(graph, fixes)}
        cases.append(dict(name=name, road=list(graph.edges["out"].line.coords),
                          gps=[(f.x, f.y) for f in fixes], truth=truth,
                          methods={k: frames(graph, v) for k, v in methods.items()}))
    target = Path(__file__).resolve().parents[1]/"docs"/"assets"/"motion-cases.js"
    target.write_text("const cases = " + json.dumps(cases) + ";\n", encoding="utf-8")


if __name__ == "__main__":
    main()
