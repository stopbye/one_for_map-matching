"""Reproduce the Cross-Harbour Tunnel outage from ordinary GNSS and a frozen OSM graph."""

import argparse
import hashlib
import json
import math
from collections import Counter
from itertools import pairwise
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

import osmium
from shapely.geometry import LineString, Point
from shapely.ops import substring, unary_union

from hmm_mm.baseline import nearest
from hmm_mm.graph import Edge, RoadGraph
from hmm_mm.hmm import match
from hmm_mm.preprocess import Fix, LocalPlane

ROOT = Path(__file__).resolve().parents[1]
PLANE = LocalPlane(114.18, 22.29)
PBF = "https://download.geofabrik.de/asia/china/hong-kong/hong-kong-250101.osm.pbf"
GNSS = "https://www.dropbox.com/sh/9new5uwl7f9d2c9/AAAdisSwBOOi40Vf3r5PGtSCa?dl=1"
REFERENCE = "https://dl.dropboxusercontent.com/s/fqsviiei3r5tu6r/UrbanNav_tunnel_GT_raw.txt"
RECEIVERS = {
    "ublox.f9p": "e1babb76234c90ffddea6ab04dd9642e4dd644900aaae617f15902caebbffa23",
    "xiaomi.mi8": "18b88b5dade3fc6453a9acd2afd8656ec4d3f59981289728cfc1ed2999e39e6a",
}
SOUTHBOUND_TUNNEL = '958534957/0+'
GATE_FRACTIONS = (.2, .8)


def checked(data, digest):
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("Unexpected source data digest")
    return data


def read_graph(path):
    # A fixed rectangle surrounds the observed drive. Nodes shared by ways are junctions.
    classes = {
        "motorway",
        "trunk",
        "primary",
        "secondary",
        "tertiary",
        "unclassified",
        "residential",
        "living_street",
        "service",
    }
    classes |= {s + "_link" for s in ("motorway", "trunk", "primary", "secondary", "tertiary")}
    ways, uses, coords = [], Counter(), {}
    for way in (
        osmium.FileProcessor(osmium.io.FileBuffer(path.read_bytes(), "pbf"))
        .with_locations()
        .with_filter(osmium.filter.EntityFilter(osmium.osm.WAY))
    ):
        tags = way.tags
        if tags.get("highway") not in classes:
            continue
        access = tags.get(
            "motorcar", tags.get("motor_vehicle", tags.get("vehicle", tags.get("access")))
        )
        if access in {"private", "no"}:
            continue
        nodes = [(n.ref, n.lon, n.lat) for n in way.nodes]
        if not any(114.169 <= x <= 114.191 and 22.273 <= y <= 22.310 for _, x, y in nodes):
            continue
        ids = [n for n, _, _ in nodes]
        coords.update({n: PLANE.project(x, y) for n, x, y in nodes})
        uses.update(ids)
        default = (
            "yes"
            if tags.get("junction") == "roundabout" or tags.get("highway") == "motorway"
            else "no"
        )
        ways.append(
            (
                way.id,
                ids,
                tags.get("oneway", default),
                tags.get("tunnel", "no"),
                tags.get("name:en", tags.get("name", "")),
            )
        )
    edges, info = [], {}
    for wid, ids, oneway, tunnel, name in ways:
        start = 0
        for end in range(1, len(ids)):
            if end != len(ids) - 1 and uses[ids[end]] == 1:
                continue
            line = LineString([coords[n] for n in ids[start : end + 1]])
            a, b = str(ids[start]), str(ids[end])
            key = f"{wid}/{start}"
            start = end
            if not line.length:
                continue
            for forward in (True, False):
                if (forward and oneway == "-1") or (not forward and oneway in {"yes", "1", "true"}):
                    continue
                eid = key + ("+" if forward else "-")
                edges.append(
                    Edge(
                        eid,
                        a if forward else b,
                        b if forward else a,
                        line if forward else line.reverse(),
                        line.length,
                    )
                )
                info[eid] = (tunnel, name)
    return RoadGraph(edges, PLANE), info


def gga(data):
    points = {}
    for sentence in data.decode("ascii", errors="replace").splitlines():
        row = sentence.split(",")
        if not row[0].endswith("GGA") or row[6] in ("", "0") or not row[2] or not row[4]:
            continue
        stamp = row[1]
        t = 3600 * int(stamp[:2]) + 60 * int(stamp[2:4]) + float(stamp[4:])

        def degrees(value, sign):
            deg, minutes = divmod(float(value), 100)
            return (deg + minutes / 60) * (-1 if sign in ("S", "W") else 1)

        points[t] = Fix(t, *PLANE.project(degrees(row[4], row[5]), degrees(row[2], row[3])))
    return [points[t] for t in sorted(points)]


def reference_points(data):
    def degrees(d, m, s):
        return float(d) + float(m) / 60 + float(s) / 3600

    result = {}
    for row in data.decode().splitlines()[2:]:
        if row.strip():
            fields = row.split()
            t = float(fields[0]) % 86400
            result[t] = Point(PLANE.project(degrees(*fields[6:9]), degrees(*fields[3:6])))
    return result


