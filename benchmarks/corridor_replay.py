"""Independent truth by construction for complete upper and surface corridor passages."""

import argparse
import hashlib
import json
from collections import Counter
from itertools import pairwise
from pathlib import Path
from random import Random
from statistics import mean

from corridor_routes import Branch, Corridor, classify_route, gate
from selective_time import (
    Event,
    apply_frozen_cutoff,
    keep_seconds,
    paired_delta,
    priorities,
    ranked,
    summarize,
)
from shapely.geometry import LineString, Point

from hmm_mm import Edge, Fix, RoadGraph, match

# Length, layer separation, lower bend, and an optional shape difference, in metres.
GEOMETRIES = {
    'aligned': (440, 0, 0, 0), 'narrow': (360, 7, 0, 0),
    'parallel': (580, 18, 0, 0), 'broad': (490, 35, 0, 0),
    'upper_bend': (500, 10, 0, 44), 'surface_bend': (630, 10, -40, 0),
    'shared_curve': (560, 10, 32, 32), 'skew': (410, 8, 21, -13),
}
SHARES = (1.0, .9, .8, .5, .2)


def fixture(spec):
    length, separation, lower, upper = spec
    geometries = {
        'before': ('a', 'b', [(-440, 0), (0, 0)]),
        'upper': ('b', 'c', [(0, 0), (.2*length, separation/2),
                              (.55*length, separation/2 + upper),
                              (.8*length, separation/2), (length, 0)]),
        'surface': ('b', 'c', [(0, 0), (.2*length, -separation/2),
                                (.55*length, -separation/2 + lower),
                                (.8*length, -separation/2), (length, 0)]),
        'after': ('c', 'd', [(length, 0), (length+440, 0)]),
    }
    lines = [(name, a, b, LineString(xy)) for name, (a, b, xy) in geometries.items()]
    graph = RoadGraph([Edge(name, a, b, line, line.length) for name, a, b, line in lines])
    branches = []
    for name in ('upper', 'surface'):
        line = graph.edges[name].line
        # On both branches these vertices are at the same physical cross-section x.
        sections = tuple(gate(graph, name, line.project(Point(line.coords[i]), normalized=True))
                         for i in (1, 3))
        branches.append(Branch(name, sections, frozenset({name})))
    return Corridor(graph, tuple(branches))


def observed_duration(fixes, sections):
    times = []
    for section in sections:
        # Use noisy GPS and a common cross-section, without reading the hidden simulator clock.
        time = next((a.time + (section-a.x)/(b.x-a.x)*(b.time-a.time)
                     for a, b in pairwise(fixes) if a.x <= section < b.x), None)
        if time is None:
            return None
        times.append(time)
    return times[1] - times[0] if times[1] > times[0] else None


def replay(name, spec, trips, sigma, seed, gap, empirical_cadence=None):
    model = fixture(spec)
    rng = Random(f'{seed}/{name}')
    events, missing_clock, no_gps_clock, review = [], [], 0, []
    recalls = Counter()
    for i in range(trips):
        branch = model.branches[i % 2]
        path = model.graph.edges[branch.name].line
        # A stop occurs inside the gates. Slow-travel prevalence is deliberately different by layer.
        slow = rng.random() < (.38 if branch.name == 'surface' else .18)
        speed = rng.uniform(3, 7) if slow else rng.uniform(9, 17)
        dwell = rng.uniform(8, 58) if slow else 0
        bias = rng.gauss(0, sigma * .6)
        distances = [440 + section.offset for section in branch.gates]
        stop = 440 + path.length * .53
        end = (880 + path.length) / speed + dwell
        duration = (distances[1] - distances[0]) / speed + dwell
        t = rng.uniform(0, gap)
        fixes = []
        while t <= end:
            offset = min(t*speed, max(stop, (t-dwell)*speed)) - 440
            if offset < 0:
                x, y = offset, 0
            elif offset > path.length:
                x, y = spec[0] + offset - path.length, 0
            else:
                p = path.interpolate(offset)
                x, y = p.x, p.y
            fixes.append(Fix(t, x+rng.gauss(0, sigma), y+bias+rng.gauss(0, sigma)))
            if empirical_cadence:
                t += rng.choices(tuple(empirical_cadence), tuple(empirical_cadence.values()))[0]
            else:
                t += rng.uniform(.8, 1.2) * gap
        sections = [section.x for section in model.branches[0].gates]
        observed = observed_duration(fixes, sections)
        if observed is None:
            no_gps_clock += 1
            continue
        # The simulated truth is read only after both HMM runs have seen the same noisy fixes.
        ordinary = match(model.graph, fixes, confidence=True)
        scores = model.score(fixes)
        feasible = {layer: s for layer, s in scores.items() if s is not None}
        recalls['events_with_observed_clock'] += 1
        recalls['truth_feasible'] += branch.name in feasible
        recalls['both_branches'] += len(feasible) == 2
        recalls['no_branch'] += not feasible
        predicted = classify_route(ordinary, model.branches)
        winner = max(feasible, key=feasible.get) if feasible else None
        if len(feasible) == 2 and abs(scores['upper']-scores['surface']) < 1e-9:
            winner = None
            recalls['tie'] += 1
        if winner is not None:
            recalls['constrained_committed'] += 1
            recalls['constrained_wrong'] += winner != branch.name
            recalls['constrained_wrong_s'] += duration * (winner != branch.name)
        margins = [v for v in ordinary.road_margins.values() if v is not None]
        event = Event(f'{name}-{i}', str(i), name, observed, duration, branch.name, predicted, slow,
                      max((c.distance for c in ordinary.states if c is not None), default=1e6),
                      min(margins, default=None), abs(scores['upper']-scores['surface'])
                      if len(feasible) == 2 else None,
                      bool(winner and predicted and winner != predicted))
        events.append(event)
        missing_clock.append(abs(observed-duration))
        if event.error or predicted is None:
            review.append({'trip': event.trip, 'truth': branch.name, 'predicted': predicted,
                           'observed_s': observed, 'reference_s': duration, 'scores': scores,
                           'endpoint_margin': event.endpoint_margin, 'distance_m': event.residual,
                           'breaks': [reason for reason in ordinary.break_reasons[1:] if reason],
                           'inferred_edges': list(dict.fromkeys(s.edge for s in ordinary.route)),
                           'slow': slow})
    return events, dict(recalls, no_observed_clock=no_gps_clock,
                        mean_gate_clock_absolute_error_s=mean(missing_clock)), review


