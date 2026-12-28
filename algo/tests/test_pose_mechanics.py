"""Tests for exercise-specific barbell+pose mechanics, bench pose fallback, and API wiring."""
from __future__ import annotations

import json
import math
import sys
import urllib.request
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import pose_analysis as pa
import pose_corrections
import pose_mechanics as pm
import serve


W, H, FPS = 1000, 1000, 30.0
MPP = 0.002  # 500 px = 1.0 m (1 cm = 5 px)


def _frame_pts(joint_px: dict[int, tuple[float, float]]) -> list:
    pts = [None] * 33
    for pid, (x, y) in joint_px.items():
        pts[pid] = [x / W, y / H, 0.95]
    return pts


def _make_frame(f: int, joint_px: dict[int, tuple[float, float]], *, angles=None, reason=None) -> dict:
    return {
        'frame': f,
        'timestamp_ms': int(round(f / FPS * 1000)),
        'points': _frame_pts(joint_px),
        'angles': angles,
        'reason': reason,
    }


def _make_payload(n_frames: int, bar_fn, conc_reps: list[tuple[int, int, float]]) -> dict:
    frame_indices = list(range(n_frames))
    bar_path = []
    for f in frame_indices:
        bx, by = bar_fn(f)
        bar_path.append([bx * MPP, (H - by) * MPP])
    reps = []
    for i, (s, e, rom_m) in enumerate(conc_reps, 1):
        reps.append({
            'kind': 'concentric',
            'rep_number': i,
            'start_frame': s,
            'end_frame': e,
            'range_of_motion': rom_m,
            'average_velocity': 0.55,
            'duration_ms': int((e - s) / FPS * 1000),
        })
    return {
        'seed': {'frame': 0, 'width': W, 'height': H, 'frames': n_frames, 'box': [400, 400, 500, 500]},
        'analysis': {
            'fps': FPS,
            'meters_per_pixel_h': MPP,
            'meters_per_pixel_v': MPP,
            'frame_indices': frame_indices,
            'bar_path': bar_path,
            'velocities': [0.5] * n_frames,
            'repetitions': reps,
        },
    }


def _squat_joints(*, facing=1, hip_px=(500, 700), knee_px=(580, 680), sh_dx=-80, sh_dy=-220,
                  heel_y=850.0, ankle_y=830.0):
    # Facing=+1 means facing right: toe at x=540, heel at x=460 -> midfoot = 500.
    mid_x = 500.0
    heel_x = mid_x - 40.0 * facing
    toe_x = mid_x + 40.0 * facing
    kn_x = knee_px[0] if facing == 1 else (2 * mid_x - knee_px[0])
    return {
        11: (hip_px[0] + sh_dx * facing, hip_px[1] + sh_dy),
        23: hip_px,
        25: (kn_x, knee_px[1]),
        27: (mid_x, ankle_y),
        29: (heel_x, heel_y),
        31: (toe_x, 850.0),
    }


@pytest.mark.parametrize('facing', [1, -1])
def test_squat_depth_good_morning_heel_lift_and_facing_symmetry(facing):
    # 2 reps across 0..100: rep1 clean & deep; rep2 shallow, good-morning, heel lift, forward bar.
    def bar_fn(f):
        if f < 40:
            # Rep 1 bottom around f=15, bar 2.0 cm forward of midfoot (500 + facing*10px)
            bx = 500.0 + 10.0 * facing
            by = 450.0 - abs(f - 15) * 4.0
        else:
            # Rep 2 bottom around f=65, bar 6.0 cm forward of midfoot (500 + facing*30px)
            bx = 500.0 + 30.0 * facing
            by = 440.0 - abs(f - 65) * 4.0
        return bx, by

    frames = []
    for f in range(0, 100, 2):
        if f < 10 or 32 <= f <= 52 or f >= 88:
            # Standing upright top frames (y=850)
            pts = _squat_joints(facing=facing, hip_px=(500, 520), knee_px=(510, 680), sh_dx=0, sh_dy=-240, heel_y=850)
        elif 10 <= f <= 20:
            # Rep 1 bottom: hip y=720 > knee y=700 -> +4.0 cm below parallel
            pts = _squat_joints(facing=facing, hip_px=(500, 720), knee_px=(580, 700), sh_dx=-70, sh_dy=-220, heel_y=850)
        elif 20 < f < 32:
            # Rep 1 ascent: steady torso (~18 deg)
            pts = _squat_joints(facing=facing, hip_px=(500, 660), knee_px=(560, 700), sh_dx=-70, sh_dy=-220, heel_y=850)
        elif 54 <= f <= 66:
            # Rep 2 bottom: hip y=670 < knee y=690 -> -4.0 cm high, torso ~18 deg
            pts = _squat_joints(facing=facing, hip_px=(500, 670), knee_px=(580, 690), sh_dx=-70, sh_dy=-220, heel_y=850)
        else:
            # Rep 2 ascent (68..86): severe good-morning lean (+25+ deg extra forward pitch)
            pts = _squat_joints(facing=facing, hip_px=(500, 620), knee_px=(540, 690), sh_dx=220, sh_dy=-150, heel_y=850)
        frames.append(_make_frame(f, pts))

    payload = _make_payload(100, bar_fn, [(16, 30, 0.55), (66, 86, 0.45)])
    pose_res = {'side': 'left', 'width': W, 'height': H, 'fps': FPS, 'options': {'view': 'side'}, 'frames': frames}
    mech = pm.analyze_mechanics('squat', payload, pose_res)

    assert mech['status'] == 'ready'
    assert mech['facing'] == facing
    assert mech['midfoot_source'] == 'foot'
    assert mech['midfoot_x_norm'] == pytest.approx(0.5, abs=1e-4)

    r1, r2 = mech['repetitions']
    assert r1['metrics']['depth_cm'] == pytest.approx(4.0, abs=0.5)
    assert r1['depth_state'] == 'below'
    assert r1['metrics']['ascent_lean_delta_deg'] < 6.0
    assert r1['metrics']['midfoot_offset_cm'] == pytest.approx(2.0, abs=0.5)

    assert r2['metrics']['depth_cm'] == pytest.approx(-4.0, abs=0.5)
    assert r2['depth_state'] == 'high'
    assert r2['metrics']['ascent_lean_delta_deg'] >= 15.0
    assert r2['metrics']['midfoot_offset_cm'] == pytest.approx(6.0, abs=0.5)
    assert {'high_depth', 'good_morning', 'midfoot_drift'}.issubset(set(r2['flags']))
    assert mech['takeaway']['compensation'] is True


