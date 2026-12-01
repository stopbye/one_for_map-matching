import pytest
from worldwide import summarize


def test_trip_summary_distinguishes_typical_trip_from_pooled_metres():
    def trip(length, hmm, nearest):
        def method(error):
            return dict(ordered_error=error, missing_m=length*error, extra_m=0, unmatched=1)
        return dict(reference_m=length, fixes=10, methods={"hmm": method(hmm),
                                                           "nearest": method(nearest)})
    result = summarize([trip(100, 0, 0), trip(900, .2, .3)])
    assert result["hmm_beats_nearest"] == 1
    assert result["methods"]["hmm"] == pytest.approx(dict(median=.1, p90=.2, pooled=.18,
                                                         unmatched=2))
