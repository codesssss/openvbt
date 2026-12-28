"""Calibration geometry, provenance and public-pipeline wiring."""
import math
import sys
from types import SimpleNamespace

import numpy as np
import pytest

from openvbt_algo.calibration import (automatic_calibration, box_calibration,
                                   select_reference_box, select_reference_frame)
from openvbt_algo.exact import recover_center_y, segment_candidates
from openvbt_algo.model import Detection
from openvbt_algo.pipeline import PipelineConfig, analyze_frames, analyze_video_tracked


def test_reference_selection_uses_vertical_center_and_first_tie():
    assert select_reference_frame([], 720, 1280) is None
    assert select_reference_frame([(7, 20, 400), (8, 360, 880), (9, 300, 900)],
                                  720, 1280) == 7
    assert select_reference_frame([(7, 20, 400), (8, 360, 640)], 720, 1280) == 8


def test_clipped_initial_detection_is_replaced_by_visible_reference_box():
    boxes = {0: (200., 0., 400., 180.), 9: (200.9, 440.8, 420.2, 650.9)}
    c = automatic_calibration(boxes, [(0, 300, 90), (9, 310, 545)], 720, 1280)
    assert (c.horizontal_diameter_px, c.vertical_diameter_px) == (220, 210)
    assert c.reference_frame == 9
    assert c.source == 'detected_reference_box'
    # A full initial box stays authoritative even if a later box is larger.
    c = automatic_calibration(boxes, [(9, 310, 545)], 720, 1280,
                              initial_frame=2, initial_box=(200, 200, 400, 400))
    assert c.source == 'detected_initial_box'
    assert c.vertical_diameter_px == 200


def test_failed_reference_detection_and_all_clipped_fallbacks_are_labeled():
    boxes = {0: (200., 0., 400., 180.), 10: (200., 400., 420., 610.)}
    positions = [(0, 300, 90), (9, 300, 640), (10, 310, 505)]
    c = automatic_calibration(boxes, positions, 720, 1280)
    assert c.source == 'estimated_visible_box_fallback'
    assert c.reference_frame == 10
    c = automatic_calibration({0: boxes[0]}, positions[:1], 720, 1280)
    assert c.source == 'estimated_detection_median'
    assert c.vertical_diameter_px == 180
    with pytest.raises(ValueError):
        automatic_calibration({}, [], 720, 1280)
    with pytest.raises(ValueError):
        box_calibration((0, 0, .9, .9), 'test')


def test_nearest_reference_prediction_must_contain_tracked_point():
    far, near = (0., 0., 100., 100.), (200., 200., 400., 400.)
    assert select_reference_box([far, near], (320., 320.)) == near
    assert select_reference_box([far, near], (420., 320.)) is None
    assert select_reference_box([], (320., 320.)) is None


@pytest.mark.parametrize('top,bottom,expected', [(0., 180., 73.),
                                               (1100., 1280., 1207.),
                                               (300., 480., 390.),
                                               (0., 214., 107.),
                                               (0., 230., 115.)])
def test_recover_clipped_center_only_when_missing_visible_span(top, bottom, expected):
    assert recover_center_y(top, bottom, 214, 1280) == expected


@pytest.mark.parametrize('top,bottom,diameter,height', [(0, 1280, 1400, 1280),
                                                      (10, 10, 214, 1280),
                                                      (0, 180, 0, 1280),
                                                      (math.nan, 180, 214, 1280)])
def test_ambiguous_or_invalid_center_recovery_raises(top, bottom, diameter, height):
    with pytest.raises(ValueError):
        recover_center_y(top, bottom, diameter, height)


