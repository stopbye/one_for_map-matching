"""Three-way Seattle route benchmark. The input cache is downloaded on first use."""

import argparse
import csv
import hashlib
import json
import sys
from collections import Counter, defaultdict
from dataclasses import asdict
from datetime import datetime
from importlib.metadata import version
from io import TextIOWrapper
from itertools import groupby, pairwise
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

from shapely import from_wkt, prepare
from shapely.geometry import LineString

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hmm_mm.baseline import nearest  # noqa: E402
from hmm_mm.graph import Edge, RoadGraph  # noqa: E402
from hmm_mm.hmm import Config, match  # noqa: E402
from hmm_mm.preprocess import Fix, LocalPlane  # noqa: E402

BASE = "https://www.microsoft.com/en-us/research/wp-content/uploads/2017/07/"
HASHES = {
    "gps_data.txt": "d68a05a15564d961c0a0a4f2e905362e9dd86772ece98cc0b6835cf41d705bf6",
    "ground_truth_route.txt": "539c380d20e11d71bbf4ad14d54e0377fd583ed545546fdfc9a910e3f7ea1ef9",
    "road_network.zip": "6e561e0bb347f463244718cc60a1ae6720de3eaad88bd12d0474d7707d71ccaa",
}


def fetch(folder):
    folder.mkdir(parents=True, exist_ok=True)
    for name, expected in HASHES.items():
        path = folder / name
        if path.exists():
            data = path.read_bytes()
        else:
            with urlopen(BASE + name, timeout=120) as response:
                data = response.read()
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f"Checksum mismatch for {path}")
        if not path.exists():
            path.write_bytes(data)


def read_data(folder, interval, stitch=True):
    with (folder / "gps_data.txt").open() as stream:
        rows = csv.reader(stream, delimiter="\t")
        next(rows)
        gps = [
            (datetime.strptime(date + " " + time, "%d-%b-%Y %H:%M:%S"), float(lon), float(lat))
            for date, time, lat, lon, *_ in rows
        ]
    samples = [gps[0]]
    for row in gps[1:]:
        if (row[0] - samples[-1][0]).total_seconds() >= interval:
            samples.append(row)
    if samples[-1] != gps[-1]:
        samples.append(gps[-1])
    plane = LocalPlane(*gps[0][1:])
    fixes = [Fix((t - gps[0][0]).total_seconds(), *plane.project(x, y)) for t, x, y in samples]

    # Select a common road corridor from observations alone, before reading the reference.
    corridor = LineString([r[1:] for r in samples]).simplify(0.001).buffer(0.015)
    prepare(corridor)
    roads, edges = [], []
    degree = Counter()
    with ZipFile(folder / "road_network.zip") as archive, archive.open("road_network.txt") as raw:
        rows = csv.reader(TextIOWrapper(raw), delimiter="\t")
        next(rows)
        for eid, a, b, two_way, speed, _, wkt in rows:
            degree.update((a, b))
            line = from_wkt(wkt)
            if not corridor.intersects(line) or a == b or not line.length:
                continue
            roads.append((eid, a, b, two_way == "1", float(speed), line))
    # At tile seams one physical road ends in two IDs at identical coordinates.
    # Only join isolated endpoint pairs, counting degree on the entire source network.
    endpoints = defaultdict(set)
    for _, a, b, _, _, line in roads:
        endpoints[line.coords[0]].add(a)
        endpoints[line.coords[-1]].add(b)
    aliases = {}
    if stitch:
        for ids in endpoints.values():
            if len(ids) == 2:
                a, b = sorted(ids)
                if degree[a] == degree[b] == 1 and a[:7] != b[:7]:
                    aliases[b] = a
    roads = [
        (eid, aliases.get(a, a), aliases.get(b, b), two, speed, line)
        for eid, a, b, two, speed, line in roads
    ]
    for eid, a, b, two, _, line in roads:
        metric = LineString([plane.project(x, y) for x, y in line.coords])
        edges.append(Edge(eid + "+", a, b, metric, metric.length))
        if two:
            edges.append(Edge(eid + "-", b, a, metric.reverse(), metric.length))
    graph = RoadGraph(edges, plane)
    with (folder / "ground_truth_route.txt").open() as stream:
        rows = csv.reader(stream, delimiter="\t")
        next(rows)
        truth = [eid + ("+" if forward == "1" else "-") for eid, forward in rows]
    missing = set(truth) - graph.edges.keys()
    if missing:
        raise ValueError(f"Reference outside common network: {missing}")
    return graph, roads, samples, fixes, truth, len(gps), len(aliases)


