"""Barbell weight-plate detection backends (ONNX Runtime) and manual fallback.

Supports:
1. KineDet YOLOX-Tiny ONNX (``bubba-fit/kinedet``, ``kd-gym-tiny-640.onnx``,
   Apache-2.0): input ``(1, 3, 640, 640)`` RGB [0..255] letterboxed with 114
   padding, single output ``(1, 8400, 13)`` decoded on strides (8, 16, 32).
2. Generic 3-output ONNX object detectors returning ``(boxes[N,4], scores[N],
   labels[N])`` on ``[0..1]`` float32 NCHW RGB inputs.
3. ``NullPlateDetector`` for zero-model manual box selection mode.
"""
from __future__ import annotations

import math
import os
from dataclasses import dataclass

import cv2
import numpy as np

try:
    import onnxruntime as ort
except ImportError:  # pragma: no cover
    ort = None

MEAN = np.zeros(3, dtype=np.float32)
STD = np.ones(3, dtype=np.float32)

KINEDET_INPUT_SIZE = 640
KINEDET_STRIDES = (8, 16, 32)
KINEDET_CLASSES = (
    "barbell_endcap",
    "barbell_shaft",
    "dumbbell",
    "kettlebell",
    "bench",
    "pull_up_bar",
    "cable_handle",
    "plate",
)
KINEDET_PLATE_CLASS_IDS = (7,)


@dataclass
class Detection:
    box: tuple[float, float, float, float]   # x1, y1, x2, y2 in original image pixels
    score: float
    label: int = 1

    @property
    def width(self) -> float:
        return self.box[2] - self.box[0]

    @property
    def height(self) -> float:
        return self.box[3] - self.box[1]

    @property
    def center(self) -> tuple[float, float]:
        return ((self.box[0] + self.box[2]) / 2.0,
                (self.box[1] + self.box[3]) / 2.0)

    @property
    def diameter_px(self) -> float:
        """Mean of bounding-box width and height (side-view plate diameter)."""
        return (self.width + self.height) / 2.0


def _nms_xyxy(boxes: np.ndarray, scores: np.ndarray, iou_thresh: float = 0.45,
              limit: int = 24) -> list[int]:
    order = np.argsort(-scores)
    kept: list[int] = []
    for idx in order:
        if len(kept) >= limit:
            break
        b = boxes[idx]
        suppress = False
        for k in kept:
            a = boxes[k]
            ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
            ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
            inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
            if inter <= 0.0:
                continue
            union = ((a[2] - a[0]) * (a[3] - a[1])
                     + (b[2] - b[0]) * (b[3] - b[1]) - inter)
            if union > 0.0 and inter / union > iou_thresh:
                suppress = True
                break
        if not suppress:
            kept.append(int(idx))
    return kept


def preprocess_kinedet(rgb: np.ndarray, size: int = KINEDET_INPUT_SIZE) -> tuple[np.ndarray, float]:
    """Aspect-preserving top-left resize with (114, 114, 114) padding, float32 RGB [0..255]."""
    h, w = rgb.shape[:2]
    scale = min(size / float(h), size / float(w))
    nh = max(1, min(size, int(h * scale)))
    nw = max(1, min(size, int(w * scale)))
    resized = cv2.resize(rgb, (nw, nh), interpolation=cv2.INTER_LINEAR)
    canvas = np.full((size, size, 3), 114, dtype=np.uint8)
    canvas[:nh, :nw] = resized
    tensor = np.ascontiguousarray(canvas.astype(np.float32).transpose(2, 0, 1)[None])
    return tensor, scale


