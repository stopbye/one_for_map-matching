"""Masked-observation benchmark on the local Chengdu archive. No vehicle IDs are exported."""

import hashlib
import json
from collections import Counter
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import shapely
from shapely.geometry import LineString, Point
from shapely.ops import substring

from hmm_mm import Config, Edge, Fix, LocalPlane, RoadGraph, match

OUT = Path(__file__).resolve().parents[1] / "data/output/chengdu"
START = pd.Timestamp("2022-06-24 20:00")
PLANE = LocalPlane(104.07, 30.66)
CONFIGS = {
    "default": Config(),
    "receiver_course": Config(),
    "tight": Config(radius=50, sigma=9),
    "long_gap": Config(max_route=5000, detour_slack=180),
}
# Freeze the proxy acceptance rule before decoding either vehicle split.
TARGET = 0.90


def archive_inputs():
    root = OUT / "raw"
    parquet = next(root.glob("01*/pythonProject/*.c000"), None)
    if parquet is None:
        raise SystemExit(f"Place the local archive at {root / '01*/pythonProject/*.c000'}.")
    return parquet, parquet.with_name("network_link_converted.geojson")


def inputs(limit=120):
    parquet, network = archive_inputs()
    chunks = []
    for batch in pq.ParquetFile(parquet).iter_batches(
        columns=["numbers", "gnss_time", "lon", "lat", "vec", "direction"]
    ):
        frame = batch.to_pandas()
        chunks.append(
            frame[
                frame.gnss_time.between(START, START + pd.Timedelta(minutes=30), inclusive="left")
            ]
        )
    frame = (
        pd.concat(chunks)
        .dropna(subset=["numbers", "gnss_time", "lon", "lat"])
        .drop_duplicates(["numbers", "gnss_time"])
    )
    groups = frame.sort_values("gnss_time").groupby("numbers")
    sizes = groups.size()
    ids = sorted(sizes[sizes >= 10].index, key=lambda v: hashlib.sha256(str(v).encode()).digest())
    tracks = [
        [
            Fix(
                (t - START).total_seconds(),
                *PLANE.project(x, y),
                h if speed >= 10 and 0 <= h < 360 else None,
                speed / 3.6,
            )
            for t, x, y, speed, h in groups.get_group(v)[
                ["gnss_time", "lon", "lat", "vec", "direction"]
            ].itertuples(index=False, name=None)
        ]
        for v in ids[:limit]
    ]
    edges = []
    for f in json.loads(network.read_bytes())["features"]:
        r = f["properties"]
        line = LineString([PLANE.project(*p[:2]) for p in f["geometry"]["coordinates"]])
        if line.length:
            edges.append(
                Edge(str(r["link_id"]), str(r["from_node"]), str(r["to_node"]), line, line.length)
            )
    return RoadGraph(edges, PLANE), edges, tracks


def score(graph, track, distances, config, receiver_course, measured_speed=False):
    # Mask odd-index fixes, then measure distance to the traversed interval between retained fixes.
    observed = track[::2]
    observed = [
        replace(
            f,
            heading=f.heading if receiver_course else None,
            speed_mps=f.speed_mps if measured_speed else None,
        )
        for f in observed
    ]
    result = match(graph, observed, config)
    counts = Counter()
    for j in range(1, len(result.states)):
        i = 2 * j - 1
        obs = Point(track[i].x, track[i].y)
        counts["all"] += 1
        inside = distances[i] <= 75
        counts["in_scope"] += int(inside)
        counts["geometric_ceiling"] += int(distances[i] <= 30)
        if result.break_reasons[j] or not result.states[j]:
            continue
        pieces = [substring(graph.edges[s.edge].line, s.start, s.end) for s in result.legs[j]]
        d = min(
            (obs.distance(g) for g in pieces),
            default=obs.distance(Point(result.states[j].x, result.states[j].y)),
        )
        if d <= 30:
            counts["hits"] += 1
            counts["in_scope_hits"] += int(inside)
    return counts


def main():
    graph, edges, tracks = inputs()
    lines = np.array([e.line for e in edges])
    tree = shapely.STRtree(lines)
    xmin, ymin, xmax, ymax = shapely.total_bounds(lines)
    distances = []
    misses = Counter()
    for k, track in enumerate(tracks):
        pts = shapely.points([(f.x, f.y) for f in track])
        dist = shapely.distance(pts, lines[tree.nearest(pts)])
        distances.append(dist)
        if k < 24:
            for f, d in zip(track, dist, strict=True):
                if d > 75:
                    outside = not (xmin <= f.x <= xmax and ymin <= f.y <= ymax)
                    misses["outside_bbox" if outside else "inside_bbox"] += 1
                    misses["over_1km"] += int(d > 1000)

    # Exclude the previously inspected 24 vehicles. Rank configurations only on development vehicles.
    def evaluate(indices, names):
        result = {}
        for name in names:
            counts = Counter()
            for k in indices:
                counts.update(
                    score(graph, tracks[k], distances[k], CONFIGS[name], name == "receiver_course")
                )
            result[name] = dict(counts)
            print(name, dict(counts), flush=True)
        return result

    dev = evaluate(range(24, 72), CONFIGS)
    best = max(dev, key=lambda name: dev[name]["in_scope_hits"])
    test = evaluate(range(72, 120), dict.fromkeys(["default", best]))
    row = test[best]
    summary = dict(
        first_batch_misses=misses,
        development=dev,
        selected=best,
        test=test,
        proxy_threshold=TARGET,
        proxy_pass=row["in_scope_hits"] / row["in_scope"] >= TARGET,
        vehicles_per_split=48,
        tolerance_m=30,
    )
    (OUT / "masked-course-evaluation.json").write_text(json.dumps(summary, indent=2))
    print(summary, flush=True)


if __name__ == "__main__":
    main()