def test_squat_occlusion_depth_preserves_midfoot_and_rejects_half_rep():
    # Rep 1: shoulder occluded at bottom -> depth still uses hip+knee cleanly; midfoot stays intact.
    # Rep 2: bottom occluded completely, only half-rep frame >6 cm above bottom remains -> depth=None, midfoot intact.
    def bar_fn(f):
        if f < 45:
            return 510.0, 500.0 - abs(f - 16) * 10.0
        return 510.0, 500.0 - abs(f - 66) * 10.0

    frames = []
    for f in range(0, 90, 2):
        if f < 8 or 34 <= f <= 52 or f >= 82:
            pts = _squat_joints(hip_px=(500, 520), knee_px=(510, 680), sh_dx=0, sh_dy=-240, heel_y=850)
        elif 10 <= f <= 20:
            # Shoulder occluded by barbell plate at bottom, hip & knee clear
            pts = _squat_joints(hip_px=(500, 725), knee_px=(580, 700), heel_y=850)
            pts.pop(11)
        elif 20 < f < 34:
            pts = _squat_joints(hip_px=(500, 640), knee_px=(550, 700), sh_dx=-70, sh_dy=-220, heel_y=850)
        elif 58 <= f <= 70:
            # True bottom fully occluded (bar is at y=500 -> y=460 is 8 cm above bottom)
            continue
        else:
            # Early half-rep frame (>6 cm above bar bottom) with high hip
            pts = _squat_joints(hip_px=(500, 610), knee_px=(560, 700), sh_dx=-70, sh_dy=-220, heel_y=850)
        frames.append(_make_frame(f, pts))

    payload = _make_payload(90, bar_fn, [(16, 32, 0.55), (66, 82, 0.55)])
    pose_res = {'side': 'left', 'width': W, 'height': H, 'fps': FPS, 'options': {'view': 'side'}, 'frames': frames}
    mech = pm.analyze_mechanics('squat', payload, pose_res)

    assert mech['status'] == 'ready'
    r1, r2 = mech['repetitions']
    assert r1['metrics']['depth_cm'] == pytest.approx(5.0, abs=0.5)
    assert r1['metrics']['midfoot_offset_cm'] == pytest.approx(2.0, abs=0.5)
    assert 'heel_lift' not in r1['flags']

    assert r2['metrics']['depth_cm'] is None
    assert r2['metrics']['midfoot_offset_cm'] == pytest.approx(2.0, abs=0.5)
    assert 'high_depth' not in r2['flags']


