"""Audit Chengdu cadence and screen candidate corridors without exporting fixes or vehicles."""

import argparse
import json
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from urllib.request import Request, urlopen
from xml.etree import ElementTree as ET

import numpy as np
import pyarrow.parquet as pq
from chengdu import OUT, PLANE, archive_inputs
from corridor_routes import Branch, Corridor, gate
from shapely import STRtree
from shapely.geometry import LineString, Point

from hmm_mm import Edge, Fix, RoadGraph

AS_OF = '2022-06-24T12:00:00Z'
OSM = 'https://api.openstreetmap.org/api/0.6'
CORRIDORS = {
    'shuanggui_eastbound': ('east', 132645281, 506597836, (104.1150, 104.1182)),
    'chengwen_westbound': ('west', 236041781, 871590556, (104.0180, 104.0120)),
    'north_ring_eastbound': ('north', 920011797, 890791675, (104.0790, 104.0825)),
}
BOXES = {'east': '104.111,30.632,104.124,30.649', 'west': '103.995,30.665,104.025,30.677',
         'north': '104.055,30.683,104.085,30.697'}
MAX_SCREEN_GAP = 90


def osm_xml(folder, filename, endpoint):
    path = folder / filename
    if not path.exists():
        request = Request(f'{OSM}/{endpoint}', headers={
            'User-Agent': 'hmm-mm corridor benchmark (https://github.com/stopbye/one_for_map-matching)'
        })
        with urlopen(request, timeout=40) as response:
            path.write_bytes(response.read())
    return ET.parse(path)


def historical_record(records):
    choices = [item for item in records if item.get('timestamp') <= AS_OF]
    record = max(choices, key=lambda item: int(item.get('version')))
    if record.get('visible') == 'false':
        raise ValueError('OSM object was deleted at the target timestamp')
    return record


def historical_roads(folder, region, way_ids):
    current = osm_xml(folder, f'osm-current-{region}.xml', f'map?bbox={BOXES[region]}')
    nodes = {n.get('id'): n for n in current.findall('node') if n.get('timestamp') <= AS_OF}
    ways = [historical_record(osm_xml(folder, f'way-{wid}-history.xml', f'way/{wid}/history')
                             .findall('way')) for wid in way_ids]
    missing = {nd.get('ref') for way in ways for nd in way.findall('nd')} - nodes.keys()

    def history(nid):
        doc = osm_xml(folder, f'node-{nid}-history.xml', f'node/{nid}/history')
        return nid, historical_record(doc.findall('node'))

    # An unchanged way can still reference a moved node; restore both histories.
    with ThreadPoolExecutor(max_workers=4) as pool:
        nodes.update(pool.map(history, sorted(missing)))
    for way in ways:
        selected = [nodes[nd.get('ref')] for nd in way.findall('nd')]
        coords = [(float(node.get('lon')), float(node.get('lat'))) for node in selected]
        tags = {tag.get('k'): tag.get('v') for tag in way.findall('tag')}
        yield dict(id=int(way.get('id')), version=int(way.get('version')),
                   timestamp=way.get('timestamp'), node_versions_sha256=sha256(
                       '|'.join(f"{n.get('id')}:{n.get('version')}" for n in selected).encode()
                   ).hexdigest(), history_nodes=sum(nd.get('ref') in missing for nd in way.findall('nd')),
                   tags={k: tags.get(k) for k in ('name', 'highway', 'oneway', 'bridge', 'layer')}), coords


def distance_summary(values):
    if not len(values):
        return None
    return {f'p{p}': round(float(np.percentile(values, p)), 3) for p in (10, 50, 90)}


