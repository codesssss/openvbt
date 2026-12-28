"""Public adapter/pipeline regression and missing-frame behavior.

Run with pytest, or directly via python tests/test_analysis.py.
"""
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
import pytest

from openvbt_algo.analysis import (FrameSample, analyze, build_track, calibrate,
                                median_filter, smooth)
from openvbt_algo.model import Detection
from openvbt_algo.pipeline import PipelineConfig, analyze_frames


def load(name):
    return json.loads((Path(__file__).parent / "fixtures" / f"{name}.json").read_text())


def raw_track(f):
    mpp = .45 / f["effective_diameter_px"]
    raw = [(i, i / 30., (100., y), 1., 999.) for i, y in enumerate(f["y_px"])]
    return build_track(raw, mpp, mpp, 1280.), mpp


def app_fields(rep):
    d = rep.to_dict()
    d["is_concentric"] = int(d.pop("kind") == "concentric")
    d["duration_millis"] = d.pop("duration_ms")
    return d


@pytest.mark.parametrize("name", ["deadlift", "squats"])
def test_public_track_api_matches_all_app_fields(name):
    f = load(name)
    track, mpp = raw_track(f)
    result = analyze(track, 30, mpp_h=mpp, mpp_v=mpp)
    assert [app_fields(r) for r in result.repetitions] == f["expected"]
    assert result.frame_gaps == []
    assert result.rep_count == (1 if name == "deadlift" else 5)


@pytest.mark.parametrize("name", ["deadlift", "squats"])
def test_detection_pipeline_uses_corrected_engine_and_explicit_calibration(name):
    f = load(name)

    class RecordedDetector:
        def __init__(self):
            self.samples = iter(f["y_px"])

        def detect_best(self, frame, threshold):
            y = next(self.samples)
            # Deliberately wrong box diameter: explicit calibration must win.
            return Detection((50., y - 80., 150., y + 80.), 1.)

    frame = np.zeros((1, 1, 3), dtype=np.uint8)
    result = analyze_frames((frame for _ in f["y_px"]), 30, RecordedDetector(),
                            PipelineConfig(effective_diameter_px=f["effective_diameter_px"],
                                           recover_clipped_centers=False))
    assert result.calibration_source == "provided_effective_diameter"
    assert [app_fields(r) for r in result.repetitions] == f["expected"]
    assert result.complete_rep_count == result.rep_count


def test_pipeline_labels_estimated_diameter():
    class ConstantDetector:
        def detect_best(self, frame, threshold):
            return Detection((0., 0., 100., 100.), 1.)

    result = analyze_frames([np.zeros((1, 1, 3))] * 20, 30, ConstantDetector())
    assert result.calibration_source == "estimated_detection_median"
    assert result.repetitions == []


def test_frame_gaps_keep_original_indices_and_do_not_pair_across_missing_data():
    f = load("squats")
    track, mpp = raw_track(f)
    # A full missing interval between reps must not compress later frame IDs.
    track = [s for s in track if not 151 <= s.index <= 160]
    result = analyze(track, 30, mpp_h=mpp, mpp_v=mpp)
    assert result.frame_gaps == [(151, 160)]
    assert [app_fields(r) for r in result.repetitions] == f["expected"]
    # A missing interval inside a phase remains a gap, with no invented data.
    track = [s for s in track if not 181 <= s.index <= 200]
    result = analyze(track, 30, mpp_h=mpp, mpp_v=mpp)
    assert result.frame_gaps == [(151, 160), (181, 200)]
    assert all(not (r.start_frame < 181 and r.end_frame > 200)
               for r in result.repetitions)
    before = [r for r in result.repetitions if r.end_frame <= 180]
    after = [r for r in result.repetitions if r.start_frame >= 201]
    assert before and after
    assert before[-1].rep_number < after[0].rep_number


def test_synthetic_reps_signed_metrics_pairing_and_equal_speed_loss():
    y = [1000.] * 20
    for _ in range(3):
        y += [1000. - i * 10. for i in range(1, 61)]
        y += [400.] * 20
        y += [400. + i * 10. for i in range(1, 61)]
        y += [1000.] * 20
    raw = [(i, i / 30., (0., value), 1., 450.) for i, value in enumerate(y)]
    result = analyze(build_track(raw, .001, .001, 1280), 30,
                     mpp_h=.001, mpp_v=.001)
    assert result.rep_count == result.complete_rep_count == 3
    assert result.velocity_loss == 0.
    assert [r.rep_number for r in result.repetitions] == [1, 1, 2, 2, 3, 3]
    for r in result.repetitions:
        direction = 1 if r.kind == "concentric" else -1
        assert r.peak_velocity == pytest.approx(direction * .3)
        assert r.range_of_motion == pytest.approx(direction * .6)
        assert direction * r.average_velocity > 0
        assert isinstance(r.duration_ms, int)


def test_calibration_and_optional_position_filters():
    assert calibrate(100, .45) == pytest.approx((.0045, .0045))
    h, v = calibrate(100, .45, 2.)
    assert h / v == 4.
    for bad in (0., -1., float("nan"), float("inf")):
        with pytest.raises(ValueError):
            calibrate(100, .45, bad)
    linear = [FrameSample(i, i / 30, i * .01, i * .02, 1., 100., 1000. - i * 10)
              for i in range(30)]
    for filtered in (smooth(linear, 3), median_filter(linear, 5)):
        assert len(filtered) == len(linear)
        assert filtered[10].y_m == pytest.approx(linear[10].y_m)
        assert all(s.raw_y_px is None for s in filtered)
    assert smooth(linear, 1) is linear
    assert median_filter(linear, 1) is linear


def test_manual_metric_track_and_input_validation():
    track = [FrameSample(i, i / 30, .01 * i, 0., 1., 100.) for i in range(40)]
    result = analyze(track, 30)
    assert result.rep_count == 1
    assert result.repetitions[0].peak_velocity == pytest.approx(.3)
    with pytest.raises(ValueError):
        analyze(track + [track[-1]], 30)
    with pytest.raises(ValueError):
        analyze([FrameSample(0, 0., 0., 0., 1., 100.),
                 FrameSample(1, .5, 0., 0., 1., 100.)], 30)
    with pytest.raises(ValueError):
        analyze([FrameSample(0, 0., math.nan, 0., 1., 100.)], 30)


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