def test_pipeline_uses_separate_scales_and_applies_clipping_recovery_once():
    boxes = [(200., 0., 400., 180.), (200., 400., 420., 610.)]

    class Recorded:
        def __init__(self):
            self.boxes = iter(boxes)

        def detect_best(self, frame, threshold):
            return Detection(next(self.boxes), 1.)

    frames = [np.zeros((1280, 720, 3), dtype=np.uint8)] * 2
    r = analyze_frames(frames, 30, Recorded())
    assert r.meters_per_pixel_h == .45 / 220.
    assert r.meters_per_pixel_v == .45 / 210.
    assert r.calibration_details['reference_frame'] == 1
    assert r.center_recovery['corrected_frames'] == 1
    assert r.bar_path[0][1] == (1280. - (180. - 210. / 2.)) * (.45 / 210.)
    assert r.bar_path[1][1] == (1280. - 505.) * (.45 / 210.)
    explicit = analyze_frames(frames, 30, Recorded(), PipelineConfig(effective_diameter_px=250.))
    assert explicit.calibration_source == 'provided_effective_diameter'
    assert explicit.meters_per_pixel_v == .45 / 250.
    assert explicit.bar_path[0][1] == (1280. - 55.) * (.45 / 250.)
    raw = analyze_frames(frames, 30, Recorded(), PipelineConfig(recover_clipped_centers=False))
    assert raw.center_recovery['corrected_frames'] == 0
    assert raw.bar_path[0][1] == (1280. - 90.) * (.45 / 210.)


def test_relative_rom_filter_groups_directions_and_computes_mean_once():
    y, v = [0.] * 60, [0.] * 60
    expected = []
    for k, (rom, up) in enumerate([(1., True), (.5, True), (.1, True),
                                    (.04, False), (.03, False)]):
        trigger = 10 * k
        start, end = trigger + 1, trigger + 5
        for i in range(trigger, end):
            v[i] = 1. if up else -1.
        for i in range(start, end + 1):
            y[i] = (-1. if up else 1.) * rom * (i - start) / (end - start)
        if k != 2:
            expected.append((start, end, up))
    # The .5 phase survives against the original mean (.533...), whereas
    # repeated recomputation would delete it after the .1 phase is removed.
    # Short 4-frame phases survive when their relative ROM is sufficient.
    assert segment_candidates(y, v, 1., min_rom_m=0) == expected
    assert len(segment_candidates(y, v, 1., min_rom_m=0, relative_rom_fraction=0)) == 5


@pytest.mark.parametrize('found', [True, False])
def test_tracked_pipeline_redetects_nearest_plate_instead_of_highest_score(monkeypatch, found):
    boxes = [(200., 0., 400., 180.), (200., 300., 400., 500.),
             (200., 530., 400., 730.)]

    class Capture:
        index = 0
        released = False

        def isOpened(self):
            return True

        def get(self, prop):
            return 30 if prop == 'fps' else len(boxes)

        def set(self, prop, index):
            self.index = index

        def read(self):
            # 真实 VideoCapture 的顺序读语义：读完自动推进到下一帧。
            # pipeline 现在是一次 set + 连续 read，不是逐帧 set 了。
            frame = np.zeros((1280, 720, 3), dtype=np.uint8)
            frame[0, 0, 0] = self.index
            self.index += 1
            return True, frame

        def release(self):
            self.released = True

    class Tracker:
        def seed(self, image, box):
            pass

        def update(self, image, **kwargs):
            return SimpleNamespace(box=boxes[int(image[0, 0, 0])], score=1.)

    class Detector:
        def detect(self, image, threshold):
            assert int(image[0, 0, 0]) == 2
            choices = [Detection((0., 800., 100., 1000.), 1.)]
            if found:
                choices.append(Detection((195., 520., 405., 734.), .9))
            return choices

    cap = Capture()
    monkeypatch.setitem(sys.modules, 'cv2', SimpleNamespace(
        VideoCapture=lambda _: cap, CAP_PROP_FPS='fps', CAP_PROP_FRAME_COUNT='count',
        CAP_PROP_POS_FRAMES='position', COLOR_BGR2RGB='rgb', cvtColor=lambda image, _: image))
    monkeypatch.setitem(sys.modules, 'openvbt_algo.tracker', SimpleNamespace(PlateTracker=Tracker))
    # 这条测的是旧模板跟踪器那条路径的标定行为，显式指定 tracker='plate'
    r = analyze_video_tracked('fake_video', Detector(), 0, boxes[0], tracker='plate')
    assert cap.released
    if found:
        assert r.calibration_details['reference_frame'] == 2
        assert r.calibration_details['vertical_diameter_px'] == 214
        assert r.calibration_source == 'detected_reference_box'
    else:
        assert r.calibration_source == 'estimated_clipped_seed_box'
        assert r.calibration_details['vertical_diameter_px'] == 180
