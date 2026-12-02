import math

import pytest
from shapely.geometry import LineString

from hmm_mm.graph import Edge, RoadGraph
from hmm_mm.routing import Router, Span


@pytest.fixture
def graph():
    return RoadGraph([Edge("bend","a","b",LineString([(0,0),(10,0),(10,10)]),40),
                      Edge("east","b","c",LineString([(10,10),(30,10)]),20)])


def test_projection_bearing_and_declared_length(graph):
    c, = graph.candidates(12, 5, 2)
    assert (c.x, c.y, c.distance, c.offset, c.bearing) == (10,5,2,30,0)
    assert graph.candidates(12,5,1.9) == []
    assert graph.candidates(2,1,2)[0].bearing == 90


@pytest.mark.parametrize("optimized", [False, True])
def test_directed_partial_edge_routes(graph, optimized):
    router = Router(graph, optimized)
    a, = graph.candidates(5,0,1)
    b, = graph.candidates(20,10,1)
    assert router.connect(a,b,40,True) == (40,(Span("bend",10,40), Span("east",0,10)))
    assert math.isinf(router.connect(a,b,39)[0])
    assert math.isinf(router.connect(b,a)[0])
    a2, = graph.candidates(7,0,1)
    assert math.isinf(router.connect(a2,a)[0])


def test_loop_required_to_return_to_smaller_offset():
    g = RoadGraph([Edge("out","a","b",LineString([(0,0),(10,0)]),10),
                   Edge("back","b","a",LineString([(10,0),(0,0)]),10)])
    a = next(c for c in g.candidates(8,0,1) if c.edge=="out")
    b = next(c for c in g.candidates(2,0,1) if c.edge=="out")
    assert Router(g).connect(a,b,14,True) == (14,(Span("out",8,10),Span("back",0,10),Span("out",0,2)))


def test_cache_obeys_different_query_bounds(graph):
    r = Router(graph, cache_size=1)
    assert math.isinf(r.nodes("a","c",59)[0])
    assert math.isinf(r.nodes("a","c",40)[0])
    assert r.nodes("a","c",60) == (60,("bend","east"))
    assert math.isinf(r.nodes("a","c",59)[0])
    assert (r.searches, r.hits) == (2,2)
    r.nodes("b","c",30)
    assert len(r.cache)==1


@pytest.mark.parametrize("column", ["geometry","polyline"])
def test_original_csv_schemas(tmp_path, column):
    path = tmp_path/"links.csv"
    path.write_text(f'from_node,to_node,length,{column}\n1,2,100,"LINESTRING (10 60, 10.002 60)"\n')
    graph = RoadGraph.load(path)
    c, = graph.candidates(*graph.plane.project(10.001,60),1)
    assert c.edge == "link_1"
    assert c.offset == pytest.approx(50)
    assert c.bearing == 90

def test_crossing_with_distinct_nodes_is_not_a_junction():
    graph = RoadGraph([
        Edge("bridge", "south", "north", LineString([(10,-10),(10,10)]), 20),
        Edge("street", "west", "east", LineString([(0,0),(20,0)]), 20),
    ])
    street, = graph.candidates(5, 0, 1)
    bridge, = graph.candidates(10, 5, 1)
    assert math.isinf(Router(graph).connect(street, bridge)[0])

@pytest.mark.parametrize("budget", [0, 0.5, 3, 7, 30])
def test_dense_layer_distances_match_individual_routes(budget):
    edges = [Edge(str(i), str(i), str(i+1), LineString([(i, 0), (i+1, 0)]), 1)
             for i in range(12)]
    network = RoadGraph(edges)
    states = [network.project(e, int(e.id)+0.5, 0) for e in edges]
    router = Router(network)
    distance = router.layer_distance(states, states, budget)
    for source in states:
        for target in states:
            assert distance(source, target) == router.connect(source, target, budget)[0]