def test_deadlift_clean_vs_hip_shoot_and_soft_lockout():
    def bar_fn(f):
        if f < 40:
            # Rep 1: rises steadily from f=10..26, starts 2.0 cm fwd of midfoot (510 px)
            rise = max(0.0, min(1.0, (f - 10) / 16.0)) * 200.0
            return 510.0, 820.0 - rise
        # Rep 2: bar stays near floor until f=60 (bar stalled), rises late f=60..76; starts 6.0 cm fwd (530 px)
        rise = max(0.0, min(1.0, (f - 60) / 16.0)) * 200.0
        return 530.0, 820.0 - rise

    def dl_pose(hip_xy, sh_xy, kn_xy=(540, 720)):
        return {11: sh_xy, 23: hip_xy, 25: kn_xy, 27: (500, 830), 29: (460, 850), 31: (540, 850)}

    frames = []
    for f in range(0, 90, 2):
        if f <= 16:
            # Rep 1 start + early pull: torso steady ~45 deg
            pts = dl_pose((430, 670), (580, 520))
        elif 18 <= f <= 34:
            # Rep 1 lockout: straight ~175 deg hip
            pts = dl_pose((490, 560), (495, 340), (500, 710))
        elif 44 <= f <= 52:
            # Rep 2 setup
            pts = dl_pose((430, 670), (580, 520))
        elif 54 <= f <= 60:
            # Rep 2 hip shoot while bar barely moved: hip shoots up 8 cm (40px) & torso flattens +18 deg
            pts = dl_pose((430, 610), (620, 550))
        else:
            # Rep 2 soft lockout: hip angle ~145 deg
            pts = dl_pose((460, 580), (560, 380), (510, 710))
        frames.append(_make_frame(f, pts))

    payload = _make_payload(90, bar_fn, [(10, 28, 0.40), (52, 76, 0.40)])
    pose_res = {'side': 'left', 'width': W, 'height': H, 'fps': FPS, 'options': {'view': 'side'}, 'frames': frames}
    mech = pm.analyze_mechanics('deadlift', payload, pose_res)

    assert mech['status'] == 'ready'
    r1, r2 = mech['repetitions']
    assert r1['hip_shoot'] is False
    assert r1['lock_state'] == 'locked'
    assert r1['metrics']['setup_midfoot_cm'] == pytest.approx(2.0, abs=0.5)

    assert r2['hip_shoot'] is True
    assert r2['metrics']['hip_shoot_deg'] >= 10.0
    assert r2['metrics']['setup_midfoot_cm'] == pytest.approx(6.0, abs=0.5)
    assert r2['lock_state'] == 'soft'
    assert mech['takeaway']['compensation'] is True


def test_bench_auto_upper_side_forearm_tilt_and_touch_spread():
    # Horizontal lifter lying supine: head on right (+1), hips on left.
    def bar_fn(f):
        if f < 40:
            # Rep 1 bottom around f=12: bar above chest at x=640 (6 cm footward of shoulder x=670)
            return 640.0, 500.0 - abs(f - 12) * 5.0
        # Rep 2 bottom around f=54: bar at x=605 (13 cm footward of shoulder x=670) -> spread 7.0 cm
        return 605.0, 500.0 - abs(f - 54) * 5.0

    # Vertical forearm: wrist directly above elbow (x=640, y=500 above elbow x=640, y=680).
    # Skewed forearm on rep 2: wrist at x=605 above elbow x=665 (~18 deg tilt).
    frames = []
    for f in range(0, 80, 2):
        pts = _frame_pts({
            11: (670, 710), 13: (640, 680), 15: (640, 500),  # Left side visible
            23: (360, 720), 25: (210, 730), 27: (190, 860),
        })
        if 48 <= f <= 60:
            pts = _frame_pts({
                11: (670, 710), 13: (665, 680), 15: (605, 500),
                23: (360, 720), 25: (210, 730), 27: (190, 860),
            })
        frames.append({'frame': f, 'timestamp_ms': int(f / FPS * 1000), 'points': pts, 'angles': None, 'reason': 'occluded_or_geometry'})

    payload = _make_payload(80, bar_fn, [(12, 30, 0.35), (54, 72, 0.35)])
    pose_res = {'side': 'right', 'width': W, 'height': H, 'fps': FPS, 'options': {'view': 'side', 'side': 'auto'}, 'frames': frames}
    mech = pm.analyze_mechanics('bench', payload, pose_res)

    assert mech['status'] == 'ready'
    assert mech['side'] == 'left'
    assert mech['midfoot_x_norm'] is None
    r1, r2 = mech['repetitions']
    assert r1['metrics']['forearm_tilt_deg'] < 2.0
    assert r2['metrics']['forearm_tilt_deg'] > 15.0
    assert r2['metrics']['touch_to_shoulder_cm'] - r1['metrics']['touch_to_shoulder_cm'] == pytest.approx(7.0, abs=0.5)
    assert mech['takeaway']['compensation'] is True


def test_bench_pose_analysis_selects_upper_side_and_lifter_region(tmp_path, monkeypatch):
    # Supine bench profile fits inside landscape box where vertical extent < 0.12*H would reject unless bench-aware.
    class FakeSupineMP:
        def __init__(self, *a): pass
        def detect(self, rgb, ts):
            pts = [[0, 0, 0, 0] for _ in range(33)]
            for idx, (x, y) in [(11, (.68, .72)), (12, (.68, .73)), (13, (.65, .69)),
                                (15, (.64, .65)), (16, (.64, .65)), (23, (.32, .74)),
                                (24, (.32, .74)), (25, (.22, .75)), (27, (.20, .82))]:
                pts[idx] = [x, y, 0.95, 0.95]
            return [pts]
        def close(self): pass

    import cv2
    class SupineCap:
        def __init__(self, *a): self.pos = 0
        def isOpened(self): return True
        def get(self, k): return {3: 1000, 4: 800, 5: 30.0, 7: 20}[k]
        def set(self, k, v): self.pos = int(v)
        def read(self):
            if self.pos >= 20: return False, None
            self.pos += 1
            return True, np.zeros((800, 1000, 3), np.uint8)
        def release(self): pass

    monkeypatch.setattr(cv2, 'VideoCapture', SupineCap)
    payload = {
        'seed': {'frame': 0, 'width': 1000, 'height': 800, 'box': [620, 480, 660, 520]},
        'analysis': {'meters_per_pixel_h': MPP, 'meters_per_pixel_v': MPP,
                     'frame_indices': [0, 10], 'bar_path': [[1.28, 0.56], [1.28, 0.65]],
                     'repetitions': [{'kind': 'concentric', 'start_frame': 0, 'end_frame': 15}]},
    }
    roi = pa.lifter_region('fake.mp4', tmp_path / 'mp.task', payload, 'bench', engine_factory=FakeSupineMP)
    assert len(roi) == 4 and roi[2] > roi[0] and roi[3] > roi[1]


