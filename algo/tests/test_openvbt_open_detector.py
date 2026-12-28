"""Tests for open-source KineDet decoding, zero-model manual fallback, and model checksums."""
from __future__ import annotations

import hashlib
import math
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "algo"))
sys.path.insert(0, str(ROOT / "scripts"))

import download_models
import serve
from openvbt_algo.model import (
    KINEDET_INPUT_SIZE,
    NullPlateDetector,
    decode_kinedet,
    preprocess_kinedet,
)


def test_kinedet_preprocess_and_decode_filters_plate_class_and_nms():
    rgb = np.zeros((1280, 720, 3), dtype=np.uint8)
    tensor, scale = preprocess_kinedet(rgb)
    assert tensor.shape == (1, 3, KINEDET_INPUT_SIZE, KINEDET_INPUT_SIZE)
    assert scale == pytest.approx(640.0 / 1280.0)

    # Synthetic YOLOX (1, 8400, 13): stride-16 block starts at row 80*80 = 6400 (grid 40x40).
    raw = np.zeros((1, 8400, 13), dtype=np.float32)
    stride = 16
    grid = 640 // stride

    def place(gx: int, gy: int, bw_px: float, bh_px: float, obj: float, cid: int, cprob: float):
        slot = 6400 + gy * grid + gx
        raw[0, slot, 0] = 0.5
        raw[0, slot, 1] = 0.5
        raw[0, slot, 2] = math.log((bw_px * scale) / stride)
        raw[0, slot, 3] = math.log((bh_px * scale) / stride)
        raw[0, slot, 4] = obj
        raw[0, slot, 5 + cid] = cprob

    # Class 7 ("plate"): primary detection + overlapping duplicate (suppressed by NMS)
    place(10, 15, 200.0, 200.0, 0.95, 7, 0.95)
    place(10, 16, 198.0, 198.0, 0.80, 7, 0.90)
    # Class 4 ("bench"): high score but must be filtered out when plate_class_ids=(7,)
    place(20, 20, 300.0, 120.0, 0.99, 4, 0.99)

    dets = decode_kinedet(raw, 720, 1280, scale, score_threshold=0.45)
    assert len(dets) == 1
    assert dets[0].score == pytest.approx(0.95 * 0.95, abs=1e-3)
    assert dets[0].width == pytest.approx(200.0, abs=1.0)
    assert dets[0].height == pytest.approx(200.0, abs=1.0)


def test_server_falls_back_to_manual_mode_without_detector_weights(tmp_path, monkeypatch):
    missing_model = tmp_path / "does-not-exist.onnx"
    monkeypatch.setattr(serve, "MODEL", missing_model)
    monkeypatch.setattr(serve, "_DETECTOR", None)
    monkeypatch.setattr(serve, "_DETECTOR_MODE", "unloaded")
    monkeypatch.setattr(serve, "_DETECTOR_FAILED", None)

    det = serve.get_detector()
    assert isinstance(det, NullPlateDetector)
    assert serve._DETECTOR_MODE == "manual"

    # Write a tiny 10-frame synthetic MP4 and confirm prepare_plate works without ML weights
    clip = tmp_path / "clip.mp4"
    writer = cv2.VideoWriter(str(clip), cv2.VideoWriter_fourcc(*"mp4v"), 30.0, (320, 240))
    for i in range(10):
        frame = np.full((240, 320, 3), 60 + i * 5, dtype=np.uint8)
        cv2.circle(frame, (160, 120 - i * 4), 30, (255, 255, 255), -1)
        writer.write(frame)
    writer.release()

    poster = tmp_path / "poster.jpg"
    preview = serve.prepare_plate(clip, "hybrid", poster)
    assert preview["selection"] == "manual_required"
    assert preview["candidates"] == []
    assert preview["box"] is None
    assert preview["frame"] == preview["frames"] // 2
    assert poster.is_file()


def test_download_models_skips_when_sha256_matches(tmp_path, monkeypatch):
    fake_bytes = b"openvbt-test-weights"
    fake_sha = hashlib.sha256(fake_bytes).hexdigest()
    target = tmp_path / "fake.onnx"
    target.write_bytes(fake_bytes)

    monkeypatch.setitem(download_models.MODELS, "fake", {
        "filename": "fake.onnx",
        "url": "https://example.invalid/should-not-be-called",
        "sha256": fake_sha,
        "license": "Apache-2.0",
        "zip_member": None,
        "default": False,
    })

    def fail_download(*_a, **_kw):
        raise AssertionError("Should not re-download a verified file")

    monkeypatch.setattr(download_models, "_download_to", fail_download)
    assert download_models.ensure_model("fake", tmp_path) == target
