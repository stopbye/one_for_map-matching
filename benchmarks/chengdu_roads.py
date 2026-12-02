"""Withheld road-name check on fresh vehicles, restricted to uniquely named corridors."""

import json
from collections import Counter
from dataclasses import replace

import pandas as pd
from chengdu import OUT, inputs
from shapely.geometry import Point
from shapely.ops import substring

from hmm_mm import match


def main():
    graph, _, tracks = inputs(216)
    source = next((OUT / "raw").glob("02*/*/*network.csv"))
    raw = pd.read_csv(source, usecols=["road", "from_node", "to_node", "polyline"])
    names = {}
    for i, r in raw.iterrows():
        eid = str(i + 1)
        if eid not in graph.edges:
            continue
        edge = graph.edges[eid]
        if (str(r.from_node), str(r.to_node)) != (edge.start, edge.end):
            raise ValueError("Road name join disagrees with graph endpoints")
        if pd.notna(r.road):
            names[eid] = str(r.road)
    counts = Counter()
    vehicles = 0
    for track in tracks[120:216]:
        result = match(graph, [replace(f, heading=None, speed_mps=None) for f in track[::2]])
        before = counts["eligible"]
        for j in range(1, len(result.states)):
            point = track[2 * j - 1]
            counts["hidden"] += 1
            candidates = graph.candidates(point.x, point.y, 30)
            labels = {names.get(c.edge) for c in candidates}
            # Blind weak label from withheld GPS. Reject unnamed and parallel named alternatives.
            if not candidates or candidates[0].distance > 10 or len(labels) != 1 or None in labels:
                continue
            counts["eligible"] += 1
            if result.break_reasons[j]:
                continue
            obs = Point(point.x, point.y)
            # Require a matching road name and proximity on the specific decoded interval.
            label = labels.pop()
            local = [
                substring(graph.edges[s.edge].line, s.start, s.end)
                for s in result.legs[j]
                if names.get(s.edge) == label
            ]
            state = result.states[j]
            if not result.legs[j] and names.get(state.edge) == label:
                local = [Point(state.x, state.y)]
            if any(obs.distance(piece) <= 30 for piece in local):
                counts["consistent"] += 1
        vehicles += counts["eligible"] > before
    output = dict(
        vehicles=96,
        vehicles_with_labels=vehicles,
        counts=counts,
        threshold=0.9,
        passed=counts["consistent"] >= 0.9 * counts["eligible"] and counts["eligible"] > 0,
    )
    print(output)
    (OUT / "road-name-check.json").write_text(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