def local_route(result):
    sequence = []
    for state, leg in zip(result.states, result.legs, strict=True):
        sequence.extend(span.edge for span in leg if span.end > span.start)
        if state:
            sequence.append(state.edge)
    return [edge for edge, _ in groupby(sequence)]


def score(truth, predicted, edges):
    # Length-weighted longest common subsequence preserves direction, repeats and order.
    dp = [0.0] * (len(predicted) + 1)
    for edge in truth:
        prior = 0.0
        for j, other in enumerate(predicted, 1):
            old = dp[j]
            dp[j] = max(dp[j], dp[j - 1])
            if edge == other:
                dp[j] = max(dp[j], prior + edges[edge].length)
            prior = old
    reference = sum(edges[e].length for e in truth)
    inferred = sum(edges[e].length for e in predicted)
    missing, extra = max(0.0, reference - dp[-1]), max(0.0, inferred - dp[-1])
    return dict(
        missing_m=missing,
        extra_m=extra,
        ordered_error=(missing + extra) / reference,
        predicted_edges=len(predicted),
    )


def run(cache, interval, raw_nodes, output=None):
    from seattle_reference import reference_route, render_case

    graph, roads, samples, fixes, truth, raw_count, joins = read_data(
        cache, interval, stitch=not raw_nodes
    )

    def jumps(seq):
        return sum(graph.edges[a].end != graph.edges[b].start for a, b in pairwise(seq))

    hmm = match(graph, fixes)
    prior = match(graph, fixes, Config(anchor_stops=False))
    results = {"Nearest": nearest(graph, fixes), "HMM": hmm}
    outcomes = {
        name: (local_route(m), len(fixes) - m.states.count(None)) for name, m in results.items()
    }
    route, matched, settings = reference_route(roads, samples)
    outcomes["GoTrackIt"] = (route, matched)
    report = dict(
        source=BASE,
        input_sha256=HASHES,
        raw_points=raw_count,
        points=len(fixes),
        interval_s=interval,
        directed_edges=len(graph.edges),
        truth_edges=len(truth),
        reference_m=sum(graph.edges[e].length for e in truth),
        seam_joins=joins,
        reference_jumps=jumps(truth),
        hmm_settings=asdict(Config()),
        gotrackit=settings,
        methods={},
    )
    for name, (route, count) in outcomes.items():
        report["methods"][name] = dict(
            **score(truth, route, graph.edges),
            matched_fixes=count,
            node_jumps=jumps(route),
            edge_sequence=route,
        )
    for name, result in results.items():
        report["methods"][name]["break_reasons"] = dict(
            Counter(r for r in result.break_reasons if r)
        )
    report["without_stop_anchor"] = score(truth, local_route(prior), graph.edges)
    report["environment"] = {
        p: version(p) for p in ("shapely", "pandas", "geopandas", "numpy", "matplotlib")
    }
    report["environment"]["python"] = sys.version.split()[0]
    if output:
        output.mkdir(parents=True, exist_ok=True)
        from trip_map import render

        render(output / "seattle-trip.html", graph, fixes, truth, hmm, report["methods"]["HMM"],
               f"Seattle drive · {interval} s sampling",
               'Derived from <a href="https://www.microsoft.com/en-us/research/publication/'
               'hidden-markov-map-matching-noise-sparseness/">Newson &amp; Krumm, '
               'Microsoft Research</a>. Reference labels describe directed roads.')
        report["example"] = render_case(graph, truth, prior, hmm, fixes, samples, output)
        (output / "seattle.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for name, data in report["methods"].items():
        print(name, {k: v for k, v in data.items() if k != "edge_sequence"})
    for method in report["methods"].values():
        del method["edge_sequence"]
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--interval", type=int, default=10)
    parser.add_argument(
        "--raw-nodes", action="store_true", help="Keep source node IDs at tile seams"
    )
    parser.add_argument("--cache", type=Path, default=ROOT / "data" / "seattle")
    parser.add_argument("--output", type=Path, default=ROOT / "docs" / "assets")
    parser.add_argument(
        "--suite", action="store_true", help="Also compare 1 s, 30 s and original node IDs"
    )
    args = parser.parse_args()
    if args.interval < 1:
        parser.error("interval must be at least one second")
    fetch(args.cache)
    main_run = run(args.cache, args.interval, args.raw_nodes, args.output)
    if args.suite:
        comparisons = [main_run]
        for interval, raw in [(1, False), (10, False), (30, False), (10, True)]:
            if (interval, raw) != (args.interval, args.raw_nodes):
                comparisons.append(run(args.cache, interval, raw))
        (args.output / "seattle_comparison.json").write_text(
            json.dumps(comparisons, indent=2) + "\n", encoding="utf-8"
        )


if __name__ == "__main__":
    main()
