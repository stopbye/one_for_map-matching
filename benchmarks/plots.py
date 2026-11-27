"""Publication figures from the benchmark's in-memory predictions and scores."""

from statistics import mean

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
from matplotlib.lines import Line2D
from shapely.ops import substring

TEAL, RED, INK, GREY = "#087a75", "#b25338", "#24364b", "#9ca7b0"


def lines(graph, spans):
    segments = []
    for span in spans:
        if span.end > span.start:
            edge = graph.edges[span.edge]
            part = substring(edge.line, span.start/edge.length, span.end/edge.length,
                             normalized=True)
            segments.append(list(part.coords))
    return segments


def background(ax, graph, truth, fixes):
    ax.add_collection(LineCollection([list(e.line.coords) for e in graph.edges.values()],
                                     colors="#c5ccd2", linewidths=1.0))
    ax.add_collection(LineCollection(lines(graph, truth), colors=INK, linewidths=4, alpha=.52))
    ax.scatter([p.x for p in fixes], [p.y for p in fixes], marker="x", color=INK,
               s=23, linewidths=1.2, zorder=4)
    ax.set_xlabel("East (m)")
    ax.set_ylabel("North (m)")
    ax.set_aspect("equal")


def prediction(ax, graph, result, color):
    ax.add_collection(LineCollection(lines(graph, result.route), colors=color, linewidths=2.3))
    data = [c for c in result.states if c]
    ax.scatter([c.x for c in data], [c.y for c in data], s=20, color=color,
               edgecolors="white", linewidths=.5, zorder=4)


def save(fig, path):
    fig.savefig(path, dpi=190, facecolor="white", bbox_inches="tight", pad_inches=.12)
    plt.close(fig)


def render(graph, examples, groups, output):
    example = examples['Avenue turn']
    plt.rcParams.update({"font.family":"DejaVu Sans", "font.size":9, "axes.spines.top":False,
                         "axes.spines.right":False, "axes.edgecolor":GREY, "axes.labelcolor":INK,
                         "text.color":INK, "xtick.color":INK, "ytick.color":INK})
    handles = [Line2D([], [], color=INK, linewidth=4, alpha=.52, label="Ground truth"),
               Line2D([], [], color=INK, marker="x", linestyle="", label="GPS fix"),
               Line2D([], [], color=RED, marker="o", label="Nearest neighbor"),
               Line2D([], [], color=TEAL, marker="o", label="HMM")]
    fig, axes = plt.subplots(2, 1, figsize=(8.2, 6.1), layout="constrained")
    fig.suptitle("Avenue turn  |  15 m noise, 10 s sampling", fontweight="bold")
    for ax, label, key, color in zip(axes, ("Independent projections", "Sequence decoding"),
                                      ("nn","hmm"), (RED,TEAL), strict=True):
        background(ax, graph, example["truth"], example["fixes"])
        prediction(ax, graph, example[key], color)
        if key == "nn":
            result = example[key]
            for i in range(1, len(result.states)):
                a, b = result.states[i-1:i+1]
                if a and b and result.segments[i] != result.segments[i-1]:
                    ax.plot([a.x, b.x], [a.y, b.y], ":", color=RED, linewidth=1.3)
        ax.set(xlim=(-40,825), ylim=(55,420), title=label)
    axes[0].legend(handles=handles, ncol=4, loc="lower center", bbox_to_anchor=(.5,1.12),
                   frameon=False, fontsize=8)
    save(fig, output/"trajectory_comparison.png")

    example = examples["Frontage exit"]
    fig, axes = plt.subplots(3, 1, figsize=(8.2,7.0), layout="constrained")
    fig.suptitle("Frontage entrance  |  first true edge: F0", fontweight="bold")
    for ax, key, color, title in zip(axes, ("nn","no_heading","hmm"), (RED,"#796c8c",TEAL),
                  ("Nearest neighbor", "HMM with transitions", "HMM with transitions and heading"), strict=True):
        background(ax, graph, example["truth"], example["fixes"])
        prediction(ax, graph, example[key], color)
        ax.set(xlim=(-35,245), ylim=(80,180), title=f"{title}   |   first edge: {example[key].states[0].edge}")
    save(fig, output/"hard_case_zoom.png")

    fig, axes = plt.subplots(1, 3, figsize=(10,3.25), sharey=True, layout="constrained")
    fig.suptitle("Route mismatch under sparse sampling", fontweight="bold")
    for ax, sigma in zip(axes, (5,15,30), strict=True):
        for method, label, color, marker in (("NN","Nearest neighbor",RED,"s"),
                                              ("HMM cached","HMM",TEAL,"o")):
            intervals = [1,10,30,60]
            ax.plot(intervals, [mean(groups[sigma,t,method]) for t in intervals],
                    marker=marker, color=color, label=label, linewidth=2)
        ax.set(title=f"Noise SD = {sigma} m", xticks=intervals, xlabel="Sampling interval (s)")
        ax.grid(axis="y", alpha=.2)
    axes[0].set_ylim(0, 1.08 * max(mean(values) for values in groups.values()))
    axes[0].set_ylabel("Route mismatch fraction")
    axes[1].legend(frameon=False, loc="upper right")
    save(fig, output/"benchmark_rmf_curve.png")
