"""Optional GoTrackIt adapter and the reproducible Seattle disagreement figure."""

from dataclasses import astuple
from importlib.metadata import version
from itertools import groupby

import geopandas as gpd
import pandas as pd
from gotrackit.map.Net import Net
from gotrackit.MapMatch import MapMatch
from shapely.geometry import Point


def reference_route(roads, samples):
    # Compact IDs suit the reference library. Restore original IDs and direction for scoring.
    nodes, node_xy, links = {}, {}, []
    for i, (_, a, b, two_way, speed, line) in enumerate(roads, 1):
        for key, xy in [(a, line.coords[0]), (b, line.coords[-1])]:
            if key not in nodes:
                nodes[key] = len(nodes) + 1
                node_xy[nodes[key]] = Point(xy)
        links.append(
            dict(
                link_id=i,
                from_node=nodes[a],
                to_node=nodes[b],
                dir=0 if two_way else 1,
                speed=3.6 * speed,
                geometry=line,
            )
        )
    links = gpd.GeoDataFrame(links, crs=4326)
    links["length"] = links.to_crs(32610).length
    vertices = gpd.GeoDataFrame(
        dict(node_id=list(node_xy), geometry=list(node_xy.values())), crs=4326
    )
    net = Net(link_gdf=links, node_gdf=vertices, plane_crs="EPSG:32610")
    net.init_net()
    gps = pd.DataFrame(samples, columns=["time", "lng", "lat"])
    gps["agent_id"] = "Seattle"
    settings = dict(gps_buffer=75.0, dense_gps=False, dup_threshold=0.0, use_sub_net=False)
    matcher = MapMatch(net=net, **settings)
    matched, warnings, errors = matcher.execute(gps_df=gps)
    if errors or matched.empty:
        raise RuntimeError(f"GoTrackIt did not complete: {errors}")
    seq = []
    for row in matched.sort_values(["seq", "sub_seq"]).itertuples():
        eid, a, b, two_way, _, _ = roads[int(row.link_id) - 1]
        pair = (row.from_node, row.to_node)
        if pair == (nodes[a], nodes[b]):
            seq.append(eid + "+")
        elif two_way and pair == (nodes[b], nodes[a]):
            seq.append(eid + "-")
        else:
            raise ValueError(f"Unmapped GoTrackIt link {row.link_id}: {pair}")
    measured = matched[matched.sub_seq == 0]
    count = len(set(measured.time) & set(gps.time))
    return (
        [e for e, _ in groupby(seq)],
        count,
        dict(**settings, version=version("gotrackit"), agents_with_warnings=len(warnings)),
    )


def render_case(graph, truth, prior, current, fixes, samples, folder):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.collections import LineCollection
    from matplotlib.lines import Line2D
    from shapely.ops import substring

    def meters(leg):
        return sum(s.end - s.start for s in leg)

    # Largest reduction in routed distance among low-displacement observation pairs.
    pairs = range(1, len(fixes))
    short = [i for i in pairs if fixes[i - 1].distance(fixes[i]) <= 7.5]
    i = max(short or pairs, key=lambda j: meters(prior.legs[j]) - meters(current.legs[j]))
    gps = fixes[i - 1 : i + 1]
    edges = {s.edge for leg in (prior.legs[i], current.legs[i]) for s in leg}
    center = gps[0]
    radius = max([45.0] + [graph.edges[e].line.length for e in edges])
    local = {e.id for e in graph.nearby_edges(center.x, center.y, radius * 1.5)}
    fig, axes = plt.subplots(1, 2, figsize=(9, 4.5))
    fig.subplots_adjust(top=0.75, bottom=0.16, left=0.04, right=0.96, wspace=0.08)
    for ax, result, title in zip(
        axes, [prior, current], ["Stop anchor off", "Stop anchor on"], strict=True
    ):
        for ids, color, width in [(local, "#d6dbe0", 1.3), (set(truth) & local, "#73aaa2", 6.0)]:
            lines = [graph.edges[e].line.coords for e in sorted(ids)]
            ax.add_collection(LineCollection(lines, colors=color, linewidths=width))
        for span in result.legs[i]:
            if span.end <= span.start:
                continue
            e = graph.edges[span.edge]
            part = substring(e.line, span.start / e.length, span.end / e.length, normalized=True)
            ax.plot(*part.xy, color="#bf471e", lw=3, zorder=3)
            a, b = [part.interpolate(p, normalized=True) for p in (0.35, 0.65)]
            ax.annotate(
                "", (b.x, b.y), (a.x, a.y), arrowprops=dict(arrowstyle="->", color="#663018")
            )
        ax.scatter([f.x for f in gps], [f.y for f in gps], marker="x", color="#122940", zorder=5)
        ax.set(
            xlim=(center.x - radius, center.x + radius),
            ylim=(center.y - radius, center.y + radius),
            aspect="equal",
            xticks=[],
            yticks=[],
            title=f"{title}   |   {meters(result.legs[i]):.1f} m inferred",
        )
    chord = gps[0].distance(gps[1])
    fig.suptitle(f"Seattle   /   Two GPS fixes {chord:.1f} m apart", fontweight="bold", fontsize=17)
    handles = [
        Line2D([], [], color="#73aaa2", lw=5, label="Reference road"),
        Line2D([], [], color="#bf471e", lw=3, label="Inferred travel"),
        Line2D([], [], color="#122940", marker="x", ls="", label="Observed GPS"),
    ]
    fig.legend(handles=handles, loc="lower center", ncol=3, frameon=False)
    fig.savefig(folder / "seattle_case.png", dpi=180)
    plt.close(fig)
    return dict(
        start_utc=samples[i - 1][0].isoformat(),
        end_utc=samples[i][0].isoformat(),
        gps_chord_m=chord,
        without_anchor_m=meters(prior.legs[i]),
        with_anchor_m=meters(current.legs[i]),
        without_anchor_spans=[astuple(s) for s in prior.legs[i]],
        with_anchor_spans=[astuple(s) for s in current.legs[i]],
    )
