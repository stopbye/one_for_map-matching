"""Evaluate frozen defaults on the first three records of Kubicka et al. (2015)."""
import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

from seattle import local_route, score
from shapely.geometry import LineString

from hmm_mm.baseline import nearest
from hmm_mm.graph import Edge, RoadGraph
from hmm_mm.hmm import Config, match
from hmm_mm.preprocess import Fix, LocalPlane

SHA256 = "c2803ebb1575b350d66dfee93a5eb6e07553b9ef13c3e3e09bf13b417d1778b6"


def evaluate_record(archive, index):
    prefix = f"{index:08d}/{index:08d}"

    def rows(ext):
        return (row.split() for row in archive.read(prefix + "." + ext).splitlines())

    # Arc and node IDs are zero-based row numbers in the publisher's plot_record.m.
    nodes = [tuple(map(float, row)) for row in rows("nodes")]
    plane = LocalPlane(*nodes[0])
    coords = [plane.project(*node) for node in nodes]
    edges = []
    for i, row in enumerate(rows("arcs")):
        a, b = map(int, row)
        line = LineString([coords[a], coords[b]])
        if line.length:
            edges.append(Edge(str(i), str(a), str(b), line, line.length))
    graph = RoadGraph(edges)
    raw = [Fix(t, *plane.project(x, y)) for x, y, t in (map(float, r) for r in rows("track"))]
    fixes = raw[::10]
    if fixes[-1] != raw[-1]:
        fixes.append(raw[-1])
    truth = [r[0].decode() for r in rows("route")]
    methods = {}
    for name, result in [("nearest", nearest(graph, fixes)), ("hmm", match(graph, fixes)),
                         ("anchor_off", match(graph, fixes, Config(anchor_stops=False)))]:
        methods[name] = dict(**score(truth, local_route(result), graph.edges),
                             unmatched=result.states.count(None),
                             segments=len(set(result.segments)-{None}))
    return dict(record=index, raw=len(raw), fixes=len(fixes),
                reference_m=sum(graph.edges[e].length for e in truth), methods=methods)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="Zenodo 57731 map-matching-dataset.zip")
    args = parser.parse_args()
    if hashlib.sha256(args.archive.read_bytes()).hexdigest() != SHA256:
        parser.error("Unexpected dataset SHA-256")
    with ZipFile(args.archive) as archive:
        results = [evaluate_record(archive, i) for i in range(3)]
    print(json.dumps(dict(source="https://doi.org/10.5281/zenodo.57731", sha256=SHA256,
                          stride=10, results=results), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
