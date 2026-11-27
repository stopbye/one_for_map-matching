"""Directed length overlap, including partial edges and repeated traversals."""

from collections import defaultdict
from dataclasses import dataclass


@dataclass(frozen=True)
class Scores:
    rmf: float
    edge_accuracy: float
    matched_length_ratio: float
    missing_m: float
    added_m: float
    truth_m: float


def evaluate(truth, expected_edges, result):
    if not expected_edges or len(expected_edges) != len(result.states):
        raise ValueError("Need one true edge per fix")
    events = defaultdict(list)
    lengths = [0.0, 0.0]
    for channel, spans in enumerate((truth, result.route)):
        for s in spans:
            if s.end < s.start:
                raise ValueError("Expected increasing directed offsets")
            lengths[channel] += s.end-s.start
            events[s.edge].extend([(s.start, channel, 1), (s.end, channel, -1)])
    if not lengths[0]:
        raise ValueError("RMF requires positive truth length")
    overlap = 0.0
    for edge_events in events.values():
        last = 0.0
        counts = [0, 0]
        for offset, channel, delta in sorted(edge_events):
            overlap += (offset-last) * min(counts)
            counts[channel] += delta
            last = offset
    overlap = min(overlap, *lengths)  # Guard against floating-point summation drift.
    missing, added = (max(0.0, size-overlap) for size in lengths)
    correct = sum(c is not None and c.edge == e for c, e in zip(result.states, expected_edges, strict=True))
    return Scores((missing+added)/lengths[0], correct/len(expected_edges),
                  overlap/lengths[0], missing, added, lengths[0])
