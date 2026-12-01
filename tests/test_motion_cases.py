import pytest
from motion_replay import motion_cases

from hmm_mm.hmm import match


@pytest.mark.parametrize("name,graph,fixes,truth", list(motion_cases()),
                         ids=lambda x: x if isinstance(x, str) else None)
def test_stop_or_progress_through_full_decoder(name, graph, fixes, truth):
    result = match(graph, fixes)
    expected = graph.edges["out"].length if name != "Parked with jitter" else 0
    assert sum(s.end-s.start for s in result.route) == pytest.approx(expected)
    assert result.segments == [0]*len(fixes)
    assert result == match(graph, fixes, optimized=False)
    if expected:
        assert all(s.edge == "out" for s in result.route if s.end > s.start)
    else:
        assert all(s.x == pytest.approx(truth[0][0]) for s in result.states)
