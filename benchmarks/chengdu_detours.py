"""Diagnose masked Chengdu fixes and test bounded detours without using hidden fixes for selection."""

import csv
import json
import math
from collections import Counter, defaultdict
from dataclasses import replace

import matplotlib.pyplot as plt
import numpy as np
import shapely
from chengdu import OUT, PLANE, inputs
from matplotlib.collections import LineCollection
from shapely.geometry import Point
from shapely.ops import substring

from hmm_mm import Config, match
from hmm_mm.routing import Router, Span


def pieces(graph, leg, state):
    return [substring(graph.edges[s.edge].line, s.start, s.end) for s in leg] or [
        Point(state.x, state.y)
    ]


def detours(router, a, b, leg, budget):
    # Exclude one fork exit at a time, preserving both decoded endpoint projections.
    graph = router.graph
    first, last = graph.edges[a.edge], graph.edges[b.edge]
    tails = first.length - a.offset + b.offset
    if not leg or (a.edge == b.edge and a.offset <= b.offset) or tails > budget:
        return []
    mids = [s.edge for s in leg if s.edge not in (a.edge, b.edge)]
    forks = [eid for eid in mids if len(graph.adj[graph.edges[eid].start]) > 1]
    routes = {}
    for ix in np.linspace(0, len(forks) - 1, min(6, len(forks)), dtype=int):
        length, path = router._search(first.end, last.start, budget - tails, excluded=forks[ix])
        if not math.isfinite(length) or path in routes:
            continue
        spans = [
            Span(a.edge, a.offset, first.length),
            *(Span(e, 0, graph.edges[e].length) for e in path),
            Span(b.edge, 0, b.offset),
        ]
        routes[path] = tuple(s for s in spans if s.end > s.start)
    return list(routes.values())