def grouped_comparison(events, grouping):
    # Separate prediction from selection so all methods decide which same HMM labels to retain.
    assigned = [e for e in events if e.predicted is not None]
    groups = sorted({grouping(e) for e in assigned})
    frozen, active, fold_metadata = {}, [], []
    for group in groups:
        training = [e for e in assigned if grouping(e) != group]
        test = [e for e in assigned if grouping(e) == group]
        scores = priorities(training)
        active.extend((e, {m: fn(e) for m, fn in scores.items()}) for e in test)
        fold_metadata.append(dict(group=group, train_events=len(training), test_events=len(test),
                                  test_corridors=len({e.corridor for e in test}), equal_time_80={}))
        for method, func in scores.items():
            dev_order = ranked(training, func)
            fold_metadata[-1]['equal_time_80'][method] = summarize(
                [e for e in events if grouping(e) == group], keep_seconds(ranked(test, func), .8)
            )
            for share in SHARES:
                frozen.setdefault((method, share), []).extend(
                    apply_frozen_cutoff(dev_order, test, func, share)
                )

    keys = dict(active)
    methods = list(next(iter(keys.values())))
    orders = {method: ranked(assigned, lambda e, name=method: keys[e][name]) for method in methods}
    result = {}
    for share in SHARES:
        selections = {m: keep_seconds(order, share) for m, order in orders.items()}
        expected = selections['expected_wrong_seconds']
        result[str(share)] = dict(
            equal_observed_time={m: summarize(events, items) for m, items in selections.items()},
            frozen_threshold={m: summarize(events, frozen[m, share]) for m in methods},
            paired_by_trip=paired_delta(expected, selections['distance'], lambda e: e.trip),
            paired_by_corridor=paired_delta(expected, selections['distance'], lambda e: e.corridor),
            route_margin_vs_distance_by_corridor=paired_delta(selections['whole_route_margin'],
                                                              selections['distance'],
                                                              lambda e: e.corridor),
        )
    return dict(folds=fold_metadata, comparison=result)


def run(trips, sigma, seed, gap, empirical_cadence=None):
    events, cases, diagnostics = [], [], {}
    for name, spec in GEOMETRIES.items():
        rows, diagnostic, review = replay(name, spec, trips, sigma, seed, gap, empirical_cadence)
        events.extend(rows)
        cases.extend(review)
        diagnostics[name] = dict(diagnostic, baseline=summarize(rows))

    def vehicle_fold(e):
        return hashlib.sha256(e.trip.encode()).digest()[0] % 5

    # Review disagreements with high margins plus large time losses and unassigned passages.
    extremes = {
        'largest_wrong_seconds': sorted((r for r in cases if r['predicted'] is not None),
                                        key=lambda r: -r['reference_s'])[:8],
        'unassigned_examples': [r for r in cases if r['predicted'] is None][:8],
        'large_endpoint_margin_errors': sorted((r for r in cases if r['predicted'] is not None
                                                and r['endpoint_margin'] is not None),
                                               key=lambda r: -r['endpoint_margin'])[:8],
    }
    return dict(trips_per_corridor=trips, noise_sigma_m=sigma, seed=seed, nominal_gap_s=gap,
                empirical_cadence=empirical_cadence, per_corridor=diagnostics,
                baseline=summarize(events), total_simulated_passages=len(GEOMETRIES)*trips,
                by_vehicle=grouped_comparison(events, vehicle_fold),
                heldout_corridor=grouped_comparison(events, lambda event: event.corridor),
                error_review=extremes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--trips', type=int, default=60)
    parser.add_argument('--sigma', type=float, default=12)
    parser.add_argument('--seed', type=int, default=724)
    parser.add_argument('--gap', type=float, default=30)
    parser.add_argument('--cadence-report', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    cadence = None
    if args.cadence_report:
        raw = json.loads(args.cadence_report.read_text(encoding='utf-8'))
        cadence = {int(k): v for k, v in raw['positive_gap_histogram_s'].items() if int(k) <= 90}
    result = json.dumps(run(args.trips, args.sigma, args.seed, args.gap, cadence), indent=2,
                        allow_nan=False) + '\n'
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(result, encoding='utf-8')
    else:
        print(result, end='')


if __name__ == '__main__':
    main()