def test_row_torso_lock_vs_swing_and_posture_drift():
    def bar_fn(f):
        return 560.0, 600.0 - (f % 25) * 4.0

    # Facing right (+1): bent-over ~60 deg -> sh=(670, 500), hip=(500, 600).
    # Swung upright ~30 deg -> sh=(600, 427), hip=(500, 600).
    def row_pose(torso_deg, el_above_back=True):
        rad = math.radians(torso_deg)
        sh = (500.0 + 200.0 * math.sin(rad), 600.0 - 200.0 * math.cos(rad))
        # Elbow either pulled past dorsal side or hanging below torso line
        el = (sh[0] - 40.0, sh[1] - 45.0) if el_above_back else (sh[0] + 10.0, sh[1] + 90.0)
        return {11: sh, 13: el, 15: (el[0] + 20.0, el[1] + 80.0),
                23: (500.0, 600.0), 25: (520.0, 720.0), 27: (500.0, 830.0),
                29: (460.0, 850.0), 31: (540.0, 850.0)}

    frames = []
    for f in range(0, 70, 2):
        if f < 30:
            # Rep 1: steady 60 deg throughout, elbow pulls past back at peak (f=18..24)
            pts = row_pose(60.0, el_above_back=(f >= 18))
        else:
            # Rep 2: starts 48 deg, swings up to 24 deg at peak (24 deg swing + 12 deg start drift)
            deg = 48.0 if f < 42 else 24.0
            pts = row_pose(deg, el_above_back=False)
        frames.append(_make_frame(f, pts))

    payload = _make_payload(70, bar_fn, [(8, 24, 0.42), (38, 56, 0.30)])
    pose_res = {'side': 'left', 'width': W, 'height': H, 'fps': FPS, 'options': {'view': 'side'}, 'frames': frames}
    mech = pm.analyze_mechanics('row', payload, pose_res)

    assert mech['status'] == 'ready'
    r1, r2 = mech['repetitions']
    assert r1['metrics']['torso_swing_deg'] < 2.0
    assert r1['elbow_past_torso'] is True
    assert r2['metrics']['torso_swing_deg'] == pytest.approx(24.0, abs=1.0)
    assert 'torso_swing' in r2['flags']
    assert r2['elbow_past_torso'] is False
    assert mech['takeaway']['compensation'] is True


def test_front_view_rejection_other_fallback_and_api_immutability(tmp_path):
    frames = [_make_frame(f, {11: (300, 300), 12: (700, 300), 23: (400, 600), 24: (600, 600)}) for f in range(0, 20, 2)]
    payload = _make_payload(20, lambda f: (500.0, 500.0), [(2, 16, 0.5)])
    pose_res = {'side': 'left', 'width': W, 'height': H, 'fps': FPS, 'options': {'view': 'side'}, 'frames': frames}
    assert pm.analyze_mechanics('squat', payload, pose_res)['status'] == 'view_unsuitable'
    assert pm.analyze_mechanics('other', payload, pose_res)['status'] == 'fallback'

    # Server GET /api/pose/<rid> integration: attaches mechanics dynamically without altering stored pose revision
    httpd = serve.create_server('127.0.0.1', 0, tmp_path / 'data')
    import threading
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
        rid = 'a' * 12
        sq_frames = [_make_frame(f, _squat_joints(hip_px=(500, 720), knee_px=(580, 700), heel_y=850)) for f in range(0, 40, 2)]
        sq_payload = _make_payload(40, lambda f: (510.0, 500.0 - f * 2.0), [(4, 30, 0.55)])
        raw_pose = {'schema': 1, 'run_id': 'r1', 'model': 'm', 'model_sha256': '0',
                    'width': W, 'height': H, 'fps': FPS, 'video_frames': 40, 'step': 2,
                    'side': 'left', 'options': {'view': 'side', 'roi': [0, 0, 1, 1], 'confirmed': True},
                    'connections': [], 'frames': sq_frames, 'summary': {'coverage': 1.0, 'side': 'left', 'repetitions': []}}
        before_rev = pose_corrections.revision(raw_pose)
        httpd.application.store.create(rid, serve.validate_metadata({'exercise': 'squat'}), {}, None)
        httpd.application.store.update(rid, status='done', payload=sq_payload)
        with httpd.application.store.connect() as db:
            db.execute('INSERT OR REPLACE INTO poses VALUES (?,?,?,?,?,?)',
                       (rid, 'done', 1.0, '{}', json.dumps(raw_pose), None))

        url = f'http://127.0.0.1:{httpd.server_port}/api/pose/{rid}'
        resp = json.loads(urllib.request.urlopen(url).read().decode())
        assert resp['ok'] is True
        assert resp['result']['mechanics']['status'] == 'ready'
        assert resp['result']['mechanics']['exercise'] == 'squat'

        stored_raw = httpd.application.poses.source(rid)
        assert 'mechanics' not in stored_raw
        assert pose_corrections.revision(stored_raw) == before_rev

        # Save a manual pose correction and confirm GET /api/pose still returns both
        # manual_corrections and dynamically computed mechanics without invalidating revision.
        note = pose_corrections.validate(stored_raw, 4, {
            'source_revision': before_rev, 'action': 'save',
            'edits': {'11': [0.42, 0.50]}, 'confirmed_sides': ['left'],
        })
        httpd.application.store.save_pose_correction(rid, note)
        resp2 = json.loads(urllib.request.urlopen(url).read().decode())
        assert '4' in resp2['result']['manual_corrections']
        assert resp2['result']['mechanics']['status'] == 'ready'
    finally:
        httpd.shutdown()
        httpd.server_close()
        httpd.application.close()


