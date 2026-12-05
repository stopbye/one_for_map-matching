"""Export the decoder's actual road intervals as a standalone offline diagnostic page."""

import json
from importlib.resources import files
from itertools import pairwise

from shapely.ops import substring


def write_report(path, graph, fixes, result, radius, credit="", *, title="轨迹匹配地图"):
    def xy(points):
        return [[round(x, 3), round(y, 3)] for x, y in points]

    # Display nearby roads plus every traversed road, including legs spanning missing observations.
    road_ids = {e.id for f in fixes for e in graph.nearby_edges(f.x, f.y, radius)}
    rows = []
    for i, (fix, state, leg) in enumerate(zip(fixes, result.states, result.legs, strict=True)):
        paths = []
        for span in leg:
            if span.end > span.start:
                road_ids.add(span.edge)
                edge = graph.edges[span.edge]
                part = substring(
                    edge.line, span.start / edge.length, span.end / edge.length, normalized=True
                )
                paths.append(xy(part.coords))
        rows.append(
            dict(
                time=fix.time,
                gps=xy([(fix.x, fix.y)])[0],
                edge=state.edge if state else None,
                snap=xy([(state.x, state.y)])[0] if state else None,
                paths=paths,
                distance=round(sum(s.end - s.start for s in leg), 2),
                reason=result.break_reasons[i],
                ties=result.tied_edges.get(i, []),
            )
        )
        if i in result.road_margins:
            rows[-1]["road_margin"] = result.road_margins[i]
    for a, b in pairwise(rows):
        b["elapsed"] = b["time"] - a["time"]
    data = dict(title=title, credit=credit, roads=[xy(graph.edges[e].line.coords) for e in sorted(road_ids)], rows=rows)
    template = files("hmm_mm").joinpath("report.html").read_text(encoding="utf-8")
    # Input edge IDs can contain HTML. Keep the embedded JSON inside its inert script tag.
    payload = json.dumps(data, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    path.write_text(template.replace("{{DATA}}", payload), encoding="utf-8")
