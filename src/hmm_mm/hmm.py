"""Newson–Krumm observation/transition model and segmented log-Viterbi."""

import math
from dataclasses import dataclass
from statistics import median

from .preprocess import bearing
from .routing import Router, reconstruct


@dataclass(frozen=True)
class Config:
    radius: float = 75.0
    sigma: float = 15.0
    beta: float = 12.0
    heading_sigma: float | None = 45.0
    detour_factor: float = 4.0
    detour_slack: float = 75.0
    max_route: float = 2500.0

    def __post_init__(self):
        scales = [self.radius, self.sigma, self.beta, self.detour_factor, self.max_route]
        if self.heading_sigma is not None:
            scales.append(self.heading_sigma)
        if not all(math.isfinite(x) and x > 0 for x in scales):
            raise ValueError("Model scales must be finite and positive")
        if not math.isfinite(self.detour_slack) or self.detour_slack < 0:
            raise ValueError("Detour slack must be finite and nonnegative")

    def limit(self, chord):
        return min(self.max_route, self.detour_factor * chord + self.detour_slack)


DEFAULT_CONFIG = Config()


def estimate_sigma(residuals, floor=1.0):
    """Gaussian scale from absolute perpendicular residuals about known zero."""
    values = [abs(d) for d in residuals]
    if not values or not all(map(math.isfinite, values)) or not (0 < floor < math.inf):
        raise ValueError("Supply finite residuals and a positive floor")
    return max(floor, median(values)/0.6744897501960817)


def emission(candidate, cfg, heading=None):
    score = -math.log(cfg.sigma*math.sqrt(2*math.pi)) - 0.5*(candidate.distance/cfg.sigma)**2
    if heading is not None and cfg.heading_sigma is not None:
        error = (candidate.bearing-heading+180) % 360 - 180
        score -= 0.5*(error/cfg.heading_sigma)**2
    return score


def _course(points, i, sigma):
    # A centered displacement suppresses jitter. Ignore sub-noise displacements.
    a, b = points[max(0, i-1)], points[min(len(points)-1, i+1)]
    return bearing(b.x-a.x, b.y-a.y) if a.distance(b) > 2*sigma else None


def match(graph, fixes, cfg=DEFAULT_CONFIG, optimized=True):
    router = Router(graph, optimized)
    states, starts = [None]*len(fixes), set()
    layers, scores = [], []

    def finish():
        if layers:
            k = max(range(len(scores)), key=scores.__getitem__)
            for i, candidates, parents in reversed(layers):
                states[i] = candidates[k]
                k = parents[k]
            layers.clear()

    for i, fix in enumerate(fixes):
        current = graph.candidates(fix.x, fix.y, cfg.radius)
        if not current:
            finish()
            scores = []
            continue
        heading = _course(fixes, i, cfg.sigma) if cfg.heading_sigma else None
        observations = [emission(c, cfg, heading) for c in current]
        parents = [-1]*len(current)
        next_scores = [-math.inf]*len(current)
        if layers:
            chord = fixes[i-1].distance(fix)
            limit = cfg.limit(chord)
            previous = layers[-1][1]
            for j, dest in enumerate(current):
                for k, src in enumerate(previous):
                    if not math.isfinite(scores[k]):
                        continue
                    distance, _ = router.connect(src, dest, limit)
                    score = scores[k] - abs(distance-chord)/cfg.beta - math.log(cfg.beta)
                    if score > next_scores[j]:
                        next_scores[j], parents[j] = score, k
            if all(p == -1 for p in parents):
                finish()
        if not layers:
            starts.add(i)
            next_scores = observations
        else:
            next_scores = [s+e for s, e in zip(next_scores, observations, strict=True)]
        scores = next_scores
        layers.append((i, current, parents))
    finish()
    return reconstruct(states, starts, fixes, router, cfg.limit)