@pytest.mark.parametrize('ex', ['squat', 'deadlift', 'bench', 'row'])
def test_missing_essential_joints_returns_limited_not_false_positive(ex):
    frames = [_make_frame(f, {15: (500, 500)}) for f in range(0, 30, 2)]
    payload = _make_payload(30, lambda f: (500.0, 500.0 - f * 3.0), [(4, 22, 0.45)])
    pose_res = {'side': 'left', 'width': W, 'height': H, 'fps': FPS, 'options': {'view': 'side'}, 'frames': frames}
    mech = pm.analyze_mechanics(ex, payload, pose_res)
    assert mech['status'] == 'limited'
    assert mech['takeaway'] is None
    assert mech['signals'] == []


def test_squat_torso_drift_not_dropped_and_midfoot_swing_vs_ankle():
    # Bottom lean drifts from ~18 deg on rep 1 to ~38 deg on rep 2 with 0 ascent lean delta;
    # Bar swings +10 cm on rep 1 and -10 cm on rep 2 (mean=0 cm).
    def bar_fn(f):
        bx = 550.0 if f < 45 else 450.0
        by = 450.0 - abs(f - (16 if f < 45 else 66)) * 4.0
        return bx, by

    frames = []
    for f in range(0, 95, 2):
        if f < 8 or 34 <= f <= 52 or f >= 84:
            pts = _squat_joints(hip_px=(500, 520), knee_px=(510, 680), sh_dx=0, sh_dy=-240, heel_y=850)
        elif 10 <= f <= 32:
            # Rep 1 steady ~18 deg throughout
            pts = _squat_joints(hip_px=(500, 720), knee_px=(580, 700), sh_dx=-70, sh_dy=-220, heel_y=850)
        else:
            # Rep 2 steady ~40 deg at bottom and during ascent (0 deg ascent delta, +22 deg bottom drift)
            pts = _squat_joints(hip_px=(500, 720), knee_px=(580, 700), sh_dx=170, sh_dy=-200, heel_y=850)
        frames.append(_make_frame(f, pts))

    payload = _make_payload(95, bar_fn, [(16, 32, 0.55), (66, 84, 0.55)])
    pose_res = {'side': 'left', 'width': W, 'height': H, 'fps': FPS, 'options': {'view': 'side'}, 'frames': frames}
    mech = pm.analyze_mechanics('squat', payload, pose_res)

    assert mech['status'] == 'ready'
    assert 'torso_drift' in mech['takeaway']['compensation_reasons']
    assert mech['takeaway']['compensation'] is True
    assert mech['takeaway']['late_compensation'] is True
    mid_sig = next(s for s in mech['signals'] if s['key'] == 'midfoot')
    assert mid_sig['tone'] == 'warm'
    assert '10.0 cm' in mid_sig['value_zh']

    # Now drop heel/toe so ctx falls back to ankle line: must disable midfoot_drift threshold & emit cool note.
    ankle_frames = []
    for fr in frames:
        copy_f = dict(fr, points=[p[:] if p else None for p in fr['points']])
        copy_f['points'][29] = None
        copy_f['points'][31] = None
        ankle_frames.append(copy_f)
    mech_ankle = pm.analyze_mechanics('squat', payload, {**pose_res, 'frames': ankle_frames})
    assert mech_ankle['midfoot_source'] == 'ankle'
    assert all('midfoot_drift' not in r['flags'] for r in mech_ankle['repetitions'])
    ankle_sig = next(s for s in mech_ankle['signals'] if s['key'] == 'midfoot')
    assert ankle_sig['tone'] == 'cool'


