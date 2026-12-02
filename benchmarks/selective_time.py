"""Coverage and loss accounting shared by the public and corridor benchmarks."""

import hashlib
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from math import inf
from random import Random


@dataclass(frozen=True)
class Event:
    trip: str
    key: str
    corridor: str
    observed_s: float
    reference_s: float
    truth: str
    predicted: str | None
    slow: bool
    residual: float
    endpoint_margin: float | None = None
    route_margin: float | None = None
    alternative_wins: bool = False

    @property
    def error(self):
        return self.predicted is not None and self.predicted != self.truth


def ranking_key(event, priority):
    # Ties are deterministic, independent of labels and position within each trip.
    tie = hashlib.sha256(f"{event.trip}/{event.key}".encode()).digest()
    return priority(event), tie


def ranked(events, priority):
    return sorted(events, key=lambda event: ranking_key(event, priority))


def keep_seconds(order, share):
    """Apply a common observed-time budget with one fractional boundary event."""
    target = share * sum(e.observed_s for e in order)
    kept = []
    for event in order:
        if target <= 1e-9:
            break
        included = min(event.observed_s, target)
        kept.append((event, included / event.observed_s))
        target -= included
    return kept


def apply_frozen_cutoff(development_order, test, priority, share):
    if share == 1:
        return [(e, 1.0) for e in test]
    boundary, _ = keep_seconds(development_order, share)[-1]
    cutoff = ranking_key(boundary, priority)
    return [(e, 1.0) for e in test if ranking_key(e, priority) <= cutoff]


def summarize(events, included=None):
    if included is None:
        included = [(e, 1.0) for e in events if e.predicted is not None]
    seen = defaultdict(float)
    for e in events:
        seen['all'] += e.observed_s
        seen['slow' if e.slow else 'other'] += e.observed_s
        seen[e.truth] += e.observed_s
    kept = defaultdict(float)
    wrong = defaultdict(float)
    full = count = 0
    for e, weight in included:
        seconds = e.observed_s * weight
        kept['all'] += seconds
        kept['slow' if e.slow else 'other'] += seconds
        kept[e.truth] += seconds
        if e.error:
            wrong[e.truth] += e.reference_s * weight
        count += 1
        full += weight == 1
    observed_s = kept['all']
    total_wrong = sum(wrong.values())
    return dict(observed_s=observed_s, eligible_s=seen['all'], wrong_s=total_wrong,
                wrong_s_per_observed_hour=3600 * total_wrong / observed_s if observed_s else None,
                trips=len({e.trip for e, _ in included}), events_touched=count, whole_events=full,
                coverage={key: kept[key] / total for key, total in seen.items() if total},
                wrong_seconds_by_true_branch=dict(wrong))


def risk_model(training):
    """Estimate per-event wrong-layer risk on development groups only."""
    def key(event):
        if event.route_margin is None:
            return 'single_or_missing'
        return event.alternative_wins, bisect_right((1, 3, 8, 20), event.route_margin)

    bins = defaultdict(list)
    for e in training:
        bins[key(e)].append(e.error)
    prior = (sum(e.error for e in training) + 1) / (len(training) + 2)

    def risk(event):
        sample = bins.get(key(event), ())
        return (sum(sample) + 10 * prior) / (len(sample) + 10)

    return risk


def paired_delta(first, second, cluster, draws=1000):
    """Bootstrap the paired loss-rate difference, preserving within-group dependence."""
    groups = defaultdict(lambda: [0.0, 0.0, 0.0, 0.0])
    for side, selection in enumerate((first, second)):
        for e, w in selection:
            bucket = groups[cluster(e)]
            bucket[2 * side] += e.observed_s * w
            bucket[2 * side + 1] += e.reference_s * w * e.error
    totals = list(groups.values())

    def difference(sample):
        time_a, loss_a, time_b, loss_b = map(sum, zip(*sample, strict=True))
        return 3600 * (loss_a / time_a - loss_b / time_b) if time_a and time_b else None

    if len(totals) < 2:
        return None
    rng = Random(724)
    values = sorted(v for _ in range(draws)
                    if (v := difference(rng.choices(totals, k=len(totals)))) is not None)
    return dict(delta_s_per_hour=difference(totals), clusters=len(totals),
                interval_95_s_per_hour=[values[int(.025 * len(values))],
                                        values[int(.975 * len(values))]] if values else None)


def priorities(training):
    risk = risk_model(training)
    return {
        'distance': lambda e: e.residual,
        'endpoint_margin': lambda e: -e.endpoint_margin if e.endpoint_margin is not None else inf,
        'whole_route_margin': lambda e: (
            (1 if e.alternative_wins else -1) * e.route_margin
            if e.route_margin is not None else inf
        ),
        'calibrated_risk': risk,
        'expected_wrong_seconds': lambda e: risk(e) * e.observed_s,
        'duration_only': lambda e: e.observed_s,
    }