def scan_passages(frame, a, b, corridor):
    vector = b - a
    length = np.linalg.norm(vector)
    axis = vector / length
    mx, my = PLANE.project(PLANE.lon0+1, PLANE.lat0+1)
    x = (frame.lon.to_numpy() - PLANE.lon0) * mx - a[0]
    y = (frame.lat.to_numpy() - PLANE.lat0) * my - a[1]
    along = x*axis[0] + y*axis[1]
    lateral = x*axis[1] - y*axis[0]
    selected = (along >= -120) & (along <= length+120) & (abs(lateral) <= 75)
    rows = frame.loc[selected, ['numbers', 'gnss_time']].copy()
    rows['along'] = along[selected]
    rows['x'], rows['y'] = x[selected]+a[0], y[selected]+a[1]
    split = ((rows.numbers != rows.numbers.shift()) | (rows.index.to_series().diff() != 1)
             | (rows.gnss_time.diff().dt.total_seconds() > MAX_SCREEN_GAP)
             | (rows.along.diff() < -35)).cumsum()
    extents = rows.groupby(split).along.agg(['min', 'max'])
    bracketed = extents.index[(extents['min'] <= 0) & (extents['max'] >= length)]
    trips, vehicles, nfix, hours = [], set(), [], {}
    route_support = defaultdict(lambda: dict(passages=0, observed_seconds=0.0, slow_observed=0))
    for _, track in rows.loc[split.isin(bracketed)].groupby(split):
        t = (track.gnss_time - track.gnss_time.iloc[0]).dt.total_seconds().to_numpy()
        d = track.along.to_numpy()
        crossings = []
        for section in (0, length):
            hits = np.flatnonzero((d[:-1] <= section) & (d[1:] > section))
            candidates = [t[i] + (section-d[i])/(d[i+1]-d[i])*(t[i+1]-t[i]) for i in hits]
            crossings.append(next((v for v in candidates if not crossings or (
                crossings[0] is not None and v > crossings[0])), None))
        if None in crossings:
            continue
        observed_s = crossings[1]-crossings[0]
        trips.append(observed_s)
        nfix.append(len(track))
        vehicles.add(track.numbers.iloc[0])
        hour = int(track.gnss_time.iloc[0].hour)
        hours[hour] = hours.get(hour, 0) + 1
        fixes = [Fix(*values) for values in zip(t, track.x, track.y, strict=True)]
        scores = corridor.score(fixes)
        support = '+'.join(layer for layer, score in scores.items() if score is not None) or 'neither'
        bucket = route_support[support]
        bucket['passages'] += 1
        bucket['observed_seconds'] += observed_s
        bucket['slow_observed'] += int(length/observed_s < 15/3.6)
    return dict(projected_gate_distance_m=round(length, 1), candidate_passages=len(trips),
                distinct_vehicles=len(vehicles), with_at_least_three_fixes=sum(n >= 3 for n in nfix),
                approximate_observed_s=distance_summary(trips), by_archive_hour=hours,
                two_centreline_route_support={key: dict(values, observed_seconds=round(
                    values['observed_seconds'], 3)) for key, values in sorted(route_support.items())})


