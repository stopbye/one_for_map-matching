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

def test_receiver_course_disambiguates_opposite_directions_at_one_fix():
    graph = RoadGraph([
        road("east", "a", "b", [(0, 0), (100, 0)]),
        road("west", "b", "a", [(100, 0), (0, 0)]),
    ])
    assert match(graph, [Fix(0, 50, 0, 270)]).states[0].edge == "west"
    assert match(graph, [Fix(0, 50, 0, 90)]).states[0].edge == "east"
    assert match(graph, [Fix(0, 50, 0, 368)]).tied_edges == {0: ["east", "west"]}

def test_short_gap_receiver_speed_changes_competing_route_lengths():
    graph = RoadGraph([
        road("straight", "a", "b", [(0, 0), (100, 0)]),
        road("bend", "c", "d", [(0, 0), (0, 75), (100, 75), (100, 0)]),
    ])
    cfg = Config(radius=2, heading_sigma=None)
    gps = [Fix(0, 0, 0), Fix(10, 100, 0)]
    assert match(graph, gps, cfg).states[0].edge == "straight"
    driving = [Fix(0, 0, 0, speed_mps=40), Fix(10, 100, 0, speed_mps=40)]
    assert match(graph, driving, cfg).states[0].edge == "bend"

def test_complete_path_margin_uses_future_evidence_and_resets_after_gap():
    graph = RoadGraph([
        road("low", "a", "b", [(0, 0), (100, 0)]),
        road("high", "c", "d", [(0, 4), (100, 4)]),
    ])
    fixes = [Fix(0, 10, 2), Fix(10, 50, 0), Fix(20, 1000, 500), Fix(30, 90, 2)]
    result = match(graph, fixes, Config(sigma=2, radius=6, heading_sigma=None), confidence=True)
    # Same-length parallel roads; only the second residual distinguishes complete histories.
    assert result.road_margins == pytest.approx({0: 2, 1: 2, 3: 0})
    assert result.states == match(graph, fixes, Config(sigma=2, radius=6, heading_sigma=None)).states