def coverage(graph, tracks, lines, tree):
    cells = defaultdict(set)
    exits, entries = [], []
    for k, t in enumerate(tracks):
        xy = np.array([(f.x, f.y) for f in t])
        pts = shapely.points(xy)
        missing = shapely.distance(pts, lines[tree.nearest(pts)]) > 75
        for i, (x, y) in enumerate(xy):
            if missing[i]:
                cells[(math.floor(x / 500), math.floor(y / 500))].add(k)
            if i and missing[i] != missing[i - 1]:
                (exits if missing[i] else entries).append((x, y))
    with (OUT / "coverage-cells.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["center_lon", "center_lat", "distinct_vehicles"])
        for (x, y), vehicles in sorted(cells.items(), key=lambda c: -len(c[1])):
            w.writerow([*PLANE.inverse(x * 500 + 250, y * 500 + 250), len(vehicles)])
    fig, ax = plt.subplots(figsize=(10, 8))
    ax.add_collection(
        LineCollection(
            [np.asarray(line.coords) / 1000 for line in lines[::8]],
            colors="#b5c1bd",
            linewidths=0.35,
        )
    )
    repeated = [(x / 2 + 0.25, y / 2 + 0.25, len(v)) for (x, y), v in cells.items() if len(v) >= 2]
    if repeated:
        x, y, n = zip(*repeated, strict=True)
        fig.colorbar(
            ax.scatter(x, y, c=n, s=15, cmap="plasma"),
            ax=ax,
            label="Distinct vehicles per 500 m cell",
        )
    for pts, marker, color, name in [
        (entries, "^", "#077966", "Re-entry"),
        (exits, "x", "#b44c30", "Exit"),
    ]:
        if pts:
            xy = np.array(pts) / 1000
            ax.scatter(*xy.T, s=18, marker=marker, color=color, label=name)
    ax.autoscale()
    ax.set_aspect("equal")
    ax.legend()
    ax.set(
        xlabel="East (km)",
        ylabel="North (km)",
        title="Chengdu road coverage and repeated off-network observations",
    )
    fig.savefig(OUT / "coverage.png", dpi=160, bbox_inches="tight")
    plt.close(fig)
    return dict(
        sampled_vehicles=len(tracks),
        exits=len(exits),
        entries=len(entries),
        repeated_cells=len(repeated),
    )


def main():
    graph, edges, tracks = inputs(360)
    lines = np.array([e.line for e in edges])
    tree = shapely.STRtree(lines)
    summary = {"coverage": coverage(graph, tracks, lines, tree)}
    cfg = Config()
    illustrated = False
    for split, ids in [("audit", range(72, 120)), ("fresh", range(312, 360))]:
        counts = Counter()
        cases = []
        for k in ids:
            t = tracks[k]
            fixes = [replace(f, heading=None, speed_mps=None) for f in t[::2]]
            result = match(graph, fixes)
            router = Router(graph)
            for j, leg in enumerate(result.legs):
                if j == 0:
                    continue
                mid = t[2 * j - 1]
                p = Point(mid.x, mid.y)
                near = p.distance(lines[tree.nearest(p)])
                if near > 75:
                    continue
                counts["scope"] += 1
                if result.break_reasons[j]:
                    continue
                a, b = result.states[j - 1 : j + 1]
                base = pieces(graph, leg, b)
                d = min(p.distance(line) for line in base)
                hit = d <= 30
                counts["baseline_hits"] += hit
                budget = cfg.leg_limit(fixes[j - 1], fixes[j])
                alternatives = detours(router, a, b, leg, budget)
                opts = [base, *[pieces(graph, v, b) for v in alternatives]]
                errors = [min(p.distance(line) for line in path) for path in opts]
                # Test a fixed choice rule using only endpoint speeds and elapsed time.
                f, h = t[2 * j - 2], t[2 * j]
                lengths = [sum(line.length for line in path) for path in opts]
                choice = 0
                if (
                    all(
                        v is not None and 0 <= v <= cfg.max_speed_mps
                        for v in (f.speed_mps, h.speed_mps)
                    )
                    and h.time - f.time <= 120
                ):
                    target = max(f.distance(h), (f.speed_mps + h.speed_mps) * (h.time - f.time) / 2)
                    choice = min(range(len(opts)), key=lambda v: abs(lengths[v] - target))
                counts["chosen_hits"] += errors[choice] <= 30
                counts["gained"] += int(not hit and errors[choice] <= 30)
                counts["lost"] += int(hit and errors[choice] > 30)
                if hit or near > 30:
                    continue
                # Oracle diagnostic only: force a waypoint near the withheld fix.
                candidates = graph.candidates(mid.x, mid.y, 30)

                if min(errors) <= 30:
                    label = "blind_alternative_available"
                elif any(
                    router.connect(a, c, budget)[0] + router.connect(c, b, budget)[0] <= budget
                    for c in candidates
                ):
                    label = "waypoint_feasible_fixed_endpoints"
                else:
                    starts = graph.candidates(f.x, f.y, 75)
                    ends = graph.candidates(h.x, h.y, 75)
                    # Minimize the two directed legs independently for each midpoint candidate.
                    possible = any(
                        min((router.connect(u, c, budget)[0] for u in starts), default=math.inf)
                        + min((router.connect(c, v, budget)[0] for v in ends), default=math.inf)
                        <= budget
                        for c in candidates
                    )
                    label = (
                        "different_endpoints_required" if possible else "no_witness_under_budget"
                    )
                counts[label] += 1
                cases.append(
                    dict(
                        vehicle=k,
                        interval=j,
                        category=label,
                        baseline_m=round(d, 1),
                        best_alternative_m=round(min(errors), 1),
                    )
                )
                if not illustrated and label == "blind_alternative_available":
                    fig, ax = plt.subplots(figsize=(8, 6))
                    for ix, color, name in [
                        (0, "#bc572d", "Shortest route"),
                        (int(np.argmin(errors)), "#057361", "Alternative"),
                    ]:
                        for n, line in enumerate(opts[ix]):
                            ax.plot(
                                *line.xy,
                                color=color,
                                lw=3,
                                alpha=0.75,
                                label=name if n == 0 else None,
                            )
                    ax.scatter([f.x, h.x], [f.y, h.y], color="black", label="Retained GPS")
                    ax.scatter(
                        mid.x, mid.y, marker="*", s=170, color="#d48e00", label="Withheld GPS"
                    )
                    ax.set_aspect("equal")
                    ax.legend()
                    ax.set_title("Two routes between the same observations")
                    ax.set(xlabel="East (m)", ylabel="North (m)")
                    fig.savefig(OUT / "detour-case.png", dpi=150, bbox_inches="tight")
                    plt.close(fig)
                    illustrated = True
        summary[split] = dict(counts)
        (OUT / f"detour-{split}-cases.json").write_text(json.dumps(cases, indent=2))
        print(split, counts, flush=True)
    (OUT / "detour-audit.json").write_text(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
