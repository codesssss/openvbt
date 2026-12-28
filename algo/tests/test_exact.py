"""App database regressions. Expected boundaries never enter auto analysis."""
import json
from pathlib import Path

import pytest

from openvbt_algo.exact import (analyze, analyze_segment, number_phases,
                             segment_candidates, velocity_series)

FIXTURES = Path(__file__).parent / "fixtures"


def load(name):
    return json.loads((FIXTURES / f"{name}.json").read_text())


@pytest.mark.parametrize("name,count", [("deadlift", 1), ("squats", 5),
    ("commons_squat_20261110", 2), ("commons_deadlift_20261110", 2)])
def test_automatic_app_regression(name, count):
    f = load(name)
    actual = analyze(f["y_px"], f["effective_diameter_px"], f["plate_diameter_m"], f["fps"])
    assert actual["segmentation_mode"] == "automatic"
    assert actual["rep_count"] == count
    assert actual["complete_rep_count"] == f.get("expected_complete_rep_count", count)
    assert actual["incomplete_rep_numbers"] == f.get("expected_incomplete_rep_numbers", [])
    # Full equality checks 10 fields per phase, including original float bits,
    # peak indices and paired rep numbers. No approximate tolerance hides errors.
    assert actual["repetitions"] == f["expected"]
    if name == "squats":
        assert actual["velocity_loss"] == 17.592580213903734
    else:
        assert actual["velocity_loss"] == f.get("expected_velocity_loss")


def test_calibration_is_explicit_and_bbox_height_is_not_substituted():
    f = load("squats")
    result = analyze(f["y_px"], 181, .45, 30)
    assert result["calibration_source"] == "provided_effective_diameter"
    assert result["repetitions"] != f["expected"]


def test_supplied_boundaries_are_labeled_separately():
    f = load("squats")
    segments = [(r["start_frame"], r["end_frame"], bool(r["is_concentric"]))
                for r in f["expected"]]
    result = analyze(f["y_px"], 214, .45, 30, segments)
    assert result["segmentation_mode"] == "supplied_boundaries"
    assert result["repetitions"] == f["expected"]


@pytest.mark.parametrize("pause_frames", [15, 60, 150])
def test_inserting_standing_pause_only_shifts_later_phases(pause_frames):
    f = load("squats")
    # Insert a constant-height pause well before the first descent. The
    # threshold rules should not count it as eccentric motion or alter metrics.
    at = 30
    assert len(set(f["y_px"][at - 3:at + 4])) == 1
    y = f["y_px"][:at] + [f["y_px"][at]] * pause_frames + f["y_px"][at:]
    actual = analyze(y, 214, .45, 30)["repetitions"]
    for got, ref in zip(actual, f["expected"]):
        for field in ("start_frame", "end_frame", "peak_velocity_frame"):
            got[field] -= pause_frames
    assert actual == f["expected"]


def test_speed_threshold_equality_short_runs_and_small_rom():
    y = [float(-i * 10) for i in range(20)]
    # Exactly .03 is stationary for segmentation. Four moving samples fail;
    # five moving samples pass, with start after the trigger and end at equality.
    for speeds, expected in [([.03] * 20, []),
                             ([0.] * 3 + [.04] * 4 + [0.] * 13, []),
                             ([0.] * 3 + [.04] * 5 + [.03] * 12, [(4, 8, True)])]:
        assert segment_candidates(y, speeds, .001) == expected
    assert segment_candidates([z / 10 for z in y],
                              [0.] * 3 + [.04] * 5 + [0.] * 12, .001) == []


@pytest.mark.parametrize("opening", [True, False])
def test_pair_numbering_both_movement_orders_and_orphans(opening):
    dirs = [opening, not opening, opening, opening, not opening]
    segments = [(i * 20, i * 20 + 10, up) for i, up in enumerate(dirs)]
    numbers, order = number_phases(segments)
    assert numbers == [1, 1, 2, 3, 3]
    assert order == ("concentric_first" if opening else "eccentric_first")
    closing_first = [(0, 10, not opening), (20, 30, opening), (40, 50, not opening)]
    assert number_phases(closing_first, order)[0] == [1, 2, 2]


def test_true_equal_peaks_keep_first_frame_including_trigger():
    y = [float(-i * 8) for i in range(40)]
    v = velocity_series(y, .001, 30)
    assert len(set(v[3:30])) == 1
    rep = analyze_segment(y, v, 10, 30, .001, 30, 1, True)
    assert rep.peak_velocity_frame == 9


@pytest.mark.parametrize("diameter,fps", [(0, 30), (-1, 30), (float("nan"), 30),
                                         (214, 0), (214, float("inf"))])
def test_invalid_calibration_or_fps(diameter, fps):
    with pytest.raises(ValueError):
        analyze([1., 2., 3.], diameter, .45, fps)


def test_invalid_positions_segments_and_settings():
    with pytest.raises(ValueError):
        analyze([0., float("nan")], 214, .45, 30)
    with pytest.raises(ValueError):
        analyze([0.] * 20, 214, .45, 30, [(2, 12, True), (10, 18, False)])
    with pytest.raises(ValueError):
        analyze([0.] * 20, 214, .45, 30, phase_order="unknown")
    with pytest.raises(ValueError):
        velocity_series([0.] * 20, .001, 30, half=0)


@pytest.mark.parametrize("positions", [[], [1.], [1.] * 100,
                                       [1. + .1 * (i % 2) for i in range(60)]])
def test_empty_stationary_and_subthreshold_jitter(positions):
    result = analyze(positions, 214, .45, 30)
    assert result["repetitions"] == []
    assert result["rep_count"] == 0
    assert result["velocity_loss"] is None