def corridor_screen(frame, folder, network):
    # Compare archived map geometry with both historical OSM layers without inferring a layer label.
    features = json.loads(network.read_bytes())['features']
    road_lines = [LineString(f['geometry']['coordinates']) for f in features]
    tree = STRtree(road_lines)
    output = {}
    for name, (region, upper, surface, longitudes) in CORRIDORS.items():
        roads = list(historical_roads(folder, region, (upper, surface)))
        lines = [LineString(coords) for _, coords in roads]
        sections = [LineString([(lon, 30.55), (lon, 30.80)]) for lon in longitudes]
        positions = [[line.intersection(section) for section in sections] for line in lines]
        xy = np.array([[PLANE.project(p.x, p.y) for p in road] for road in positions])
        gates = xy.mean(axis=0)
        for (record, _), line, pts in zip(roads, lines, positions, strict=True):
            offsets = [line.project(p) for p in pts]
            if offsets[0] >= offsets[1] or record['tags']['oneway'] != 'yes':
                raise ValueError(f'Gate order does not follow the historical road in {name}')
            probe = [line.interpolate(float(f)) for f in np.linspace(*offsets, num=21)]
            nearest = [road_lines[tree.nearest(p)] for p in probe]
            residual = [LineString([PLANE.project(*p) for p in road.coords]).distance(
                Point(PLANE.project(p.x, p.y))) for p, road in zip(probe, nearest, strict=True)]
            record.update(gate_lonlat=[[p.x, p.y] for p in pts], archive_map_residual_m=distance_summary(residual))
        # Only the two historically verified centre lines enter this feasibility diagnostic.
        edges = []
        for layer, (_, coordinates) in zip(('upper', 'surface'), roads, strict=True):
            line = LineString([PLANE.project(*p) for p in coordinates])
            edges.append(Edge(layer, f'{layer}/start', f'{layer}/end', line, line.length))
        graph = RoadGraph(edges)
        branches = tuple(Branch(edge.id, tuple(gate(graph, edge.id,
                                                  edge.line.project(Point(p), normalized=True))
                                              for p in xy[j]), frozenset({edge.id}))
                         for j, edge in enumerate(edges))
        output[name] = dict(upper=roads[0][0], surface=roads[1][0],
                            layer_gate_separation_m=np.linalg.norm(xy[0]-xy[1], axis=1).tolist(),
                            **scan_passages(frame, *gates, Corridor(graph, branches)))
    return output

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--corridors', action='store_true')
    parser.add_argument('--map-cache', type=Path, default=OUT)
    parser.add_argument('--output', type=Path, default=OUT / 'pilot-feasibility.json')
    parser.add_argument('--cadence-output', type=Path, help='Export only aggregate replay cadence')
    args = parser.parse_args()
    parquet, network = archive_inputs()
    frame = pq.read_table(
        parquet, columns=["numbers", "gnss_time", "lon", "lat"]
    ).to_pandas()
    frame = (
        frame.dropna()
        .drop_duplicates(["numbers", "gnss_time"])
        .sort_values(["numbers", "gnss_time"])
        .reset_index(drop=True)
    )
    gaps = frame.groupby("numbers").gnss_time.diff().dt.total_seconds()
    stats = {}
    for seconds in [5, 10]:
        # Each run must have at least five intervals, all within the gap limit.
        run = (gaps.isna() | (gaps > seconds)).cumsum()
        eligible = frame.loc[run.groupby(run).transform("size").ge(6)]
        groups = eligible.groupby(run.loc[eligible.index])
        first, last = groups.first(), groups.last()
        displacement = np.hypot((last.lon - first.lon) * 95650, (last.lat - first.lat) * 111195)
        moving = first.loc[displacement >= 100]
        stats[seconds] = dict(
            runs=len(first), moving_runs=len(moving), vehicles=moving.numbers.nunique()
        )
    result = dict(
        first=str(frame.gnss_time.min()),
        last=str(frame.gnss_time.max()),
        unique_fixes=len(frame),
        median_gap_s=gaps.median(),
        positive_intervals=int((gaps > 0).sum()),
        positive_gap_histogram_s=gaps.loc[gaps.between(.5, 300)].round().astype(int)
        .value_counts().sort_index().to_dict(),
        intervals_above_300_s=int((gaps > 300).sum()),
        runs=stats,
    )
    if args.corridors:
        args.map_cache.mkdir(parents=True, exist_ok=True)
        result.update(osm_as_of=AS_OF, corridors=corridor_screen(frame, args.map_cache, network))
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False) + '\n',
                           encoding='utf-8')
    if args.cadence_output:
        histogram = {s: n for s, n in result['positive_gap_histogram_s'].items()
                     if 1 <= s <= MAX_SCREEN_GAP}
        cadence = dict(source='Chengdu local taxi archive, 2022-06-24 to 2022-06-25',
                       median_gap_s=result['median_gap_s'], max_replay_gap_s=MAX_SCREEN_GAP,
                       positive_intervals=result['positive_intervals'],
                       intervals_used_in_replay=sum(histogram.values()),
                       positive_gap_histogram_s=histogram)
        args.cadence_output.write_text(json.dumps(cadence, indent=2) + '\n', encoding='utf-8')
    print(f'{len(frame):,} unique observations, median interval {gaps.median():g} s')


if __name__ == "__main__":
    main()
