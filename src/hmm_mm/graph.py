"""Directed LineStrings indexed in a common local metric plane."""

import csv
import json
import math
from collections import defaultdict
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

from shapely import STRtree, from_wkt
from shapely.geometry import LineString, Point

from .preprocess import LocalPlane, bearing, normalize


@dataclass(frozen=True, slots=True)
class Edge:
    id: str
    start: str
    end: str
    line: LineString
    length: float


@dataclass(frozen=True, slots=True)
class Candidate:
    edge: str
    x: float
    y: float
    offset: float
    distance: float
    bearing: float


class RoadGraph:
    def __init__(self, edges, plane=None):
        ordered = sorted(edges, key=lambda e: e.id)
        self.edges = {e.id: e for e in ordered}
        if not ordered or len(self.edges) != len(ordered):
            raise ValueError("Provide at least one edge and unique edge IDs")
        self.plane = plane
        self.adj = defaultdict(list)
        self._edges = ordered
        self._segments = {}
        for edge in ordered:
            if not math.isfinite(edge.length) or edge.length <= 0:
                raise ValueError(f"Invalid length on {edge.id}")
            segments = []
            along = 0.0
            coords = list(edge.line.coords)
            for (x, y), (u, v) in pairwise(coords):
                dx, dy = u-x, v-y
                size = math.hypot(dx, dy)
                if not math.isfinite(size):
                    raise ValueError(f"Invalid geometry on {edge.id}")
                if size:
                    segments.append((x, y, dx/size, dy/size, size, along, bearing(dx, dy)))
                    along += size
            if not segments:
                raise ValueError(f"Empty geometry on {edge.id}")
            self._segments[edge.id] = segments, along
            self.adj[edge.start].append(edge)
        self._tree = STRtree([e.line for e in ordered])

    def nearby_edges(self, x, y, radius):
        if not math.isfinite(radius) or radius <= 0:
            raise ValueError("Candidate radius must be finite and positive")
        indices = self._tree.query(Point(x, y), predicate="dwithin", distance=radius)
        return [self._edges[index] for index in indices]

    def project(self, edge, x, y):
        segments, geom_length = self._segments[edge.id]
        best = None
        for sx, sy, ux, uy, size, along, angle in segments:
            t = min(size, max(0.0, (x-sx)*ux + (y-sy)*uy))
            px, py = sx+t*ux, sy+t*uy
            dist = math.hypot(x-px, y-py)
            if best is None or dist < best.distance:
                offset = min(edge.length, (along+t)/geom_length * edge.length)
                best = Candidate(edge.id, px, py, offset, dist, angle)
        return best

    def candidates(self, x, y, radius):
        result = [self.project(e, x, y) for e in self.nearby_edges(x, y, radius)]
        return sorted(result, key=lambda c: (c.distance, c.edge))

    @classmethod
    def load(cls, path, crs="wgs84"):
        path = Path(path)
        with path.open(encoding="utf-8-sig", newline="") as stream:
            if path.suffix.lower() == ".csv":
                rows = [(row, from_wkt(row.get("geometry") or row["polyline"]))
                        for row in csv.DictReader(stream)]
            else:
                rows = []
                for feature in json.load(stream)["features"]:
                    geo = feature["geometry"]
                    if geo["type"] != "LineString":
                        raise ValueError("Supply the link layer with LineString geometry")
                    rows.append((feature["properties"], LineString(geo["coordinates"])))
        edges, plane = [], None
        for i, (row, line) in enumerate(rows, 1):
            if line.geom_type != "LineString" or line.is_empty:
                raise ValueError(f"Expected a LineString at row {i}")
            coords = [normalize(lon, lat, crs) for lon, lat in line.coords]
            if plane is None:
                plane = LocalPlane(*coords[0])
            geometry = LineString([plane.project(*p) for p in coords])
            length = row.get("length")
            edges.append(Edge(str(row.get("link_id") or row.get("edge_id") or f"link_{i}"),
                              str(row["from_node"]), str(row["to_node"]), geometry,
                              geometry.length if length in (None, "") else float(length)))
        return cls(edges, plane)
