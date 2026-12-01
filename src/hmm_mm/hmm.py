"""Newson–Krumm observation/transition model and segmented log-Viterbi."""

import math
from dataclasses import dataclass, replace
from itertools import pairwise
from statistics import median

from .preprocess import Fix, bearing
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
    smooth_window_s: float = 4.0
    max_speed_mps: float = 55.6
    anchor_stops: bool = True

    def __post_init__(self):
        scales = [self.radius, self.sigma, self.beta, self.detour_factor, self.max_route,
                  self.max_speed_mps]
        if self.heading_sigma is not None:
            scales.append(self.heading_sigma)
        if not all(math.isfinite(x) and x > 0 for x in scales):
            raise ValueError("Model scales must be finite and positive")
        if not math.isfinite(self.detour_slack) or self.detour_slack < 0:
            raise ValueError("Detour slack must be finite and nonnegative")
        if not math.isfinite(self.smooth_window_s) or self.smooth_window_s < 0:
            raise ValueError("Smoothing window must be finite and nonnegative")

    def limit(self, chord):
        return min(self.max_route, self.detour_factor * chord + self.detour_slack)

    def leg_limit(self, before, after):
        # Budget for physical travel plus uncertainty at the two observed endpoints.
        travel = self.max_speed_mps * (after.time-before.time) + 2*self.sigma
        return min(self.limit(before.distance(after)), travel)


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


def _position(fixes, nearby, i, window, sigma):
    fix = fixes[i]
    dx = dy = 0.0
    pairs = 0
    # Interpolate at the fix time so unequal sample intervals preserve constant velocity.
    for step in range(1, min(4, i, len(fixes)-1-i) + 1):
        left, right = fixes[i-step], fixes[i+step]
        before, after = fix.time-left.time, right.time-fix.time
        if max(before, after) > window or not nearby[i-step] or not nearby[i+step]:
            break
        weight = before / (before + after)
        dx += (left.x-fix.x) + weight*(right.x-left.x)
        dy += (left.y-fix.y) + weight*(right.y-left.y)
        pairs += 1
    if not pairs:
        return fix
    # Each pair represents two observations; the center has unit weight.
    count = 1 + 2*pairs
    dx, dy = 2*dx/count, 2*dy/count
    # Keep the observation at sharp turns or jumps inconsistent with GPS noise.
    if math.hypot(dx, dy) > 2*sigma:
        return fix
    return Fix(fix.time, fix.x+dx, fix.y+dy)


def _keeps_moving(cluster):
    # A sampled bend can have a short endpoint chord even with uninterrupted progress.
    steps = [(b.x-a.x, b.y-a.y) for a, b in pairwise(cluster) if a.distance(b) > 0]
    return len(steps) >= 4 and all(
        dx*ux + dy*uy > 0 for (dx, dy), (ux, uy) in pairwise(steps)
    )


def _anchor_stops(fixes, nearby, positions, radius):
    # Anchor a sustained cluster to one position; isolated pairs still carry motion.
    start = 0
    while start < len(fixes):
        end = start + 1
        while (end < len(fixes) and nearby[start] and nearby[end]
               and fixes[end].time-fixes[end-1].time <= 30
               and fixes[start].distance(fixes[end]) <= radius):
            end += 1
        if end-start >= 3 and fixes[end-1].time-fixes[start].time >= 5:
            cluster = fixes[start:end]
            # Preserve slow, straight progress. Jitter typically reverses within the cluster.
            travel = sum(a.distance(b) for a, b in pairwise(cluster))
            short_chord = cluster[0].distance(cluster[-1]) < 0.85*travel
            if travel == 0 or (short_chord and not _keeps_moving(cluster)):
                x, y = median(f.x for f in cluster), median(f.y for f in cluster)
                positions[start:end] = [Fix(f.time, x, y) for f in cluster]
        start = end


def _candidates(graph, edges, fix, position, radius):
    result = []
    for edge in edges:
        c = graph.project(edge, position.x, position.y)
        if position is not fix:
            # Score and report the residual to the measured GPS fix.
            residual = math.hypot(c.x-fix.x, c.y-fix.y)
            c = (replace(c, distance=residual) if residual <= radius
                 else graph.project(edge, fix.x, fix.y))
        result.append(c)
    return sorted(result, key=lambda c: (c.distance, c.edge))


def _course(points, nearby, i, sigma):
    # A centered displacement suppresses jitter. Ignore sub-noise displacements.
    a = points[i-1] if i and nearby[i-1] else points[i]
    b = points[i+1] if i+1 < len(points) and nearby[i+1] else points[i]
    return bearing(b.x-a.x, b.y-a.y) if a.distance(b) > 2*sigma else None


def match(graph, fixes, cfg=DEFAULT_CONFIG, optimized=True):
    router = Router(graph, optimized)
    log_beta = math.log(cfg.beta)
    # Raw fixes determine candidate eligibility and breaks. Filtered fixes guide the snaps.
    nearby = [graph.nearby_edges(f.x, f.y, cfg.radius) for f in fixes]
    positions = [_position(fixes, nearby, i, cfg.smooth_window_s, cfg.sigma)
                 if edges and cfg.smooth_window_s else fixes[i] for i, edges in enumerate(nearby)]
    if cfg.anchor_stops:
        _anchor_stops(fixes, nearby, positions, cfg.sigma/2)
    states, starts = [None]*len(fixes), set()
    layers, scores = [], []
    tied_edges = {}

    def finish():
        if layers:
            k = max(range(len(scores)), key=scores.__getitem__)
            # Trace score ties through the whole segment: later ramp evidence can resolve a deck.
            optimal = {j for j, score in enumerate(scores) if score == scores[k]}
            for i, candidates, parents, ties in reversed(layers):
                if len(optimal) > 1:
                    tied_edges[i] = sorted(candidates[j].edge for j in optimal)
                optimal = {p for j in optimal for p in ties.get(j, (parents[j],))}
                states[i] = candidates[k]
                k = parents[k]
            layers.clear()

    for i, fix in enumerate(fixes):
        if not nearby[i]:
            finish()
            scores = []
            continue
        position = positions[i]
        current = _candidates(graph, nearby[i], fix, position, cfg.radius)
        heading = _course(positions, nearby, i, cfg.sigma) if cfg.heading_sigma else None
        observations = [emission(c, cfg, heading) for c in current]
        parents = [-1]*len(current)
        ties = {}
        next_scores = [-math.inf]*len(current)
        if layers:
            chord = positions[i-1].distance(position)
            limit = cfg.leg_limit(fixes[i-1], fix)
            previous = layers[-1][1]
            for j, dest in enumerate(current):
                for k, src in enumerate(previous):
                    if not math.isfinite(scores[k]):
                        continue
                    distance, _ = router.connect(src, dest, limit)
                    score = scores[k] - abs(distance-chord)/cfg.beta - log_beta
                    if score > next_scores[j]:
                        next_scores[j], parents[j] = score, k
                        ties.pop(j, None)
                    elif parents[j] >= 0 and score == next_scores[j]:
                        ties.setdefault(j, [parents[j]]).append(k)
            if all(p == -1 for p in parents):
                finish()
        if not layers:
            starts.add(i)
            next_scores = observations
        else:
            next_scores = [s+e for s, e in zip(next_scores, observations, strict=True)]
        scores = next_scores
        layers.append((i, current, parents, ties))
    finish()
    result = reconstruct(states, starts, fixes, router, cfg.limit, cfg.leg_limit)
    result.tied_edges = tied_edges
    return result
