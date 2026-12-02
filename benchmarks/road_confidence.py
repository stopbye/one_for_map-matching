"""Selective coverage against published directed routes; fixes have no pointwise reference IDs."""

import argparse
import hashlib
import json
from collections import defaultdict
from math import inf
from pathlib import Path
from statistics import median
from zipfile import ZipFile

from selective_time import Event, apply_frozen_cutoff, keep_seconds, paired_delta, ranked, summarize
from worldwide import SHA256, read_record

from hmm_mm import match


def evaluate(path):
    if hashlib.sha256(path.read_bytes()).hexdigest() != SHA256:
        raise ValueError("Dataset checksum mismatch")
    rows = []
    events = []
    excluded = defaultdict(lambda: dict(events=0, seconds=0.0))
    with ZipFile(path) as archive:
        for idx in range(100):
            graph, fixes, truth, _ = read_record(archive, idx)
            result = match(graph, fixes, confidence=True)
            positions = defaultdict(list)
            for j, eid in enumerate(truth):
                positions[eid].append(j)
            for j, leg in enumerate(result.legs[1:], 1):
                a, b = fixes[j - 1:j + 1]
                seconds = b.time - a.time
                sequence = [s.edge for s in leg if s.end > s.start]
                reason = ('nonpositive_interval' if seconds <= 0 else result.break_reasons[j]
                          or (None if sequence else 'connected_without_motion'))
                if reason:
                    excluded[reason]['events'] += 1
                    excluded[reason]['seconds'] += max(0, seconds)
                    continue
                correct = any(
                    truth[k : k + len(sequence)] == sequence for k in positions[sequence[0]]
                )
                margins = [result.road_margins[i] for i in (j - 1, j)]
                # No feasible rival gets its own category, rather than a perfect confidence score.
                finite = [v for v in margins if v is not None]
                residual = max(result.states[i].distance for i in (j - 1, j))
                margin = min(finite) if finite else None
                events.append(Event(str(idx), str(j), '', seconds, seconds, 'reference_present',
                                    'reference_present' if correct else 'reference_absent',
                                    a.distance(b) / seconds < 15 / 3.6, residual, margin))
                rows.append(
                    (
                        margin,
                        correct,
                        sum(s.end - s.start for s in leg),
                        residual,
                        idx,
                    )
                )
    by_margin = sorted((r for r in rows if r[0] is not None), key=lambda r: -r[0])

    def stats(items):
        return dict(
            intervals=len(items),
            inconsistent=sum(not x[1] for x in items),
            km=round(sum(x[2] for x in items) / 1000, 2),
        )

    by_distance = sorted(by_margin, key=lambda r: r[3])
    shares = (1, 0.8, 0.5, 0.2)
    # Long outages can dominate a time-weighted proxy without establishing what happened inside.
    capped = [e for e in events if e.observed_s <= 90]
    longest = sorted((e for e in events if e.observed_s > 90 and e.error),
                     key=lambda e: -e.observed_s)[:12]
    return dict(
        all_routed=stats(rows),
        no_rival=stats([r for r in rows if r[0] is None]),
        by_residual={str(p): stats(by_distance[: round(len(by_margin) * p)]) for p in shares},
        ranked={str(p): stats(by_margin[: round(len(by_margin) * p)]) for p in shares},
        exclusions=dict(excluded),
        routed_gap_audit=dict(median_s=median(e.observed_s for e in events),
                              over_90_s=summarize([e for e in events if e.observed_s > 90]),
                              longest_inconsistent=[dict(trip=e.trip, leg=e.key, seconds=e.observed_s,
                                                         endpoint_margin=e.endpoint_margin,
                                                         residual_m=e.residual) for e in longest]),
        time_comparison={name: compare_time(sample, shares) for name, sample in (
            ('rankable', [e for e in events if e.endpoint_margin is not None]),
            ('all_routed', events),
            ('rankable_through_90s', [e for e in capped if e.endpoint_margin is not None]),
            ('all_routed_through_90s', capped),
        )},
    )


def compare_time(events, shares):
    folds = {str(i): hashlib.sha256(f'kubicka/{i}'.encode()).digest()[0] < 102 for i in range(100)}
    priorities = {
        'distance': lambda e: e.residual,
        'endpoint_margin': lambda e: -e.endpoint_margin if e.endpoint_margin is not None else inf,
    }
    dev = [e for e in events if folds[e.trip]]
    holdout = [e for e in events if not folds[e.trip]]
    orders = {name: ranked(holdout, func) for name, func in priorities.items()}
    result = dict(development_trips=len({e.trip for e in dev}),
                  holdout_trips=len({e.trip for e in holdout}), comparable=summarize(holdout),
                  no_endpoint_rival=summarize([e for e in holdout if e.endpoint_margin is None]),
                  equal_time={}, frozen_threshold={})
    for share in shares:
        selections = {name: keep_seconds(order, share) for name, order in orders.items()}
        result['equal_time'][str(share)] = {
            **{name: summarize(holdout, retained) for name, retained in selections.items()},
            'paired_difference': paired_delta(selections['endpoint_margin'], selections['distance'],
                                              lambda event: event.trip),
        }
        applied = {}
        for name, func in priorities.items():
            dev_ranked = ranked(dev, func)
            applied[name] = summarize(holdout, apply_frozen_cutoff(dev_ranked, holdout, func, share))
        result['frozen_threshold'][str(share)] = applied
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    result = json.dumps(evaluate(args.archive), indent=2, allow_nan=False)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(result + '\n', encoding='utf-8')
    else:
        print(result)


if __name__ == "__main__":
    main()
