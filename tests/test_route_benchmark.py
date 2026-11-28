from types import SimpleNamespace

import pytest
from seattle import score


@pytest.mark.parametrize(
    ("prediction", "missing", "extra"),
    [
        (["a+", "b+", "a+"], 0, 0),
        (["a+", "a+", "b+"], 10, 10),
        (["a+", "b+", "a-"], 10, 10),
        (["a+", "b+"], 10, 0),
        ([], 50, 0),
    ],
)
def test_ordered_error_weights_direction_and_repeated_edges(prediction, missing, extra):
    edges = {
        key: SimpleNamespace(length=size) for key, size in [("a+", 10), ("a-", 10), ("b+", 30)]
    }
    actual = score(["a+", "b+", "a+"], prediction, edges)
    assert (actual["missing_m"], actual["extra_m"]) == (missing, extra)
    assert actual["ordered_error"] == pytest.approx((missing + extra) / 50)
