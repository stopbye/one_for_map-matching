"""Geodetic normalization, city-scale projection and optional track cleaning."""

import math
from dataclasses import dataclass
from itertools import pairwise

EARTH_RADIUS = 6_371_008.8


def wgs84_to_gcj02(lon, lat):
    """Common GCJ-02 approximation, with the legacy mainland bounding box."""
    if not (73.66 < lon < 135.05 and 3.86 < lat < 53.55):
        return lon, lat
    x, y = lon - 105, lat - 35
    pi, sin = math.pi, math.sin
    ripple = (20 * sin(6 * x * pi) + 20 * sin(2 * x * pi)) * 2 / 3
    north = -100 + 2*x + 3*y + 0.2*y*y + 0.1*x*y + 0.2*math.sqrt(abs(x)) + ripple
    north += (20*sin(y*pi) + 40*sin(y*pi/3) + 160*sin(y*pi/12) + 320*sin(y*pi/30))*2/3
    east = 300 + x + 2*y + 0.1*x*x + 0.1*x*y + 0.1*math.sqrt(abs(x)) + ripple
    east += (20*sin(x*pi) + 40*sin(x*pi/3) + 150*sin(x*pi/12) + 300*sin(x*pi/30))*2/3
    rad = math.radians(lat)
    ecc = 0.006693421622965943
    scale = 1 - ecc * sin(rad)**2
    a = 6378245.0
    return (lon + math.degrees(east * math.sqrt(scale) / (a * math.cos(rad))),
            lat + math.degrees(north * scale**1.5 / (a * (1 - ecc))))


def gcj02_to_wgs84(lon, lat):
    """Iteratively invert the forward approximation in degrees."""
    x, y = lon, lat
    for _ in range(10):
        gx, gy = wgs84_to_gcj02(x, y)
        dx, dy = lon - gx, lat - gy
        x, y = x + dx, y + dy
        if max(abs(dx), abs(dy)) < 1e-9:
            break
    return x, y


def normalize(lon, lat, crs):
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
        raise ValueError("Invalid longitude or latitude")
    if crs == "gcj02":
        return gcj02_to_wgs84(lon, lat)
    if crs == "wgs84":
        return lon, lat
    raise ValueError(f"Unknown CRS {crs!r}")


@dataclass(frozen=True)
class LocalPlane:
    lon0: float
    lat0: float

    def project(self, lon, lat):
        return (EARTH_RADIUS * math.radians(lon-self.lon0) * math.cos(math.radians(self.lat0)),
                EARTH_RADIUS * math.radians(lat-self.lat0))

    def inverse(self, x, y):
        return (self.lon0 + math.degrees(x / (EARTH_RADIUS * math.cos(math.radians(self.lat0)))),
                self.lat0 + math.degrees(y / EARTH_RADIUS))


@dataclass(frozen=True, slots=True)
class Fix:
    time: float
    x: float
    y: float
    heading: float | None = None
    speed_mps: float | None = None

    def distance(self, other):
        return math.hypot(self.x-other.x, self.y-other.y)


def bearing(dx, dy):
    """Degrees clockwise from north."""
    return math.degrees(math.atan2(dx, dy)) % 360


def clean_track(points, dwell_m=0.0, spike_mps=0.0):
    """Return retained fixes. A spike requires two fast legs and a plausible bypass."""
    if min(dwell_m, spike_mps) < 0:
        raise ValueError("Filter limits must be nonnegative")
    if any(not all(map(math.isfinite, (p.time, p.x, p.y))) for p in points):
        raise ValueError("A fix must have finite time and coordinates")
    if any(p.time >= q.time for p, q in pairwise(points)):
        raise ValueError("Fix times must increase strictly")
    kept = []
    for i, point in enumerate(points):
        if kept and spike_mps and i+1 < len(points):
            before, after = kept[-1], points[i+1]
            if (before.distance(point) > spike_mps * (point.time-before.time)
                    and point.distance(after) > spike_mps * (after.time-point.time)
                    and before.distance(after) <= spike_mps * (after.time-before.time)):
                continue
        if dwell_m and kept and kept[-1].distance(point) <= dwell_m:
            continue
        kept.append(point)
    return kept
