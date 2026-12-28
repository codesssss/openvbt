"""The evaluator must expose tracker failures instead of measuring frozen boxes."""
import importlib.util
from pathlib import Path

import numpy as np

path = Path(__file__).parents[1] / 'tools/eval_tracking.py'
spec = importlib.util.spec_from_file_location('eval_tracking', path)
evaluation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(evaluation)


def test_failed_updates_and_nonfinite_boxes_are_not_measurements(monkeypatch):
    class Tracker:
        center = (10.0, 10.0)

        def init(self, frame, box):
            self.outputs = iter([((0., 0., 20., 20.), False),
                                 ((0., 1., 20., 21.), True),
                                 ((0., float('nan'), 20., 20.), True)])
            return True

        def update(self, frame):
            return next(self.outputs)

    monkeypatch.setattr(evaluation, 'make_tracker', lambda kind: Tracker())
    case = dict(seed=0, box=(0., 0., 20., 20.), bidirectional=False)
    ys, _ = evaluation.track(case, [np.zeros((30, 30), np.uint8)] * 4, 'klt')
    assert ys == {0: 10.0, 2: 11.0}


def test_failed_initialization_is_not_a_valid_seed(monkeypatch):
    class Tracker:
        center = (10.0, 10.0)

        def init(self, frame, box):
            return False

    monkeypatch.setattr(evaluation, 'make_tracker', lambda kind: Tracker())
    ys, _ = evaluation.track(dict(seed=0, box=(0., 0., 20., 20.), bidirectional=False),
                             [np.zeros((30, 30), np.uint8)], 'klt')
    assert ys == {}


def test_analysis_preserves_original_indices_and_gaps():
    # Each side of this gap is static. Filling the gap would invent a lift.
    ys = {i: 100.0 for i in range(15)}
    ys.update({i: 0.0 for i in range(30, 45)})
    result = evaluation.analysis_metrics(ys, dict(diameter_px=100., phase_order='auto'), 30.)
    assert result['frame_gaps'] == [(15, 29)]
    assert result['frame_indices'] == sorted(ys)
    assert result['repetitions'] == []
    assert result['rep_count'] == 0


def test_empty_track_is_reported_without_synthetic_positions():
    result = evaluation.analysis_metrics({}, dict(diameter_px=100., phase_order='auto'), 30.)
    assert result['frame_indices'] == []
    assert result['repetitions'] == []