def test_deadlift_pre_lift_hip_shoot_detected():
    # Setup at f=8..14 has low hips (y=700, torso~36 deg), then hips shoot up to y=635 (13 cm) by f=18 BEFORE bar leaves floor at f=20.
    def bar_fn(f):
        rise = max(0.0, (f - 20) / 14.0) * 200.0
        return 505.0, 820.0 - rise

    def dl_pose(hip_xy, sh_xy):
        return {11: sh_xy, 23: hip_xy, 25: (540, 720), 27: (500, 830), 29: (460, 850), 31: (540, 850)}

    frames = []
    for f in range(0, 44, 2):
        if f <= 14:
            pts = dl_pose((400, 700), (540, 510))
        elif 16 <= f <= 24:
            pts = dl_pose((410, 635), (610, 560))  # Hips shot up before bar started moving at f=20
        else:
            pts = dl_pose((490, 560), (495, 340))
        frames.append(_make_frame(f, pts))

    payload = _make_payload(44, bar_fn, [(20, 36, 0.40)])
    pose_res = {'side': 'left', 'width': W, 'height': H, 'fps': FPS, 'options': {'view': 'side'}, 'frames': frames}
    mech = pm.analyze_mechanics('deadlift', payload, pose_res)
    assert mech['status'] == 'ready'
    assert mech['repetitions'][0]['hip_shoot'] is True
    assert mech['takeaway']['compensation'] is True


def test_bench_occluded_bottom_height_gate_rejects_half_rep():
    # Rep 1 bottom visible at y=500 (elbow ~90 deg); Rep 2 bottom occluded around y=500, only half-rep 15 cm higher (y=425) visible.
    def bar_fn(f):
        c = 14 if f < 40 else 60
        return 640.0, 500.0 - abs(f - c) * 10.0

    frames = []
    for f in range(0, 80, 2):
        if 54 <= f <= 66:
            continue  # True bottom of rep 2 missing (anything outside is >=14 cm above bar bottom)
        pts = _frame_pts({
            11: (670, 710), 13: (640, 680), 15: (640, 500),
            23: (360, 720), 25: (210, 730), 27: (190, 860),
        })
        if f >= 50:
            # Raised forearm at mid-rep
            pts = _frame_pts({
                11: (670, 710), 13: (615, 610), 15: (640, 425),
                23: (360, 720), 25: (210, 730), 27: (190, 860),
            })
        frames.append({'frame': f, 'timestamp_ms': int(f / FPS * 1000), 'points': pts, 'angles': None, 'reason': None})

    payload = _make_payload(80, bar_fn, [(14, 30, 0.35), (60, 76, 0.35)])
    pose_res = {'side': 'left', 'width': W, 'height': H, 'fps': FPS, 'options': {'view': 'side'}, 'frames': frames}
    mech = pm.analyze_mechanics('bench', payload, pose_res)
    r1, r2 = mech['repetitions']
    assert r1['metrics']['bottom_elbow_deg'] is not None
    assert r2['metrics']['bottom_elbow_deg'] is None
    assert 'shallow_touch' not in mech['takeaway']['compensation_reasons']


def test_analyze_pose_single_hip_and_bench_upper_only_fallback(tmp_path, monkeypatch):
    import cv2

    class Cap12:
        def __init__(self, *a): self.i = 0
        def isOpened(self): return True
        def get(self, k): return {3: 100, 4: 200, 5: 30, 7: 8}[k]
        def read(self):
            if self.i >= 8: return False, None
            self.i += 1
            return True, np.zeros((200, 100, 3), np.uint8)
        def release(self): pass

    monkeypatch.setattr(cv2, 'VideoCapture', Cap12)
    model = tmp_path / 'fake.task'
    model.write_bytes(b'x')

    class SingleHipEngine:
        def __init__(self, *a): pass
        def detect(self, rgb, ts):
            p = [[0, 0, 0, 0] for _ in range(33)]
            # Only left hip visible (right hip missing/low confidence), plus left squat chain
            for i, x, y in [(11, .3, .1), (23, .3, .4), (25, .7, .4), (27, .7, .8)]:
                p[i] = [x, y, 0.9, 0.9]
            p[24] = [.3, .4, 0.1, 0.1]
            return [p]
        def close(self): pass

    r_sq = pa.analyze_pose('v.mp4', model, {'roi': [0, 0, 1, 1], 'confirmed': True}, engine_factory=SingleHipEngine)
    assert r_sq['frames'][0]['reason'] is None
    assert r_sq['frames'][0]['angles']['knee_flexion'] == 90

    class BenchUpperOnlyEngine:
        def __init__(self, *a): pass
        def detect(self, rgb, ts):
            p = [[0, 0, 0, 0] for _ in range(33)]
            # Both hips occluded; horizontal supine left upper arm clear
            for i, x, y in [(11, .7, .7), (13, .65, .6), (15, .65, .4)]:
                p[i] = [x, y, 0.9, 0.9]
            return [p]
        def close(self): pass

    r_bn = pa.analyze_pose('v.mp4', model, {'roi': [0, 0, 1, 1], 'confirmed': True}, engine_factory=BenchUpperOnlyEngine)
    assert r_bn['side'] == 'left'
    assert r_bn['frames'][0]['reason'] == 'occluded_or_geometry'  # standing angles unavailable, points kept!
    assert r_bn['frames'][0]['points'][13] is not None


