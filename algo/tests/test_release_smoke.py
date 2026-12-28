"""Release-readiness smoke tests: auth/healthz, manual fallback, model checks, mechanics, assets."""
from __future__ import annotations

import io
import json
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import download_models
import pose_mechanics
import serve
from openvbt_algo.model import NullPlateDetector, PlateDetector


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _http(url, *, method="GET", body=None, headers=None):
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(req, timeout=5) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read()


def test_healthz_auth_and_session_revocation(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENVBT_ACCESS_PASSWORD", "test-pass-123")
    monkeypatch.setattr(serve, "MODEL", tmp_path / "missing.onnx")
    monkeypatch.setattr(serve, "_DETECTOR", None)
    monkeypatch.setattr(serve, "_DETECTOR_MODE", "unloaded")
    monkeypatch.setattr(serve, "_DETECTOR_FAILED", None)

    server = serve.create_server("127.0.0.1", 0, tmp_path / "data")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        status, _, raw = _http(base + "/healthz")
        assert status == 200
        assert json.loads(raw) == {"ok": True}

        status, _, _ = _http(base + "/api/health")
        assert status == 401

        status, hdrs, raw = _http(
            base + "/login",
            method="POST",
            body=json.dumps({"password": "test-pass-123"}).encode(),
            headers={"Content-Type": "application/json"},
        )
        assert status == 200 and json.loads(raw)["ok"] is True
        cookie_hdr = hdrs.get("Set-Cookie") or hdrs.get("set-cookie") or ""
        m = re.search(r"openvbt_session=([^;]+)", cookie_hdr)
        assert m, f"Missing session cookie: {cookie_hdr}"
        token = m.group(1)

        status, _, raw = _http(base + "/api/health", headers={"Cookie": f"openvbt_session={token}"})
        assert status == 200
        health = json.loads(raw)
        assert health["ok"] is True
        assert health["model"] is False
        assert health["model_loaded"] is False
        assert health["detector_mode"] == "manual"

        # Logout revokes session server-side
        status, _, _ = _http(base + "/logout", method="POST", headers={"Cookie": f"openvbt_session={token}"})
        assert status == 303

        status, _, _ = _http(base + "/api/health", headers={"Cookie": f"openvbt_session={token}"})
        assert status == 401

        # Expired session is rejected
        expired_tok = server.application.issue_session()
        server.application._sessions[expired_tok] = time.time() - 10
        assert server.application.verify_session(expired_tok) is False
    finally:
        server.shutdown()
        server.server_close()


def test_corrupt_detector_falls_back_to_manual(tmp_path, monkeypatch):
    bad = tmp_path / "corrupt.onnx"
    bad.write_bytes(b"not-an-onnx-file")
    monkeypatch.setattr(serve, "MODEL", bad)
    monkeypatch.setattr(serve, "_DETECTOR", None)
    monkeypatch.setattr(serve, "_DETECTOR_MODE", "unloaded")
    monkeypatch.setattr(serve, "_DETECTOR_FAILED", None)

    det = serve.get_detector()
    assert isinstance(det, NullPlateDetector)
    assert serve._DETECTOR_MODE == "manual"
    assert serve._DETECTOR_FAILED


def test_download_models_quarantine_and_size_limit(tmp_path, monkeypatch):
    bad = tmp_path / download_models.MODELS["detector"]["filename"]
    bad.write_bytes(b"corrupt-bytes")

    def boom(url, dest, max_bytes):
        raise OSError("offline")

    monkeypatch.setattr(download_models, "_download_to", boom)
    with pytest.raises(OSError):
        download_models.ensure_model("detector", tmp_path)
    assert not bad.exists()
    assert (tmp_path / (bad.name + ".invalid")).is_file()

    src = io.BytesIO(b"x" * 2048)
    dst = io.BytesIO()
    with pytest.raises(RuntimeError, match="size limit"):
        download_models._copy_limited(src, dst, 1024, "test.bin")


def test_analyze_file_confirmed_seed_frame_and_bounds(tmp_path, monkeypatch):
    video = tmp_path / "tiny.mp4"
    writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"mp4v"), 30.0, (64, 48))
    frame = np.zeros((48, 64, 3), dtype=np.uint8)
    for _ in range(4):
        writer.write(frame)
    writer.release()

    monkeypatch.setattr(serve, "_DETECTOR", NullPlateDetector())
    monkeypatch.setattr(serve, "_DETECTOR_MODE", "manual")

    with pytest.raises(ValueError, match="超出画面"):
        serve.analyze_file(video, 0.45, "auto", "hybrid", confirmed_seed={"frame": 0, "box": [0, 0, 200, 40]})

    captured = {}

    class _DummyRes:
        def to_dict(self):
            return {"rep_count": 0}

    def fake_tracked(path, det, seed_frame, seed_box, cfg, tracker="hybrid"):
        captured["frame"] = seed_frame
        captured["box"] = seed_box
        return _DummyRes()

    import openvbt_algo.pipeline as pl
    monkeypatch.setattr(pl, "analyze_video_tracked", fake_tracked)
    out = serve.analyze_file(video, 0.45, "auto", "hybrid", confirmed_seed={"frame": 2, "box": [8, 8, 28, 28]})
    assert captured["frame"] == 2
    assert out["seed"]["frame"] == 2


