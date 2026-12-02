"""Match one time-ordered trajectory and emit one record per retained fix."""

import argparse
import csv
import json
import sys
from pathlib import Path

from .baseline import nearest
from .graph import RoadGraph
from .hmm import Config, match
from .preprocess import Fix, clean_track, normalize
from .report import write_report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("network", type=Path)
    parser.add_argument("track", type=Path, help="CSV with time (seconds), lon, lat and optional heading (degrees clockwise from north), speed_mps")
    parser.add_argument("-o", "--output", type=Path)
    parser.add_argument("--report", type=Path, help="Write a standalone HTML trajectory inspection")
    parser.add_argument("--network-crs", choices=["wgs84", "gcj02"], default="wgs84")
    parser.add_argument("--gps-crs", choices=["wgs84", "gcj02"], default="wgs84")
    parser.add_argument("--method", choices=["hmm", "nn"], default="hmm")
    parser.add_argument("--sigma", type=float, default=15.0)
    parser.add_argument("--beta", type=float, default=12.0)
    parser.add_argument("--radius", type=float, default=75.0)
    parser.add_argument("--no-heading", action="store_true")
    parser.add_argument("--max-route", type=float, default=Config.max_route,
                        help="Maximum routed metres between observations (default: 2500)")
    parser.add_argument("--max-speed-mps", type=float, default=Config.max_speed_mps)
    parser.add_argument("--no-stop-anchor", action="store_true")
    parser.add_argument("--smooth-window-s", type=float, default=Config.smooth_window_s,
                        help="HMM smoothing half-window in seconds (default: 4, 0 disables)")
    parser.add_argument("--confidence", action="store_true", help="HMM complete-path log score margin to a different road at each fix")
    parser.add_argument("--naive", action="store_true")
    parser.add_argument("--dwell-m", type=float, default=0.0)
    parser.add_argument("--spike-mps", type=float, default=0.0)
    args = parser.parse_args(argv)
    if args.confidence and args.method != "hmm":
        parser.error("--confidence requires --method hmm")
    if args.report and args.output and args.report.resolve() == args.output.resolve():
        parser.error("Choose distinct JSON and HTML output paths")
    graph = RoadGraph.load(args.network, args.network_crs)
    with args.track.open(encoding="utf-8-sig", newline="") as stream:
        points = []
        for row in csv.DictReader(stream):
            lon, lat = normalize(float(row["lon"]), float(row["lat"]), args.gps_crs)
            heading = float(row["heading"]) if row.get("heading") else None
            speed = float(row["speed_mps"]) if row.get("speed_mps") else None
            points.append(Fix(float(row["time"]), *graph.plane.project(lon, lat), heading, speed))
    fixes = clean_track(points, args.dwell_m, args.spike_mps)
    cfg = Config(radius=args.radius, beta=args.beta, sigma=args.sigma,
                 heading_sigma=None if args.no_heading else 45.0, smooth_window_s=args.smooth_window_s,
                 max_route=args.max_route, max_speed_mps=args.max_speed_mps, anchor_stops=not args.no_stop_anchor)
    result = (nearest(graph, fixes, cfg) if args.method == "nn"
              else match(graph, fixes, cfg, optimized=not args.naive, confidence=args.confidence))
    rows = []
    for fix, c, segment, leg, reason in zip(
        fixes, result.states, result.segments, result.legs, result.break_reasons, strict=True
    ):
        rows.append(dict(time=fix.time, segment=segment, edge=c.edge if c else None,
                         offset_m=c.offset if c else None, distance_m=c.distance if c else None,
                         wgs84=graph.plane.inverse(c.x, c.y) if c else None,
                         break_reason=reason, route=[(s.edge, s.start, s.end) for s in leg]))
    for index, margin in result.road_margins.items():
        rows[index]["road_margin"] = margin
    for index, edges in result.tied_edges.items():
        rows[index]["tied_edges"] = edges
    content = json.dumps(rows, indent=2, allow_nan=False) + "\n"
    if args.report:
        write_report(args.report, graph, fixes, result, cfg.radius)
    if args.output:
        args.output.write_text(content, encoding="utf-8")
    else:
        sys.stdout.write(content)


if __name__ == "__main__":
    main()
