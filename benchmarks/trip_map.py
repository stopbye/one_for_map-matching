"""Render actual road intervals and observed fixes as a portable, tiled-map-free SVG."""
from html import escape
from pathlib import Path

from shapely.geometry import LineString
from shapely.ops import substring


def render(path, graph, fixes, truth, result, metrics, title, credit):
    # Clip only the display context. The matcher already ran on the evaluation graph.
    track = LineString([(f.x, f.y) for f in fixes])
    corridor = track.simplify(20).buffer(200)
    roads = graph.nearby_edges
    nearby = {edge.id for f in fixes for edge in roads(f.x, f.y, 250)}
    used = set(truth) | {span.edge for span in result.route}
    xmin, ymin, xmax, ymax = track.bounds
    for eid in used:
        a, b, c, d = graph.edges[eid].line.bounds
        xmin, ymin, xmax, ymax = min(xmin, a), min(ymin, b), max(xmax, c), max(ymax, d)
    scale = 960 / max(xmax-xmin, ymax-ymin, 1)

    def point(x, y):
        return f"{20+(x-xmin)*scale:.2f},{20+(ymax-y)*scale:.2f}"

    def line(shape):
        return "M" + " ".join(point(x, y) for x, y in shape.coords)

    def layer(name, shapes):
        return f'<path id="{name}" d="{" ".join(shapes)}"/>'

    layers = [layer("roads", (line(graph.edges[e].line) for e in sorted(nearby | used)
                              if graph.edges[e].line.intersects(corridor))),
              layer("truth", (line(graph.edges[e].line) for e in truth))]
    matched, extra = [], []
    truth_ids = set(truth)
    focus = None
    for span in result.route:
        if span.end <= span.start:
            continue
        edge = graph.edges[span.edge]
        part = substring(edge.line, span.start/edge.length, span.end/edge.length, normalized=True)
        matched.append(line(part))
        if span.edge not in truth_ids:
            extra.append(line(part))
            if focus is None:
                focus = point(*part.coords[0])
    layers.extend([layer("matched", matched), layer("extra", extra)])
    for name, keep in [("gps", True), ("unmatched", False)]:
        dots = []
        for f, state in zip(fixes, result.states, strict=True):
            if keep or state is None:
                x, y = point(f.x, f.y).split(",")
                dots.append(f'<circle cx="{x}" cy="{y}" r="1.3"/>')
        layers.append(f'<g id="{name}">{"".join(dots)}</g>')
    context = Path(__file__).with_name("trip_map.html").read_text(encoding="utf-8")
    bounds = f"0 0 {40+(xmax-xmin)*scale:.2f} {40+(ymax-ymin)*scale:.2f}"
    evidence = (f'{len(fixes):,} sampled fixes · {metrics["missing_m"]:,.1f} m missing · '
                f'{metrics["extra_m"]:,.1f} m extra · {result.states.count(None)} unmatched')
    for key, value in dict(title=escape(title), evidence=evidence, bounds=bounds,
                           layers="".join(layers), focus=focus or "", credit=credit).items():
        context = context.replace("{{"+key+"}}", value)
    path.write_text(context, encoding="utf-8")
