"""Historical pre-fix detection cache regression (double normalization).

The cache preserves the prior approximation for comparison, not current model
outputs. The corrected detector/native-video regression is test_android_reference.
This cache comes from all 555 decoded frames and contains no App trajectory.
App data is used solely as the independent expected measurement below.
"""
import json
from pathlib import Path
from statistics import median

import numpy as np
import pytest

from openvbt_algo.exact import analyze as analyze_exact
from openvbt_algo.model import Detection
from openvbt_algo.pipeline import PipelineConfig, analyze_frames

FIXTURES = Path(__file__).parent / 'fixtures'


@pytest.mark.parametrize('diameter', [None, 214.])
def test_real_video_automatic_phases_clipping_and_tail_removal(diameter):
    data = json.loads((FIXTURES / 'squats_detections.json').read_text())
    app = json.loads((FIXTURES / 'squats.json').read_text())

    class RecordedDetector:
        def __init__(self):
            self.rows = iter(data['frames'])

        def detect_best(self, frame, threshold):
            choices = [Detection(tuple(d['box']), d['score'], d['label'])
                       for d in next(self.rows)['detections'] if d['score'] >= threshold]
            return max(choices, key=lambda d: d.score) if choices else None

    frame = np.zeros((data['height'], data['width'], 3), dtype=np.uint8)
    r = analyze_frames((frame for _ in data['frames']), data['fps'], RecordedDetector(),
                       PipelineConfig(effective_diameter_px=diameter,
                                      phase_order='eccentric_first'))
    assert len(r.bar_path) == 555
    assert len(r.repetitions) == 10
    assert r.rep_count == r.complete_rep_count == 5
    assert r.incomplete_rep_numbers == []
    refs = sorted(app['expected'], key=lambda row: row['start_frame'])
    rom_errors = []
    for actual, ref in zip(r.repetitions, refs):
        assert (actual.kind == 'concentric') == bool(ref['is_concentric'])
        assert abs(actual.start_frame - ref['start_frame']) <= 2
        assert abs(actual.end_frame - ref['end_frame']) <= 2
        rom_errors.append(abs(actual.range_of_motion - ref['range_of_motion']))
    if diameter is None:
        assert r.calibration_source == 'detected_reference_box'
        assert r.calibration_details['reference_frame'] == 303
        assert r.calibration_details['vertical_diameter_px'] == 210
        assert median(rom_errors) < .015
        assert max(rom_errors) < .043
    else:
        assert r.calibration_source == 'provided_effective_diameter'
        assert median(rom_errors) < .007
        assert max(rom_errors) < .032
    assert r.center_recovery['corrected_frames'] >= 170
    assert r.center_recovery['unresolved_frames'] == 0
    assert abs(r.velocity_loss - 17.592580213903734) < .9
    y = [1280. - ym / r.meters_per_pixel_v for _, ym in r.bar_path]
    raw = analyze_exact(y, .45 / r.meters_per_pixel_v, .45, data['fps'],
                        relative_rom_fraction=0, phase_order='eccentric_first')
    assert len(raw['repetitions']) == 11
    assert (raw['repetitions'][-1]['start_frame'], raw['repetitions'][-1]['end_frame']) == (548, 554)
    assert raw['velocity_loss'] > 37