def decode_kinedet(raw: np.ndarray, img_w: int, img_h: int, scale: float, *,
                   score_threshold: float = 0.45,
                   iou_threshold: float = 0.45,
                   class_ids: tuple[int, ...] = KINEDET_PLATE_CLASS_IDS,
                   max_det: int = 24) -> list[Detection]:
    """Decode KineDet YOLOX-Tiny ``(1, 8400, 13)`` predictions to pixel-space Detections."""
    preds = raw[0] if raw.ndim == 3 else raw
    if preds.shape != (8400, 13):
        raise ValueError(f"Expected KineDet predictions shape (8400, 13), got {preds.shape}")

    eff_thr = max(float(score_threshold), 1e-4)
    allowed = set(class_ids)
    boxes: list[list[float]] = []
    scores: list[float] = []
    labels: list[int] = []

    row = 0
    for stride in KINEDET_STRIDES:
        grid = KINEDET_INPUT_SIZE // stride
        n = grid * grid
        block = preds[row:row + n]
        row += n
        obj = block[:, 4]
        cls_idx = block[:, 5:].argmax(axis=1)
        cls_prob = block[np.arange(n), 5 + cls_idx]
        score = obj * cls_prob
        mask = score >= eff_thr
        if not mask.any():
            continue
        for slot in np.nonzero(mask)[0]:
            cid = int(cls_idx[slot])
            if cid not in allowed:
                continue
            dx, dy, lw, lh = block[slot, :4]
            cx = (float(dx) + float(slot % grid)) * stride / scale
            cy = (float(dy) + float(slot // grid)) * stride / scale
            if not (0.0 <= cx <= float(img_w) and 0.0 <= cy <= float(img_h)):
                continue
            bw = math.exp(min(float(lw), 10.0)) * stride / scale
            bh = math.exp(min(float(lh), 10.0)) * stride / scale
            rel_w = bw / float(img_w)
            rel_h = bh / float(img_h)
            if not (0.003 <= rel_w <= 1.5 and 0.003 <= rel_h <= 1.5):
                continue
            x1 = max(0.0, min(float(img_w), cx - bw / 2.0))
            y1 = max(0.0, min(float(img_h), cy - bh / 2.0))
            x2 = max(0.0, min(float(img_w), cx + bw / 2.0))
            y2 = max(0.0, min(float(img_h), cy + bh / 2.0))
            if x2 - x1 < 2.0 or y2 - y1 < 2.0:
                continue
            boxes.append([x1, y1, x2, y2])
            scores.append(float(score[slot]))
            labels.append(1)

    if not boxes:
        return []
    boxes_np = np.asarray(boxes, dtype=np.float32)
    scores_np = np.asarray(scores, dtype=np.float32)
    keep = _nms_xyxy(boxes_np, scores_np, iou_thresh=iou_threshold, limit=max_det)
    out = [
        Detection(
            (float(boxes_np[i][0]), float(boxes_np[i][1]),
             float(boxes_np[i][2]), float(boxes_np[i][3])),
            float(scores_np[i]),
            labels[i],
        )
        for i in keep
    ]
    out.sort(key=lambda d: d.score, reverse=True)
    return out


class NullPlateDetector:
    """Zero-model fallback detector for manual plate box selection."""

    backend = "manual"

    def detect(self, rgb: np.ndarray, score_threshold: float = 0.0) -> list[Detection]:
        return []

    def detect_best(self, rgb: np.ndarray, score_threshold: float = 0.0) -> Detection | None:
        return None


class PlateDetector:
    """ONNX Runtime weight-plate detector supporting KineDet YOLOX and 3-output models."""

    def __init__(self, model_path: str, providers: list[str] | None = None, *,
                 plate_class_ids: tuple[int, ...] = KINEDET_PLATE_CLASS_IDS):
        if ort is None:
            raise RuntimeError("onnxruntime is required: pip install onnxruntime")
        if not os.path.exists(model_path):
            raise FileNotFoundError(model_path)
        so = ort.SessionOptions()
        so.log_severity_level = 3
        self.sess = ort.InferenceSession(
            model_path, so, providers=providers or ["CPUExecutionProvider"])
        self.input_name = self.sess.get_inputs()[0].name
        self.plate_class_ids = tuple(plate_class_ids)
        outputs = self.sess.get_outputs()
        out0_shape = outputs[0].shape if outputs else ()
        if len(outputs) == 1 and len(out0_shape) == 3 and out0_shape[-1] == 13:
            self.backend = "kinedet"
        elif len(outputs) >= 3 and (not out0_shape or out0_shape[-1] in (4, None) or isinstance(out0_shape[-1], str)):
            self.backend = "generic_3out"
        else:
            raise ValueError(
                f"Unsupported detector ONNX signature: outputs={[(o.name, o.shape) for o in outputs]}"
            )

    @staticmethod
    def preprocess(rgb: np.ndarray) -> np.ndarray:
        """Generic 3-output preprocessing: HxWx3 uint8 RGB -> 1x3xHxW float32 in [0, 1]."""
        x = rgb.astype(np.float32) / 255.0
        x = (x - MEAN) / STD
        x = np.transpose(x, (2, 0, 1))[None]
        return np.ascontiguousarray(x, dtype=np.float32)

    def detect(self, rgb: np.ndarray, score_threshold: float = 0.0) -> list[Detection]:
        if self.backend == "kinedet":
            h, w = rgb.shape[:2]
            tensor, scale = preprocess_kinedet(rgb)
            raw = self.sess.run(None, {self.input_name: tensor})[0]
            return decode_kinedet(
                raw, w, h, scale,
                score_threshold=score_threshold,
                class_ids=self.plate_class_ids,
            )

        raw_out = self.sess.run(None, {self.input_name: self.preprocess(rgb)})[:3]
        boxes = np.asarray(raw_out[0], dtype=np.float32)
        scores = np.asarray(raw_out[1], dtype=np.float32)
        labels = np.asarray(raw_out[2])
        if boxes.ndim == 3 and boxes.shape[0] == 1:
            boxes = boxes[0]
        if scores.ndim == 2 and scores.shape[0] == 1:
            scores = scores[0]
        if labels.ndim == 2 and labels.shape[0] == 1:
            labels = labels[0]
        if (boxes.ndim != 2 or boxes.shape[1] != 4
                or scores.ndim != 1 or labels.ndim != 1
                or not (len(boxes) == len(scores) == len(labels))):
            raise ValueError(
                f"Incompatible 3-output detector tensors: boxes={boxes.shape}, scores={scores.shape}, labels={labels.shape}"
            )
        out = []
        for b, s, l in zip(boxes, scores, labels):
            sf = float(s)
            if not math.isfinite(sf) or sf < score_threshold:
                continue
            coords = (float(b[0]), float(b[1]), float(b[2]), float(b[3]))
            if not all(math.isfinite(v) for v in coords) or coords[2] <= coords[0] or coords[3] <= coords[1]:
                continue
            out.append(Detection(coords, sf, int(l)))
        out.sort(key=lambda d: d.score, reverse=True)
        return out

    def detect_best(self, rgb: np.ndarray, score_threshold: float = 0.0) -> Detection | None:
        dets = self.detect(rgb, score_threshold)
        return dets[0] if dets else None
