from dataclasses import replace

import pytest
from corridor_replay import GEOMETRIES, fixture, observed_duration
from corridor_routes import classify_route
from selective_time import Event, keep_seconds, summarize

from hmm_mm import Config, Fix, match


def test_competing_mid_routes_are_visible_with_identical_endpoint_candidates():
    model = fixture(GEOMETRIES['aligned'])
    fixes = [Fix(0, -50, 0), Fix(30, 490, 0)]
    cfg = Config(radius=5)

    baseline = match(model.graph, fixes, cfg, confidence=True)
    assert baseline.road_margins == {0: None, 1: None}
    assert classify_route(baseline, model.branches) in ('upper', 'surface')
    scores = model.score(fixes, cfg)
    assert scores['upper'] is not None
    assert scores['upper'] == pytest.approx(scores['surface'])


def test_competing_route_must_see_both_gates_and_meet_time_budgets():
    model = fixture(GEOMETRIES['upper_bend'])
    fixes = [Fix(0, -30, 0), Fix(25, 275, 49), Fix(50, 530, 0)]
    scores = model.score(fixes, Config(radius=5))
    assert scores['upper'] is not None
    assert scores['surface'] is None
    assert model.score(fixes[:2], Config(radius=5)) == dict(upper=None, surface=None)
    assert model.score([fixes[0], replace(fixes[-1], time=2)]) == dict(upper=None, surface=None)


def test_gate_clock_uses_noisy_observation_times_and_direction():
    fixes = [Fix(0, -10, 0), Fix(10, 10, 0), Fix(20, 40, 0)]
    assert observed_duration(fixes, (0, 25)) == pytest.approx(10)
    assert observed_duration(fixes, (25, 0)) is None


def test_equal_observed_time_weights_the_boundary_and_uses_reference_seconds_for_loss():
    good = Event('a', '0', 'north', 30, 29, 'upper', 'upper', False, 1)
    bad = Event('b', '0', 'north', 70, 80, 'surface', 'upper', True, 2)
    unmatched = Event('c', '0', 'north', 20, 22, 'surface', None, True, 3)
    left = keep_seconds([good, bad], .5)
    right = keep_seconds([bad, good], .5)
    a = summarize([good, bad, unmatched], left)
    b = summarize([good, bad, unmatched], right)
    assert a['observed_s'] == b['observed_s'] == 50
    assert a['coverage']['all'] == b['coverage']['all'] == pytest.approx(50 / 120)
    assert a['coverage']['slow'] == pytest.approx(20 / 90)
    assert a['wrong_s'] == pytest.approx(80 * 20 / 70)
    assert b['wrong_s'] == pytest.approx(80 * 50 / 70)
