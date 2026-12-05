"""Camera-audited road-level checks on Shanghai GPS drives, with images withheld from decoding."""

import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

import geopandas as gpd
import pandas as pd
from shapely.geometry import LineString

from hmm_mm.baseline import nearest
from hmm_mm.graph import Edge, RoadGraph
from hmm_mm.hmm import match
from hmm_mm.preprocess import Fix, LocalPlane
from hmm_mm.report import write_report

ROOT = Path(__file__).resolve().parents[1]
PLANE = LocalPlane(121.5, 31.25)


def inputs(archive, folder):
    if hashlib.sha256(archive.read_bytes()).hexdigest() != "6e05d1dd05471b27a16f32d3a45837e08b8414a990cfd6c0776ff8be15ee50fc":
        raise ValueError("Unexpected Figshare data.zip")
    with ZipFile(archive) as z:
        for layer in ("osm", "route_trajectory"):
            for ext in ("shp", "shx", "dbf", "prj", "cpg"):
                z.extract(f"{layer}.{ext}", folder)
    roads = gpd.read_file(folder / "osm.shp")
    tracks = gpd.read_file(folder / "route_trajectory.shp")
    return roads, tracks


def build_graph(roads, track):
    # Select the corridor by GPS bounds, keeping the publisher's node IDs and direction field.
    x1, y1, x2, y2 = track.total_bounds
    edges, levels = [], {}
    for r in roads.cx[x1 - 0.01 : x2 + 0.01, y1 - 0.01 : y2 + 0.01].itertuples():
        line = LineString([PLANE.project(x, y) for x, y in r.geometry.coords])
        if not line.length:
            continue
        for forward in [True, False] if r.direction == "2" else [True]:
            eid = str(r.id) + ("+" if forward else "-")
            a, b = (r.snodeid, r.enodeid) if forward else (r.enodeid, r.snodeid)
            edges.append(Edge(eid, a, b, line if forward else line.reverse(), line.length))
            if r.bridge == 1 and r.layer >= 1:
                levels[eid] = "upper"
            elif r.bridge == 0 and r.layer == 0 and r.tunnel != "T":
                levels[eid] = "surface"
            else:
                levels[eid] = "other"
    return RoadGraph(edges), levels


def select_window(graph, levels, fixes):
    # Freeze the sample using geometry alone. Choose one sustained parallel ambiguity per drive.
    eligible = []
    for f in fixes:
        nearby = graph.candidates(f.x, f.y, 15)
        top = [c.bearing for c in nearby if levels[c.edge] == "upper"]
        low = [c.bearing for c in nearby if levels[c.edge] == "surface"]
        eligible.append(any(abs((a - b + 90) % 180 - 90) <= 20 for a in top for b in low))
    runs, current = [], []
    for i, good in enumerate(eligible):
        if not good or (current and fixes[i].time - fixes[current[-1]].time > 5):
            if current:
                runs.append(current)
            current = []
        if good:
            current.append(i)
    if current:
        runs.append(current)
    moving = [r for r in runs if len(r) >= 3 and fixes[r[0]].distance(fixes[r[-1]]) >= 30]
    return max(moving, key=lambda r: fixes[r[-1]].time - fixes[r[0]].time, default=[])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument(
        "--select-only", action="store_true", help="List image IDs before viewing predictions"
    )
    parser.add_argument("--reports", type=Path, help="Directory for offline HMM inspection pages")
    args = parser.parse_args()
    if args.reports:
        args.reports.mkdir(parents=True, exist_ok=True)
    roads, tracks = inputs(args.archive, ROOT / "data/output/shanghai")
    labels = (
        {}
        if args.select_only
        else json.loads((ROOT / "docs/assets/shanghai-labels.json").read_text())
    )
    report = []
    for name, track in tracks.groupby("routeid"):
        track = track.sort_values("timestamp")
        times = (
            pd.to_datetime(track.timestamp) - pd.to_datetime(track.timestamp.iloc[0])
        ).dt.total_seconds()
        fixes = [
            Fix(t, *PLANE.project(p.x, p.y)) for t, p in zip(times, track.geometry, strict=True)
        ]
        graph, levels = build_graph(roads, track)
        window = select_window(graph, levels, fixes)
        row = dict(route=name, fixes=len(fixes))
        if window:
            indices = [window[0], window[len(window) // 2], window[-1]]
            ids = [track.relation.iloc[i] for i in indices]
            row.update(images=ids, observation_indices=indices, window_points=len(window))
            if not args.select_only:
                mid = indices[1]
                row["label"] = labels[ids[1]]["level"]
                candidates = graph.candidates(fixes[mid].x, fixes[mid].y, 75)
                row["nearest_by_level_m"] = {
                    level: round(min(c.distance for c in candidates if levels[c.edge] == level), 2)
                    for level in ("upper", "surface")
                }
                for method, decoder in [("hmm", match), ("nearest", nearest)]:
                    result = decoder(graph, fixes)
                    if args.reports and method == "hmm":
                        write_report(args.reports / f"{name}.html", graph, fixes, result, 75,
                                     "Shanghai GPS from Huang Shengke, Figshare 21782267 (CC BY 4.0). "
                                     "Local road geometry © OpenStreetMap contributors (ODbL).",
                                     title="上海 · 轨迹匹配地图")
                    state = result.states[mid]
                    row[method] = levels[state.edge] if state else "unmatched"
                    row[method + "_edge"] = state.edge if state else None
                    if (
                        mid in result.tied_edges
                        and len({levels[e] for e in result.tied_edges[mid]}) > 1
                    ):
                        row[method] = "ambiguous"
        report.append(row)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
