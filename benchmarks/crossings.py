"""Score branch identity at geometric crossings without a junction in the supplied graph."""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

from shapely import STRtree
from shapely.geometry import Point
from worldwide import SHA256, read_record

from hmm_mm.baseline import nearest
from hmm_mm.hmm import match


def encounters(graph, fixes, truth):
    # Choose encounters from geometry, measured GPS and published labels before scoring decoders.
    point_index = STRtree([Point(f.x, f.y) for f in fixes])
    truth_count = Counter(truth)
    used_pairs = {frozenset((graph.edges[e].start, graph.edges[e].end)) for e in truth}
    for eid, repeats in truth_count.items():
        if repeats != 1:
            continue
        ref = graph.edges[eid]
        mid = ref.line.interpolate(0.5, normalized=True)
        seen = set()
        for other in graph.nearby_edges(mid.x, mid.y, ref.line.length / 2 + 0.001):
            nodes = frozenset((other.start, other.end))
            if nodes in seen or nodes in used_pairs or {ref.start, ref.end} & nodes:
                continue
            if not ref.line.crosses(other.line):
                continue
            seen.add(nodes)
            crossing = ref.line.intersection(other.line)
            # The archive represents each arc by one straight line between two nodes.
            hits = sorted(map(int, point_index.query(crossing, predicate="dwithin", distance=50)))
            if hits and hits[-1] - hits[0] + 1 == len(hits):
                yield eid, sorted(nodes), hits[0], hits[-1]


def outcome(graph, result, expected, other_nodes, start, end):
    # Include arrival/departure legs bracketing the nearby observations. Never bridge a break.
    edges = {c.edge for c in result.states[start : end + 1] if c}
    for leg in result.legs[start : end + 2]:
        edges.update(s.edge for s in leg if s.end > s.start)
    other = any({graph.edges[e].start, graph.edges[e].end} == set(other_nodes) for e in edges)
    if other:
        return "both" if expected in edges else "other"
    return "reference_only" if expected in edges else "neither"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    if hashlib.sha256(args.archive.read_bytes()).hexdigest() != SHA256:
        parser.error("Unexpected source archive")
    rows = []
    with ZipFile(args.archive) as archive:
        for record in ElementTree.fromstring(archive.read("metadata.xml")):
            index = int(record.attrib["id"])
            graph, fixes, truth, _ = read_record(archive, index)
            cases = list(encounters(graph, fixes, truth))
            if not cases:
                continue
            decoders = {"nearest": nearest(graph, fixes), "hmm": match(graph, fixes)}
            for edge, nodes, start, end in cases:
                rows.append(
                    dict(
                        record=index,
                        reference=edge,
                        crossing_nodes=nodes,
                        start=start,
                        end=end,
                        **{
                            k: outcome(graph, v, edge, nodes, start, end)
                            for k, v in decoders.items()
                        },
                    )
                )
    print(
        json.dumps(
            dict(
                sha256=SHA256,
                records_with_encounters=len({r["record"] for r in rows}),
                summary={k: dict(Counter(r[k] for r in rows)) for k in ("nearest", "hmm")},
                encounters=rows,
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