def score_gap(graph, info, fixes, index, result, reference):
    # Evaluate only after decoding; never turn the INS track into matcher input.
    before, after = fixes[index - 1 : index + 1]
    ref = [p for t, p in sorted(reference.items()) if before.time <= t <= after.time]
    ref_line = LineString([p.coords[0] for p in ref])
    spans = [s for s in result.legs[index] if s.end > s.start]
    fragments, tunnel_m = [], 0.0
    for span in spans:
        edge = graph.edges[span.edge]
        fragments.append(
            substring(edge.line, span.start / edge.length, span.end / edge.length, normalized=True)
        )
        if info[span.edge][0] == "yes":
            tunnel_m += span.end - span.start
    route = unary_union(fragments)
    errors = sorted(p.distance(route) for p in ref) if fragments else []
    return dict(
        gap_s=after.time - before.time,
        start_utc_s=before.time,
        end_utc_s=after.time,
        reference_fixes=len(ref),
        reference_m=round(ref_line.length, 2),
        inferred_m=round(sum(s.end - s.start for s in spans), 2),
        tunnel_m=round(tunnel_m, 2),
        tunnel_names=sorted({info[s.edge][1] for s in spans if info[s.edge][0] == "yes"}),
        break_reason=result.break_reasons[index],
        reference_to_route_p95_m=round(errors[math.ceil(0.95 * len(errors)) - 1], 2)
        if errors
        else None,
        hausdorff_m=round(ref_line.hausdorff_distance(route), 2) if fragments else None,
    )


def gate_duration(edge, fixes, result, reference):
    reference_times, brackets, inferred_times = [], [], []
    for fraction in GATE_FRACTIONS:
        offset = fraction * edge.length
        centre = edge.line.interpolate(offset)
        before, after = [edge.line.interpolate(offset + delta) for delta in (-2, 2)]
        dx, dy = after.x - before.x, after.y - before.y
        reference_sides = [(t, (p.x-centre.x)*dx + (p.y-centre.y)*dy, p)
                           for t, p in sorted(reference.items())]
        candidates = []
        for (t0, s0, p0), (t1, s1, p1) in pairwise(reference_sides):
            if s0 <= 0 < s1 and t1-t0 <= 2:
                w = -s0 / (s1-s0)
                crossing = Point(p0.x+w*(p1.x-p0.x), p0.y+w*(p1.y-p0.y))
                if crossing.distance(centre) <= 35:
                    candidates.append((t0+w*(t1-t0), (t0, t1)))
        if len(candidates) != 1:
            raise ValueError('Reference must cross each tunnel section once in the driving direction')
        crossing, bracket = candidates[0]
        reference_times.append(crossing)
        brackets.append(bracket)

        inferred_time = None
        for i, spans in enumerate(result.legs[1:], 1):
            traversed = 0.0
            for span in spans:
                if span.edge == edge.id and span.start <= offset <= span.end:
                    # The deployment clock allocates the observed gap in proportion to routed metres.
                    leg_length = sum(s.end-s.start for s in spans)
                    weight = (traversed + offset - span.start) / leg_length
                    inferred_time = fixes[i-1].time + weight * (fixes[i].time-fixes[i-1].time)
                    break
                traversed += span.end - span.start
            if inferred_time is not None:
                break
        inferred_times.append(inferred_time)
    actual = reference_times[1] - reference_times[0]
    estimate = inferred_times[1] - inferred_times[0] if None not in inferred_times else None
    return dict(edge=edge.id, fraction=GATE_FRACTIONS, reference_s=actual,
                reference_time_bracket_s=[brackets[1][0]-brackets[0][1],
                                          brackets[1][1]-brackets[0][0]],
                inferred_s=estimate, estimated_minus_reference_s=estimate-actual
                if estimate is not None else None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=ROOT / "data/output/urbannav-hk-tunnel")
    parser.add_argument('--sections', action='store_true', help='Audit two fixed interior sections')
    args = parser.parse_args()
    args.cache.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, url in [
        ("hk.pbf", PBF),
        ("urbannav-hk-tunnel-gnss.zip", GNSS),
        ("urbannav-hk-tunnel-reference.txt", REFERENCE),
    ]:
        path = args.cache / name
        if not path.exists():
            with urlopen(url, timeout=180) as response:
                path.write_bytes(response.read())
        paths.append(path)
    pbf, archive, ground_truth = paths
    checked(pbf.read_bytes(), "4015c6686b689f56033199d0b82fa030dbc9e9aabec89c734a5998780b3088b3")
    graph, info = read_graph(pbf)
    ref = reference_points(
        checked(
            ground_truth.read_bytes(),
            "e16fde14f18763df167f9b6e13f4ff206612240eb6d865a32490d98a3e0990fe",
        )
    )
    report = dict(map_url=PBF, directed_edges=len(graph.edges), receivers={})
    with ZipFile(archive) as z:
        for device, digest in RECEIVERS.items():
            fixes = gga(checked(z.read(f"20210518.tunnel.cht.{device}.nmea"), digest))
            index = max(range(1, len(fixes)), key=lambda i: fixes[i].time - fixes[i - 1].time)
            outputs = report['receivers'][device] = {}
            for name, decoder in [('nearest', nearest), ('hmm', match)]:
                result = decoder(graph, fixes)
                outputs[name] = score_gap(graph, info, fixes, index, result, ref)
                if args.sections:
                    outputs[name]['fixed_sections'] = gate_duration(graph.edges[SOUTHBOUND_TUNNEL],
                                                                   fixes, result, ref)
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
