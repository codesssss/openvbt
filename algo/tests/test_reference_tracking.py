"""Controller failures, seed selection, and gaps independent of real fixtures."""
from types import SimpleNamespace
import cv2
import numpy as np
import pytest

from openvbt_algo import autoseed, reference_tracking as rt
from openvbt_algo.opencv_mosse import OpenCvMosseTracker
from openvbt_algo.reference_klt import ReferenceKltTracker


class Capture:
    def __init__(self, *_): self.i = 0; self.released = False
    def isOpened(self): return True
    def get(self, k): return {3: 200, 4: 200, 7: 60}[k]
    def set(self, _, v): self.i = int(v)
    def grab(self): self.i += 1; return self.i <= 60
    def retrieve(self): return True, np.zeros((200, 200, 3), np.uint8)
    def release(self): self.released = True


def test_invalid_highest_prediction_does_not_hide_valid_plate(monkeypatch):
    cap = Capture()
    monkeypatch.setattr(autoseed.cv2, 'VideoCapture', lambda _: cap)
    predictions = [SimpleNamespace(box=(0, 20, 60, 80), score=.99),
                   SimpleNamespace(box=(80, 80, 85, 85), score=.95),
                   SimpleNamespace(box=(40, 40, 100, 100), score=.8)]
    det = SimpleNamespace(detect=lambda *_: predictions)
    seed = autoseed.find_seed('fake', det)
    assert seed['box'] == (40, 40, 100, 100)
    assert seed['selection'] == 'automatic_unconfirmed' and cap.released


def test_automatic_tiny_false_positive_and_empty_scene_rejected(monkeypatch):
    cap = Capture()
    monkeypatch.setattr(autoseed.cv2, 'VideoCapture', lambda _: cap)
    det = SimpleNamespace(detect=lambda *_: [SimpleNamespace(box=(40, 40, 50, 50), score=.9)])
    assert autoseed.find_seed('fake', det) is None
    assert cap.released


def test_detector_exception_releases_decoder(monkeypatch):
    cap = Capture()
    monkeypatch.setattr(autoseed.cv2, 'VideoCapture', lambda _: cap)
    def fail(*_): raise RuntimeError('detector')
    with pytest.raises(RuntimeError): autoseed.find_seed('fake', SimpleNamespace(detect=fail))
    assert cap.released


def test_retry_discards_klt_prefix_and_replays_every_frame(monkeypatch):
    class Klt:
        def init(self, *_): self.n = 0
        def update(self, _):
            self.n += 1; self.center = (999., 999.); self.reason = 'injected'
            return (), self.n < 2
    class Mosse:
        def init(self, *_): self.center = (20., 30.)
        def update(self, image): self.center = (20. + int(image), 30.); return (), int(image) != 2
    monkeypatch.setattr(rt, 'ReferenceKltTracker', Klt)
    monkeypatch.setattr(rt, 'OpenCvMosseTracker', Mosse)
    replay = []
    def frames():
        replay.append(True)
        for i in [1, 2, 3]: yield i, i
    points, failed, quality = rt.track_direction(frames, 0, (10, 10, 50, 50), 0)
    assert len(replay) == 2 and points[1] == (21., 30.)
    assert all(p != (999., 999.) for p in points.values())
    assert failed == [2] and quality['klt_failure']['frame'] == 2


def test_first_update_jiggle_order_does_not_try_y_zero(monkeypatch):
    attempted = []
    class Mosse:
        def init(self, _, box): attempted.append(box)
        def update(self, _): return (), len(attempted) == 3
    monkeypatch.setattr(rt, 'OpenCvMosseTracker', Mosse)
    tracker, data = rt._jiggle(None, None, (10, 20, 50, 60))
    assert attempted == [(10, 21, 50, 61), (10, 19, 50, 59), (10, 22, 50, 62)]
    assert tracker is not None and data == dict(attempts=3, recovered=True, offset=[0, 2])


def test_public_mosse_black_initialization_never_reports_success():
    image = np.zeros((100, 100, 3), np.uint8)
    tracker = OpenCvMosseTracker(); tracker.init(image, (20, 20, 80, 80))
    before = tracker.center
    for _ in range(3):
        assert not tracker.update(image)[1]
        assert tracker.center == before


def test_one_frame_blank_clip_is_invalid_even_without_a_klt_update():
    def frames(): yield from ()
    points,failed,q=rt.track_direction(frames,np.zeros((100,100,3),np.uint8),(20,20,80,80),0)
    assert failed==[0] and q['retried'] and len(points)==1


def test_klt_translation_and_low_texture_failure():
    image = np.random.default_rng(184).integers(0, 256, (240, 320, 3), np.uint8)
    tracker = ReferenceKltTracker()
    assert tracker.init(image, (60, 60, 220, 200))
    before = np.asarray(tracker.center)
    moved = cv2.warpAffine(image, np.float32([[1, 0, 2], [0, 1, -1]]), (320, 240))
    assert tracker.update(moved)[1]
    assert np.allclose(np.asarray(tracker.center)-before, [2, -1], atol=.05)
    blank = np.zeros_like(image); tracker.init(blank, (60, 60, 220, 200))
    assert not tracker.update(blank)[1]
    assert tracker.reason == 'insufficient_FAST_points'


def test_failed_frames_do_not_feed_metrics_or_velocity_loss(monkeypatch):
    from openvbt_algo import pipeline
    from openvbt_algo.analysis import SetAnalysis
    points = {i: (50., 50.) for i in range(20)}
    q = dict(failed_frames=[7, 8], original_mosse_sample_offset=0)
    monkeypatch.setattr(rt, 'track_video', lambda *a, **kw: (points, q, (200, 200, 30.)))
    captured = []
    def analyze(raw, *a, **kw):
        captured.extend(r[0] for r in raw)
        r = SetAnalysis(fps=30., plate_diameter_m=.45, meters_per_pixel_h=.01, meters_per_pixel_v=.01)
        r.velocity_loss = 10.; return r
    monkeypatch.setattr(pipeline, '_analyze_raw', analyze)
    result = pipeline.analyze_video_tracked('fake', None, 0, (20, 20, 80, 80),
                pipeline.PipelineConfig(effective_diameter_px=60), tracker='reference')
    assert captured == [i for i in range(20) if i not in (7, 8)]
    assert result.velocity_loss is None and q['velocity_loss_unavailable_reason'] == 'tracking_gaps'
