import pytest

from hmm_mm.preprocess import Fix, LocalPlane, clean_track, gcj02_to_wgs84, wgs84_to_gcj02


def test_beijing_reference_and_inverse():
    wgs = 116.404, 39.915
    gcj = 116.41024449916938, 39.91640428150164
    assert wgs84_to_gcj02(*wgs) == pytest.approx(gcj, abs=1e-7, rel=0)
    assert gcj02_to_wgs84(*gcj) == pytest.approx(wgs, abs=1e-7, rel=0)
    assert gcj02_to_wgs84(-120, 45) == (-120, 45)


def test_local_plane_scale_and_inverse():
    plane = LocalPlane(10, 60)
    x, y = plane.project(10.001, 60.001)
    assert (x, y) == pytest.approx((55.6, 111.2), abs=.03)
    assert plane.inverse(x, y) == pytest.approx((10.001, 60.001))


def test_dwell_and_spike_are_independent():
    a, b, c, d = [Fix(t, x, 0) for t, x in enumerate((0, 1, 500, 12))]
    assert clean_track([a,b,c,d]) == [a,b,c,d]
    assert clean_track([a,b,c,d], dwell_m=2) == [a,c,d]
    assert clean_track([a,b,c,d], spike_mps=25) == [a,b,d]
    assert clean_track([a,b,c,d], 2, 25) == [a,d]
    with pytest.raises(ValueError, match="increase"):
        clean_track([b,a])
