import pytest
from shapely.geometry import LineString

from hmm_mm.graph import Edge, RoadGraph
from hmm_mm.hmm import Config, match
from hmm_mm.preprocess import Fix


def road(name, a, b, coords):
    line = LineString(coords)
    return Edge(name, a, b, line, line.length)


@pytest.mark.parametrize("optimized", [True, False])
def test_identical_decks_report_tie_until_an_exit_resolves_it(optimized):
    graph = RoadGraph(
        [
            road("deck", "a", "b", [(0, 0), (100, 0)]),
            road("street", "c", "d", [(0, 0), (100, 0)]),
            road("exit", "b", "e", [(100, 0), (120, 30)]),
        ]
    )
    fixes = [Fix(0, 10, 0), Fix(5, 50, 0), Fix(10, 90, 0)]
    cfg = Config(radius=6)
    overlap = match(graph, fixes, cfg, optimized)
    assert overlap.tied_edges == dict.fromkeys(range(3), ["deck", "street"])
    resolved = match(graph, [*fixes, Fix(15, 119, 29)], cfg, optimized)
    assert resolved.tied_edges == {}
    assert [s.edge for s in resolved.states] == ["deck", "deck", "deck", "exit"]


def test_equal_histories_can_merge_onto_one_road():
    graph = RoadGraph(
        [
            road("deck", "a", "b", [(0, 0), (100, 0)]),
            road("street", "a", "b", [(0, 0), (100, 0)]),
            road("after", "b", "c", [(100, 0), (150, 0)]),
        ]
    )
    result = match(graph, [Fix(0, 50, 0), Fix(10, 130, 0)], Config(radius=4))
    assert result.tied_edges == {0: ["deck", "street"]}


def test_long_tunnel_budget_remains_subject_to_travel_time():
    graph = RoadGraph([road("tube", "a", "b", [(0, 0), (3000, 0)])])
    track = [Fix(0, 0, 0), Fix(180, 3000, 0)]
    assert match(graph, track).break_reasons[-1] == "no_route_within_budget"
    assert match(graph, track, Config(max_route=3500)).break_reasons[-1] is None
    assert (
        match(graph, [track[0], Fix(1, 3000, 0)], Config(max_route=3500)).break_reasons[-1]
        == "speed_limit"
    )
