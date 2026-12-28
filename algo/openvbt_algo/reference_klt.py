"""FAST/LK/partial-affine controller recovered from the original tracker.

This is separate from fastklt.py's median-translation approximation. Original
parameters: 5 rows x 4 columns, 100 FAST-9/16 points, threshold 11, LK 11x11,
60% surviving points, RANSAC partial affine at 0.9px, and 36% inset re-detection.
Public OpenCV builds can differ at float32 rounding and tied FAST responses;
do not describe the successful KLT branch as bit-identical across platforms.
"""
from __future__ import annotations

import cv2
import numpy as np


class ReferenceKltTracker:
    def __init__(self):
        self.box = None
        self.points = None
        self.reason = None

    @staticmethod
    def _gray(image):
        return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image

    @staticmethod
    def _detect(gray, rect):
        x, y, w, h = map(int, rect)
        height, width = gray.shape
        if min(x, y, w, h) < 0 or x + w > width or y + h > height or min(w, h) < 4:
            return np.empty((0, 1, 2), np.float32)
        roi, out = gray[y:y + h, x:x + w], []
        fast = cv2.FastFeatureDetector_create(11, True)
        for row in range(5):
            y0, y1 = row * h // 5, (row + 1) * h // 5
            for column in range(4):
                x0, x1 = column * w // 4, (column + 1) * w // 4
                points = sorted(fast.detect(roi[y0:y1, x0:x1]), key=lambda p: -p.response)[:5]
                out.extend((p.pt[0] + x0 + x, p.pt[1] + y0 + y) for p in points)
        return np.asarray(out, np.float32).reshape(-1, 1, 2)

    def init(self, image, box):
        x1, y1, x2, y2 = (int(round(v)) for v in box)
        if min(x2 - x1, y2 - y1) < 4:
            raise ValueError('KLT rectangle must be at least 4px')
        self.prev = self._gray(image)
        self.points = self._detect(self.prev, (x1, y1, x2 - x1, y2 - y1))
        self.corners = np.float32([[x1, y1], [x2, y1], [x2, y2], [x1, y2]]).reshape(-1, 1, 2)
        self.box = tuple(map(float, (x1, y1, x2, y2)))
        self.reason = None
        return len(self.points) >= 20

    def update(self, image):
        if self.points is None or len(self.points) < 20:
            self.reason = 'insufficient_FAST_points'
            return self.box, False
        gray = self._gray(image)
        current, status, _ = cv2.calcOpticalFlowPyrLK(
            self.prev, gray, self.points, self.points.copy(), winSize=(11, 11),
            maxLevel=3, criteria=(3, 30, .01))
        keep = status[:, 0].astype(bool) & np.isfinite(current[:, 0, :]).all(axis=1) & (current[:, 0, :] >= 0).all(axis=1)
        before, current = self.points[keep], current[keep]
        if np.float32(len(current)) / np.float32(len(self.points)) < .6:
            self.reason = 'LK_survival_below_60_percent'
            return self.box, False
        transform, _ = cv2.estimateAffinePartial2D(
            before, current, method=cv2.RANSAC,
            ransacReprojThreshold=float(np.float32(.9)), maxIters=2000,
            confidence=.99, refineIters=10)
        if transform is None or not np.isfinite(transform).all():
            self.reason = 'partial_affine_failed'
            return self.box, False
        corners = cv2.transform(self.corners, transform)
        lo, hi = corners[:, 0, :].min(axis=0), corners[:, 0, :].max(axis=0)
        x, y = map(float, lo)
        w, h = map(float, hi - lo)
        rx, ry, rw, rh = (int(round(v)) for v in (x, y, w, h))
        dx, dy = (int(np.float32(v) * np.float32(.36)) for v in (rw, rh))
        sx, sy, sw, sh = rx + dx // 2, ry + dy // 2, rw - dx, rh - dy
        height, width = gray.shape
        ix, iy = max(0, sx), max(0, sy)
        iw, ih = min(width, sx + sw) - ix, min(height, sy + sh) - iy
        if min(sw, sh, iw, ih) <= 0 or iw * ih / (sw * sh) < .5:
            self.reason = 'tracking_rectangle_outside_image'
            return self.box, False
        self.points = self._detect(gray, (ix, iy, iw, ih))
        self.prev, self.corners = gray, corners
        self.box = (x, y, x + w, y + h)
        self.reason = None
        return self.box, True

    @property
    def center(self):
        if self.box is None:
            return None
        x1, y1, x2, y2 = self.box
        return (x1 + x2) / 2, (y1 + y2) / 2
