"""Run the complete, seeded experiment from a source checkout."""

import argparse
import json
import platform
import sys
from collections import defaultdict
from dataclasses import asdict
from pathlib import Path
from statistics import mean, median
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from fixtures import degrade, scenarios  # noqa: E402
from plots import render  # noqa: E402

from hmm_mm.baseline import nearest  # noqa: E402
from hmm_mm.graph import RoadGraph  # noqa: E402
from hmm_mm.hmm import Config, match  # noqa: E402
from hmm_mm.metrics import evaluate  # noqa: E402

METHODS = ("NN", "HMM naive", "HMM cached")


def timed(fn, graph, fixes, cfg, **kwargs):
    samples = []
    for _ in range(3):
        start = perf_counter()
        result = fn(graph, fixes, cfg, **kwargs)
        samples.append(perf_counter()-start)
    return result, median(samples)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT/"docs"/"assets")
    args = parser.parse_args()
    output = args.output_dir
    output.mkdir(exist_ok=True, parents=True)
    sample = ROOT/"data"/"sample"
    graph = RoadGraph.load(sample/"network.geojson")
    records, examples = [], {}
    for name, truth, ticks in scenarios(graph, sample):
        for sigma in (5, 15, 30):
            cfg = Config(sigma=sigma)
            for dt in (1, 10, 30, 60):
                fixes, expected = degrade(ticks, sigma, dt)
                matches = []
                for method in METHODS:
                    if method == "NN":
                        result, seconds = timed(nearest, graph, fixes, cfg)
                    else:
                        result, seconds = timed(match, graph, fixes, cfg, optimized=method=="HMM cached")
                    matches.append(result)
                    scores = evaluate(truth, expected, result)
                    records.append(dict(track=name, sigma=sigma, interval=dt, method=method,
                                        points=len(fixes), seconds=seconds,
                                        segments=len(set(result.segments)-{None}),
                                        unmatched=result.states.count(None), **asdict(scores)))
                if matches[1] != matches[2]:
                    raise RuntimeError(f"Route mismatch between HMM engines at {name}/{sigma}/{dt}")
                if sigma == 15 and dt == 10:
                    examples[name] = dict(truth=truth, fixes=fixes, nn=matches[0], hmm=matches[2])
                    if name == "Frontage exit":
                        examples[name]["no_heading"] = match(graph, fixes, Config(heading_sigma=None))
    summary = {}
    for method in METHODS:
        rows = [r for r in records if r["method"] == method]
        seconds = sum(r["seconds"] for r in rows)
        summary[method] = dict(rmf=mean(r["rmf"] for r in rows),
                               accuracy=mean(r["edge_accuracy"] for r in rows),
                               matched=mean(r["matched_length_ratio"] for r in rows),
                               points_s=sum(r["points"] for r in rows)/seconds,
                               ms_track=1000*seconds/len(rows))
    table = ["| Method | RMF ↓ | Edge accuracy ↑ | Matched length ↑ | Points/s ↑ | ms/track ↓ | HMM speedup |",
             "|---|---:|---:|---:|---:|---:|---:|"]
    for method, s in summary.items():
        speed = summary["HMM naive"]["ms_track"]/s["ms_track"]
        speed_str = f"{speed:.2f}x" if method != "NN" else "—"
        table.append(f"| {method} | {s['rmf']:.3f} | {s['accuracy']:.1%} | {s['matched']:.1%} "
                     f"| {s['points_s']:,.0f} | {s['ms_track']:.2f} | {speed_str} |")
    groups = defaultdict(list)
    for r in records:
        groups[r["sigma"],r["interval"],r["method"]].append(r["rmf"])
    print("sigma_m  dt_s   RMF_NN  RMF_HMM")
    for sigma in (5, 15, 30):
        for dt in (1, 10, 30, 60):
            print(f"{sigma:7} {dt:5} {mean(groups[sigma,dt,'NN']):8.3f} "
                  f"{mean(groups[sigma,dt,'HMM cached']):8.3f}")
    print("\n".join(table))
    import matplotlib
    import shapely

    metadata = dict(python=platform.python_version(), platform=platform.system(),
                    machine=platform.machine(), shapely=shapely.__version__,
                    matplotlib=matplotlib.__version__, repeats=3)
    (output/"benchmark.json").write_text(json.dumps(dict(environment=metadata, summary=summary,
                      table=table, runs=records), indent=2, allow_nan=False)+"\n", encoding="utf-8")
    render(graph, examples, groups, output)


if __name__ == "__main__":
    main()