def test_generic_3out_shape_validation():
    det = PlateDetector.__new__(PlateDetector)
    det.backend = "generic_3out"
    det.input_name = "input"
    det.plate_class_ids = (7,)

    class _BadSess:
        def run(self, *_):
            return [np.zeros((2, 4), dtype=np.float32), np.array([0.9], dtype=np.float32), np.array([1], dtype=np.int64)]

    det.sess = _BadSess()
    with pytest.raises(ValueError, match="Incompatible 3-output"):
        det.detect(np.zeros((32, 32, 3), dtype=np.uint8))

    class _BatchedSess:
        def run(self, *_):
            return [
                np.array([[[2.0, 3.0, 12.0, 13.0]]], dtype=np.float32),
                np.array([[0.85]], dtype=np.float32),
                np.array([[1]], dtype=np.int64),
            ]

    det.sess = _BatchedSess()
    res = det.detect(np.zeros((32, 32, 3), dtype=np.uint8), score_threshold=0.5)
    assert len(res) == 1 and res[0].box == (2.0, 3.0, 12.0, 13.0)


def _pose_pts(joint_px: dict[int, tuple[float, float]], w: int = 1000, h: int = 1000) -> list:
    pts = [None] * 33
    for pid, (x, y) in joint_px.items():
        pts[pid] = [x / w, y / h, 0.95]
    return pts


