"""Evaluate frozen defaults on all records of Kubicka et al. (2015)."""
import argparse
import hashlib
import json
from math import ceil
from pathlib import Path
from statistics import median
from xml.etree import ElementTree
from zipfile import ZipFile

from seattle import local_route, score
from shapely.geometry import LineString
from trip_map import render

from hmm_mm.baseline import nearest
from hmm_mm.graph import Edge, RoadGraph
from hmm_mm.hmm import Config, match
from hmm_mm.preprocess import Fix, LocalPlane

SHA256 = "c2803ebb1575b350d66dfee93a5eb6e07553b9ef13c3e3e09bf13b417d1778b6"


def read_record(archive, index):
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
    return graph, fixes, truth, len(raw)


def evaluate_record(archive, index, map_path=None):
    graph, fixes, truth, raw_count = read_record(archive, index)
    methods = {}
    for name, result in [("nearest", nearest(graph, fixes)), ("hmm", match(graph, fixes)),
                         ("anchor_off", match(graph, fixes, Config(anchor_stops=False)))]:
        methods[name] = dict(**score(truth, local_route(result), graph.edges),
                             unmatched=result.states.count(None),
                             segments=len(set(result.segments)-{None}))
        if name == "hmm" and map_path:
            render(map_path, graph, fixes, truth, result, methods[name], f"Worldwide trip {index}",
                   'Derived from <a href="https://doi.org/10.5281/zenodo.57731">Kubicka et al.</a> '
                   'and OpenStreetMap contributors. Adapted geometry and map data: '
                   '<a href="https://creativecommons.org/licenses/by-sa/4.0/">CC BY-SA 4.0</a>.')
    return dict(record=index, raw=raw_count, fixes=len(fixes), directed_edges=len(graph.edges),
                reference_m=sum(graph.edges[e].length for e in truth), methods=methods)


def summarize(records):
    # Weight each trip equally for the median and P90; pool metres for length-weighted error.
    lengths = sum(r["reference_m"] for r in records)
    methods = {}
    for key in records[0]["methods"]:
        rows = [r["methods"][key] for r in records]
        errors = sorted(row["ordered_error"] for row in rows)
        methods[key] = dict(median=median(errors), p90=errors[ceil(.9*len(errors))-1],
                            pooled=sum(r["missing_m"]+r["extra_m"] for r in rows)/lengths,
                            unmatched=sum(r["unmatched"] for r in rows))
    return dict(trips=len(records), reference_m=lengths, fixes=sum(r["fixes"] for r in records),
                hmm_beats_nearest=sum(r["methods"]["hmm"]["ordered_error"] <
                                      r["methods"]["nearest"]["ordered_error"] for r in records),
                methods=methods)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="Zenodo 57731 map-matching-dataset.zip")
    parser.add_argument("--record", type=int, help="Evaluate only this record")
    parser.add_argument("--map", type=Path, help="Write a standalone map for --record")
    args = parser.parse_args()
    if args.map and args.record is None:
        parser.error("--map requires --record")
    if hashlib.sha256(args.archive.read_bytes()).hexdigest() != SHA256:
        parser.error("Unexpected dataset SHA-256")
    with ZipFile(args.archive) as archive:
        ids = sorted(int(row.attrib["id"]) for row in ElementTree.fromstring(archive.read("metadata.xml")))
        if args.record is not None:
            if args.record not in ids:
                parser.error("Unknown record ID")
            ids = [args.record]
        results = [evaluate_record(archive, i, args.map) for i in ids]
    print(json.dumps(dict(source="https://doi.org/10.5281/zenodo.57731", sha256=SHA256,
                          stride=10, summary=summarize(results), results=results), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
