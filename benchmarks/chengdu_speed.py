"""Check receiver-speed fusion on unused vehicles after tuning only on the development split."""

import json
from collections import Counter

import numpy as np
import shapely
from chengdu import CONFIGS, OUT, inputs, score


def main():
    graph, edges, tracks = inputs(312)
    lines = np.array([e.line for e in edges])
    tree = shapely.STRtree(lines)

    def evaluate(indices, methods):
        sums = {m: Counter() for m in methods}
        for k in indices:
            t = tracks[k]
            points = shapely.points([(f.x, f.y) for f in t])
            d = shapely.distance(points, lines[tree.nearest(points)])
            for m in methods:
                sums[m].update(
                    score(graph, t, d, CONFIGS["default"], m == "speed_course", m != "default")
                )
        return sums

    dev = evaluate(range(24, 72), ["default", "speed", "speed_course"])
    chosen = max(dev, key=lambda m: dev[m]["in_scope_hits"])
    fresh = evaluate(range(216, 312), list(dict.fromkeys(["default", chosen])))
    result = dict(development=dev, selected=chosen, fresh_test=fresh, vehicles=96)
    (OUT / "speed-evaluation.json").write_text(json.dumps(result, indent=2))
    print(result)


if __name__ == "__main__":
    main()