def test_squat_torso_drift_handles_truncated_first_rep():
    # Rep 1 truncated (missing eccentric, starts fast at frame 0); reps 2 and 3 valid with bottom torso lean widening ~18 deg -> ~38 deg.
    w, h, mpp = 1000, 1000, 0.002  # 5 px = 1 cm
    n = 90
    indices = list(range(n))
    bar_path = [[500.0 * mpp, (h - 500.0) * mpp] for _ in indices]
    for f in range(0, 16):
        by = 600.0 - f * 15.0
        bar_path[f] = [500.0 * mpp, (h - by) * mpp]

    def sq_joints(sh_x, sh_y):
        return {
            11: (sh_x, sh_y),
            23: (500.0, 620.0),
            25: (580.0, 600.0),
            27: (500.0, 830.0),
            29: (460.0, 850.0),
            31: (540.0, 850.0),
        }

    frames = []
    for f in range(0, 16):
        frames.append({"frame": f, "points": _pose_pts(sq_joints(560.0, 380.0))})
    for f in range(20, 51):
        # Rep 2: dx=+60, dy=-240 => ~14 deg torso lean
        frames.append({"frame": f, "points": _pose_pts(sq_joints(560.0, 380.0))})
    for f in range(55, 86):
        # Rep 3: dx=+180, dy=-240 => ~37 deg torso lean (+23 deg drift)
        frames.append({"frame": f, "points": _pose_pts(sq_joints(680.0, 380.0))})

    item = {
        "metadata": {"exercise": "squat"},
        "payload": {
            "seed": {"frame": 0, "width": w, "height": h, "frames": n, "box": [400, 400, 500, 500]},
            "analysis": {
                "fps": 30.0,
                "meters_per_pixel_h": mpp,
                "meters_per_pixel_v": mpp,
                "frame_indices": indices,
                "bar_path": bar_path,
                "velocities": [0.45 if f < 16 else 0.3 for f in indices],
                "repetitions": [
                    {"rep_number": 1, "kind": "concentric", "start_frame": 0, "end_frame": 15, "range_of_motion": 0.45, "average_velocity": 0.5, "duration_ms": 500},
                    {"rep_number": 2, "kind": "eccentric", "start_frame": 20, "end_frame": 35, "range_of_motion": -0.5, "average_velocity": -0.5, "duration_ms": 500},
                    {"rep_number": 2, "kind": "concentric", "start_frame": 36, "end_frame": 50, "range_of_motion": 0.5, "average_velocity": 0.5, "duration_ms": 467},
                    {"rep_number": 3, "kind": "eccentric", "start_frame": 55, "end_frame": 70, "range_of_motion": -0.5, "average_velocity": -0.5, "duration_ms": 500},
                    {"rep_number": 3, "kind": "concentric", "start_frame": 71, "end_frame": 85, "range_of_motion": 0.5, "average_velocity": 0.5, "duration_ms": 467},
                ],
            },
        },
    }
    pose_res = {"width": w, "height": h, "side": "left", "frames": frames}
    mech = pose_mechanics.analyze_mechanics(item, pose_res)
    assert mech["repetitions"][0]["bottom_torso_deg"] is None
    assert "torso_drift" in mech["takeaway"]["compensation_reasons"]