def test_row_bilingual_alignment_and_early_vs_late_compensation():
    def bar_fn(f):
        return 560.0, 600.0 - (f % 25) * 4.0

    def row_pose(torso_deg, el_above_back=True):
        rad = math.radians(torso_deg)
        sh = (500.0 + 200.0 * math.sin(rad), 600.0 - 200.0 * math.cos(rad))
        el = (sh[0] - 40.0, sh[1] - 45.0) if el_above_back else (sh[0] + 10.0, sh[1] + 90.0)
        return {11: sh, 13: el, 15: (el[0] + 20.0, el[1] + 80.0),
                23: (500.0, 600.0), 25: (520.0, 720.0), 27: (500.0, 830.0),
                29: (460.0, 850.0), 31: (540.0, 850.0)}

    # Rep 1 swings & misses dorsal plane, Rep 2 is steady & passes dorsal plane (equal ROM) -> bilingual matches + late_compensation=False
    frames = []
    for f in range(0, 70, 2):
        if f < 30:
            deg = 60.0 if f < 16 else 35.0
            pts = row_pose(deg, el_above_back=False)
        else:
            pts = row_pose(60.0, el_above_back=True)
        frames.append(_make_frame(f, pts))

    payload = _make_payload(70, bar_fn, [(8, 24, 0.40), (38, 56, 0.40)])
    pose_res = {'side': 'left', 'width': W, 'height': H, 'fps': FPS, 'options': {'view': 'side'}, 'frames': frames}
    mech = pm.analyze_mechanics('row', payload, pose_res)
    assert mech['takeaway']['compensation'] is True
    assert mech['takeaway']['late_compensation'] is False

    # Single rep failing dorsal plane must match English warning too
    payload_1 = _make_payload(30, bar_fn, [(8, 24, 0.40)])
    mech_1 = pm.analyze_mechanics('row', payload_1, {'side': 'left', 'width': W, 'height': H, 'fps': FPS, 'options': {'view': 'side'}, 'frames': frames[:15]})
    rom_sig = next(s for s in mech_1['signals'] if s['key'] == 'rom')
    assert rom_sig['tone'] == 'warm'
    assert 'shy of' in rom_sig['detail_en']


def test_legacy_catalog_row_name_collision_migration(tmp_path):
    import sqlite3
    from app_store import Store

    db_path = tmp_path / 'openvbt.sqlite3'
    with sqlite3.connect(str(db_path)) as db:
        db.execute("""CREATE TABLE catalog (
            kind TEXT NOT NULL, id TEXT NOT NULL, name TEXT NOT NULL,
            icon TEXT NOT NULL DEFAULT 'other', builtin INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(kind,id), UNIQUE(kind,name))""")
        for k, n in [('squat', '深蹲'), ('deadlift', '硬拉'), ('bench', '卧推'), ('other', '其他动作')]:
            db.execute('INSERT INTO catalog VALUES (?,?,?,?,1)', ('exercise', k, n, k))
        db.execute('INSERT INTO catalog VALUES (?,?,?,?,0)', ('exercise', 'custom_1234', '划船', 'other'))

    store = Store(tmp_path)
    ex_list = store.catalog()['exercise']
    ids = {x['id']: x for x in ex_list}
    assert 'custom_1234' in ids and ids['custom_1234']['name'] == '划船'
    assert 'row' in ids and ids['row']['builtin'] == 1


def test_bench_truncated_first_rep_and_acute_elbow_rejected():
    # Rep 1 starts at frame 1 without prior eccentric phase, fast upward velocity (0.56 m/s),
    # acute occluded elbow (~24 deg), and high bar touch offset; Rep 2 & 3 are clean.
    def bar_fn(f):
        if f < 25:
            return 600.0, 420.0 - f * 5.0
        c = 35 if f < 60 else 70
        return 640.0, 500.0 - abs(f - c) * 5.0

    frames = []
    for f in range(0, 90):
        if f < 10:
            # Acutely pinched V-shape (~24 deg) shoulder occlusion near truncated start
            pts = {
                11: (640, 710), 13: (640, 680), 15: (615, 595),
                23: (360, 720), 25: (210, 730), 27: (190, 860),
            }
        else:
            pts = {
                11: (670, 710), 13: (640, 680), 15: (640, 500),
                23: (360, 720), 25: (210, 730), 27: (190, 860),
            }
        frames.append(_make_frame(f, pts))

    payload = _make_payload(90, bar_fn, [(1, 20, 0.35), (35, 55, 0.35), (70, 88, 0.35)])
    payload['analysis']['velocities'] = [0.56 if f < 18 else 0.45 for f in range(90)]
    pose_res = {'side': 'left', 'width': W, 'height': H, 'fps': FPS, 'options': {'view': 'side'}, 'frames': frames}
    mech = pm.analyze_mechanics('bench', payload, pose_res)

    assert mech['status'] == 'ready'
    r1, r2, r3 = mech['repetitions']
    assert r1['metrics'] == {'forearm_tilt_deg': None, 'bottom_elbow_deg': None, 'touch_to_shoulder_cm': None}
    assert r2['metrics']['bottom_elbow_deg'] == pytest.approx(135.0, abs=1.0)
    assert r3['metrics']['bottom_elbow_deg'] == pytest.approx(135.0, abs=1.0)
    assert 'shallow_touch' not in mech['takeaway']['compensation_reasons']
    assert 'touch_spread' not in mech['takeaway']['compensation_reasons']


