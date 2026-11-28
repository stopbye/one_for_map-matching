import pytest
from shapely.geometry import LineString

from hmm_mm.baseline import nearest
from hmm_mm.graph import Edge, RoadGraph
from hmm_mm.hmm import Config, emission, estimate_sigma, match
from hmm_mm.metrics import evaluate
from hmm_mm.preprocess import Fix
from hmm_mm.routing import Match, Span


def parallel():
    return RoadGraph([Edge("low","a","b",LineString([(0,0),(100,0)]),100),
                      Edge("high","c","d",LineString([(0,10),(100,10)]),100)])


def test_analytic_viterbi_optimum_requires_backtracking():
    # Two disconnected eastbound roads. Only all-low and all-high are feasible.
    # Their transition scores coincide. Squared residual sums are 81 and 201.
    g = parallel()
    fixes = [Fix(0,10,0),Fix(1,30,9),Fix(2,50,0)]
    cfg = Config(radius=15,sigma=5,heading_sigma=None)
    assert [c.edge for c in nearest(g,fixes,cfg).states] == ["low","high","low"]
    result = match(g,fixes,cfg)
    assert [c.edge for c in result.states] == ["low"]*3
    assert result == match(g,fixes,cfg,optimized=False)
    assert result.segments == [0,0,0]


def test_breakage_with_unreachable_layer_and_empty_layer():
    fixes = [Fix(0,10,0),Fix(1,20,0),Fix(2,30,10),Fix(3,1000,999),Fix(4,70,0),Fix(5,80,0)]
    result = match(parallel(),fixes,Config(radius=2))
    assert [c.edge if c else None for c in result.states] == ["low","low","high",None,"low","low"]
    assert result.segments == [0,0,1,None,2,2]
    assert result.legs[2:5] == [(),(),()]


def test_heading_prefers_forward_and_mad_is_robust():
    g = parallel()
    c, = g.candidates(50,0,1)
    assert emission(c,Config(),90) > emission(c,Config(),270)
    assert estimate_sigma([0,2,-2,3,10000]) == pytest.approx(2/0.67449)
    assert estimate_sigma([0,0,0]) == 1
    assert match(g,[]).states == []


@pytest.mark.parametrize("decoder", [match, nearest])
def test_route_budget_depends_on_elapsed_time(decoder):
    graph = RoadGraph([Edge("road", "a", "b", LineString([(0, 0), (1000, 0)]), 1000)])
    origin = Fix(0, 100, 0)
    fast = decoder(graph, [origin, Fix(1, 600, 0)])
    assert fast.segments == [0, 1] and fast.legs[1] == ()
    assert fast.break_reasons == ["start", "speed_limit"]
    valid = decoder(graph, [origin, Fix(60, 600, 0)])
    assert valid.route == [Span("road", 100, 600)]
    assert valid.break_reasons == ["start", None]


def test_stop_anchor_preserves_timestamps_and_slow_forward_motion():
    graph = parallel()
    stopped = [Fix(i*10, x, 0) for i, x in enumerate((20, 40, 42, 39, 41, 70))]
    result = match(graph, stopped, Config(radius=5))
    assert [c.offset for c in result.states] == pytest.approx([20, 40.5, 40.5, 40.5, 40.5, 70])
    assert result.segments == [0] * len(stopped)
    slow = [Fix(i*3, 20+i, 0) for i in range(7)]
    assert [c.offset for c in match(graph, slow).states] == pytest.approx([p.x for p in slow])


def test_rmf_counts_partial_edges_and_repeated_traversals():
    truth = [Span("out",0,10), Span("out",0,6)]
    result = Match([None],[None],[(Span("out",4,10),Span("other",0,3))])
    stats = evaluate(truth,["out"],result)
    assert (stats.missing_m,stats.added_m,stats.rmf,stats.matched_length_ratio,
            stats.edge_accuracy) == (10,3,13/16,6/16,0)


def test_rmf_disjoint_offsets_on_same_edge():
    result = Match([None],[None],[(Span("a",5,10),)])
    assert evaluate([Span("a",0,5)],["a"],result).rmf == 2

def test_log_decoder_survives_tiny_joint_probability():
    graph = parallel()
    fixes = [Fix(t, t/20, 4.0) for t in range(1500)]
    result = match(graph, fixes, Config(radius=8, sigma=0.25, heading_sigma=None))
    assert result.segments == [0] * len(fixes)
    assert all(c.edge == "low" for c in result.states)


def test_empty_layers_preserve_all_observations():
    result = match(parallel(), [Fix(0, 1500, 500), Fix(1, 1501, 500)])
    assert result.states == [None, None]
    assert result.segments == [None, None]
    assert result.route == []


def test_dense_one_way_jitter_keeps_one_legal_route():
    graph = parallel()
    fixes = [Fix(t, x, 0) for t, x in enumerate([10, 22, 19, 35, 47, 55, 68])]
    cfg = Config(radius=9, sigma=6)
    raw = match(graph, fixes, Config(radius=9, sigma=6, smooth_window_s=0))
    assert raw.segments == [0, 0, 1, 1, 1, 1, 1]
    result = match(graph, fixes, cfg)
    assert result == match(graph, fixes, cfg, optimized=False)
    assert result.segments == [0] * len(fixes)
    assert sum(s.end-s.start for s in result.route) == pytest.approx(58)
    for fix, c in zip(fixes, result.states, strict=True):
        assert c.edge == "low"
        assert c.distance == pytest.approx(abs(fix.x-c.x))
        assert c.distance <= cfg.radius


def test_dense_smoothing_respects_missing_fixes_and_raw_search_radius():
    graph = parallel()
    cfg = Config(radius=2, sigma=15)
    # The center estimate would move outside the raw radius. Fall back to its raw snap.
    fixes = [Fix(0, 5, 0), Fix(1, 15, 0), Fix(2, 55, 0)]
    result = match(graph, fixes, cfg)
    assert result.states[1].offset == pytest.approx(15)
    gap = [Fix(3, 70, 5), Fix(4, 75, 0)]
    combined = match(graph, fixes + gap, cfg)
    assert combined.states[:3] == result.states
    assert combined.segments == [0, 0, 0, None, 1]


def test_nonuniform_constant_velocity_and_sparse_samples_keep_offsets():
    graph = parallel()
    times = [0, 0.5, 2, 3, 5]
    fixes = [Fix(t, 10 + 4*t, 0) for t in times]
    assert [c.offset for c in match(graph, fixes).states] == pytest.approx([f.x for f in fixes])
    sparse = [Fix(t*10, x, 0) for t, x in enumerate([10, 30, 25, 60])]
    assert match(graph, sparse) == match(graph, sparse, Config(smooth_window_s=0))