def test_bench_no_bar_height_does_not_flag_shallow_and_signed_spread():
    w, h, mpp = 1000, 1000, 0.002  # 5 px = 1 cm

    def bench_frame(f, el_px, wr_px):
        return {
            "frame": f,
            "points": _pose_pts({11: (500.0, 500.0), 13: el_px, 15: wr_px}, w, h),
        }

    # Case 1: elbow angle widens ~45 -> ~73 deg across 2 reps, but bar_path is empty => no bar height confirmation => no shallow_touch
    item_no_bar = {
        "metadata": {"exercise": "bench"},
        "payload": {
            "seed": {"frame": 0, "width": w, "height": h, "frames": 50, "box": [400, 400, 500, 500]},
            "analysis": {
                "fps": 30.0,
                "meters_per_pixel_h": mpp,
                "meters_per_pixel_v": mpp,
                "frame_indices": [],
                "bar_path": [],
                "repetitions": [
                    {"rep_number": 1, "kind": "eccentric", "start_frame": 0, "end_frame": 10, "range_of_motion": -0.3, "average_velocity": -0.4, "duration_ms": 333},
                    {"rep_number": 1, "kind": "concentric", "start_frame": 10, "end_frame": 20, "range_of_motion": 0.3, "average_velocity": 0.4, "duration_ms": 333},
                    {"rep_number": 2, "kind": "eccentric", "start_frame": 25, "end_frame": 35, "range_of_motion": -0.3, "average_velocity": -0.4, "duration_ms": 333},
                    {"rep_number": 2, "kind": "concentric", "start_frame": 35, "end_frame": 45, "range_of_motion": 0.3, "average_velocity": 0.4, "duration_ms": 333},
                ],
            },
        },
    }
    pose_no_bar = {
        "width": w,
        "height": h,
        "side": "left",
        "frames": [
            bench_frame(10, (580.0, 580.0), (580.0, 440.0)),
            bench_frame(35, (600.0, 530.0), (600.0, 390.0)),
        ],
    }
    mech1 = pose_mechanics.analyze_mechanics(item_no_bar, pose_no_bar)
    assert mech1["takeaway"] is not None
    assert "shallow_touch" not in mech1["takeaway"]["compensation_reasons"]

    # Case 2: facing is None (no hip), rep 1 bar at -3 cm (485 px), rep 2 bar at +3 cm (515 px) => spread = 6.0 cm -> touch_spread!
    item_spread = {
        "metadata": {"exercise": "bench"},
        "payload": {
            "seed": {"frame": 0, "width": w, "height": h, "frames": 50, "box": [400, 400, 500, 500]},
            "analysis": {
                "fps": 30.0,
                "meters_per_pixel_h": mpp,
                "meters_per_pixel_v": mpp,
                "frame_indices": [10, 35],
                "bar_path": [[485.0 * mpp, (h - 440.0) * mpp], [515.0 * mpp, (h - 440.0) * mpp]],
                "repetitions": [
                    {"rep_number": 1, "kind": "eccentric", "start_frame": 0, "end_frame": 10, "range_of_motion": -0.3, "average_velocity": -0.4, "duration_ms": 333},
                    {"rep_number": 1, "kind": "concentric", "start_frame": 10, "end_frame": 20, "range_of_motion": 0.3, "average_velocity": 0.4, "duration_ms": 333},
                    {"rep_number": 2, "kind": "eccentric", "start_frame": 25, "end_frame": 35, "range_of_motion": -0.3, "average_velocity": -0.4, "duration_ms": 333},
                    {"rep_number": 2, "kind": "concentric", "start_frame": 35, "end_frame": 45, "range_of_motion": 0.3, "average_velocity": 0.4, "duration_ms": 333},
                ],
            },
        },
    }
    pose_spread = {
        "width": w,
        "height": h,
        "side": "left",
        "frames": [
            bench_frame(10, (580.0, 580.0), (580.0, 440.0)),
            bench_frame(35, (580.0, 580.0), (580.0, 440.0)),
        ],
    }
    mech2 = pose_mechanics.analyze_mechanics(item_spread, pose_spread)
    assert "touch_spread" in mech2["takeaway"]["compensation_reasons"]
    touch_sig = next(s for s in mech2["signals"] if s["key"] == "touch")
    assert "6.0 cm" in touch_sig["value_zh"]

    # Case 3: single valid elbow observation does not claim "全程触胸深度稳定一致"
    item_single = {
        "metadata": {"exercise": "bench"},
        "payload": {
            "seed": {"frame": 0, "width": w, "height": h, "frames": 30, "box": [400, 400, 500, 500]},
            "analysis": {
                "fps": 30.0,
                "meters_per_pixel_h": mpp,
                "meters_per_pixel_v": mpp,
                "frame_indices": [10],
                "bar_path": [[500.0 * mpp, (h - 440.0) * mpp]],
                "repetitions": [
                    {"rep_number": 1, "kind": "eccentric", "start_frame": 0, "end_frame": 10, "range_of_motion": -0.3, "average_velocity": -0.4, "duration_ms": 333},
                    {"rep_number": 1, "kind": "concentric", "start_frame": 10, "end_frame": 20, "range_of_motion": 0.3, "average_velocity": 0.4, "duration_ms": 333},
                ],
            },
        },
    }
    mech3 = pose_mechanics.analyze_mechanics(
        item_single,
        {
            "width": w,
            "height": h,
            "side": "left",
            "frames": [bench_frame(f, (580.0, 580.0), (580.0, 440.0)) for f in range(8, 13)],
        },
    )
    elbow_sig = next(s for s in mech3["signals"] if s["key"] == "elbow")
    assert elbow_sig["tone"] == "cool"
    assert "全程" not in elbow_sig["detail_zh"]


def test_release_assets_and_desktop_spec():
    sw = (ROOT / "ui" / "sw.js").read_text(encoding="utf-8")
    m = re.search(r"const SHELL=\[(.*?)\];", sw)
    assert m, "SHELL list missing in ui/sw.js"
    entries = re.findall(r"'([^']+)'", m.group(1))
    assert entries
    for entry in entries:
        rel = "index.html" if entry == "/" else entry.lstrip("/")
        assert (ROOT / "ui" / rel).is_file(), f"Missing SW asset: {entry}"

    build_py = (ROOT / "desktop" / "build.py").read_text(encoding="utf-8")
    specs = re.findall(r"desktop/([A-Za-z0-9_.-]+\.spec)", build_py)
    assert specs
    for spec in specs:
        assert (ROOT / "desktop" / spec).is_file(), f"Missing PyInstaller spec: desktop/{spec}"