def test_bench_occluded_wrist_below_or_collapsed_on_elbow_returns_limited():
    # Wrist occluded behind plate collapses at/below elbow height -> should not report 90 deg forearm skew.
    def bar_fn(f):
        return 350.0, 520.0 - abs(f - 15) * 4.0

    frames = []
    for f in range(0, 35, 2):
        pts = {
            12: (264, 521), 14: (340, 565), 16: (326, 566),
            24: (650, 550), 26: (780, 600), 28: (790, 750),
        }
        frames.append(_make_frame(f, pts))

    payload = _make_payload(35, bar_fn, [(15, 32, 0.35)])
    pose_res = {'side': 'right', 'width': W, 'height': H, 'fps': FPS, 'options': {'view': 'side'}, 'frames': frames}
    mech = pm.analyze_mechanics('bench', payload, pose_res)

    assert mech['status'] == 'limited'
    assert mech['signals'] == []
    assert mech['takeaway'] is None


def test_bench_shallow_touch_requires_higher_bar_and_wider_elbow():
    # Base arm at bottom: sh=(670,710), el=(640,680), wr=(640,500) -> elbow ~135 deg.
    # Wide arm at bottom: el=(665,680), wr=(605,500) -> elbow ~171 deg (+36 deg).
    def run_case(rep2_bar_bottom_y: float):
        def bar_fn(f):
            if f < 40:
                return 640.0, 500.0 - abs(f - 14) * 5.0
            return 640.0, rep2_bar_bottom_y - abs(f - 54) * 5.0

        frames = []
        for f in range(0, 80, 2):
            if f < 40:
                pts = {11: (670, 710), 13: (640, 680), 15: (640, 500), 23: (360, 720)}
            else:
                pts = {11: (670, 710), 13: (665, 680), 15: (605, 500), 23: (360, 720)}
            frames.append(_make_frame(f, pts))

        payload = _make_payload(80, bar_fn, [(14, 30, 0.35), (54, 70, 0.35)])
        pose_res = {'side': 'left', 'width': W, 'height': H, 'fps': FPS, 'options': {'view': 'side'}, 'frames': frames}
        return pm.analyze_mechanics('bench', payload, pose_res)

    # Positive case: bar bottom is 5 cm higher (25 px smaller y) on rep 2 -> shallow_touch triggers.
    mech_shallow = run_case(475.0)
    assert 'shallow_touch' in mech_shallow['takeaway']['compensation_reasons']

    # Negative case: bar bottom is 2 cm deeper (10 px larger y) despite wider elbow -> must NOT trigger shallow_touch.
    mech_deep = run_case(510.0)
    assert 'shallow_touch' not in mech_deep['takeaway']['compensation_reasons']


def test_bench_touch_spread_uses_median_shoulder_against_jitter():
    # Bar touch x stays constant at 640 across 4 reps, while shoulder x jitters +/-18 px on dark shirt.
    centers = [14, 34, 54, 74]
    sh_xs = [652.0, 688.0, 668.0, 672.0]

    def bar_fn(f):
        nearest_c = min(centers, key=lambda c: abs(f - c))
        return 640.0, 500.0 - abs(f - nearest_c) * 4.0

    frames = []
    for f in range(0, 95):
        idx = min(range(len(centers)), key=lambda i: abs(f - centers[i]))
        pts = {
            11: (sh_xs[idx], 710.0), 13: (640.0, 680.0), 15: (640.0, 500.0),
            23: (360.0, 720.0), 25: (210.0, 730.0), 27: (190.0, 860.0),
        }
        frames.append(_make_frame(f, pts))

    payload = _make_payload(95, bar_fn, [(c, c + 12, 0.35) for c in centers])
    pose_res = {'side': 'left', 'width': W, 'height': H, 'fps': FPS, 'options': {'view': 'side'}, 'frames': frames}
    mech = pm.analyze_mechanics('bench', payload, pose_res)

    touch_sig = next(s for s in mech['signals'] if s['key'] == 'touch')
    assert touch_sig['tone'] == 'good'
    assert '0.0 cm' in touch_sig['value_zh']
    assert 'touch_spread' not in mech['takeaway']['compensation_reasons']


