"""Independent desktop reference for OpenCV contrib's MOSSE algorithm.

Based on the public Apache-2.0 OpenCV 4.11 implementation:
https://github.com/opencv/opencv_contrib/blob/4.11.0/modules/tracking/src/mosseTracker.cpp

This deliberately differs from our recovery-oriented ``mosse.MosseTracker``.
Its whole-response PSR (5.7) must not be compared to that tracker's masked PSR.
Colour updates crop *before* converting to gray, as the reference does.
Pure Python / NumPy implementation adapted from the public OpenCV tracking algorithm.
The Android cv2 adapter delegates these same operations to public OpenCV JNI.
"""
from __future__ import annotations

import math

import cv2
import numpy as np


def fallback_box(box):
    """Inset MOSSE retry rectangle: trim 18% margin from each side on failure.

    The full confirmed box, not this inner texture region, remains the scale
    reference. Input/output use x1,y1,x2,y2 and retain subpixel coordinates.
    """
    x1, y1, x2, y2 = map(float, box)
    if not np.isfinite((x1, y1, x2, y2)).all() or x2 <= x1 or y2 <= y1:
        raise ValueError("invalid tracking rectangle")
    dx, dy = .18 * (x2 - x1), .18 * (y2 - y1)
    return x1 + dx, y1 + dy, x2 - dx, y2 - dy


class OpenCvMosseTracker:
    """Public MOSSE semantics, retaining integer response-peak displacements.

    Images are uint8 gray or **BGR**, unlike the RGB detector API. Failed
    updates keep both location and filter state unchanged. This is a MOSSE
    reference, kept separate from the hybrid KLT/MOSSE tracking controller.
    """

    def __init__(self):
        self.pos = None
        self.psr = 0.0
        self.failed = False

    def _preprocess(self, patch):
        patch = cv2.log(patch.astype(np.float32) + 1.)
        mean, std = cv2.meanStdDev(patch)
        patch = cv2.subtract(patch, float(mean[0, 0]))
        patch = cv2.divide(patch, float(std[0, 0]) + 1e-5)
        return cv2.multiply(patch, self.hann)

    def _update_filter(self):
        ar, ai = cv2.split(self.A)
        br, bi = cv2.split(self.B)
        denominator = cv2.add(cv2.multiply(br, br), cv2.multiply(bi, bi))
        real = cv2.divide(cv2.add(cv2.multiply(ar, br), cv2.multiply(ai, bi)), denominator)
        # Preserve the public source's expression, including its conjugated
        # imaginary channel. B is an autocorrelation spectrum (imaginary=0).
        imag = cv2.divide(cv2.add(cv2.multiply(ai, br), cv2.multiply(ar, bi)),
                          denominator, scale=-1.)
        self.H = cv2.merge([real, imag])

    @staticmethod
    def _warp(patch):
        # cv::RNG is reset for each of the eight training warps in the source.
        state = 8031965

        def next_int():
            nonlocal state
            state = ((state & 0xffffffff) * 4164903690 + (state >> 32)) & 0xffffffffffffffff
            return state & 0xffffffff

        def uniform():
            high = next_int()
            return ((high << 32) | next_int()) * 5.421010862427522e-20 * .2 - .1

        angle = uniform()
        c, s = math.cos(angle), math.sin(angle)
        matrix = np.array([[c + uniform(), -s + uniform(), 0],
                           [s + uniform(), c + uniform(), 0]], np.float32)
        center = np.array([patch.shape[1] // 2, patch.shape[0] // 2], np.float32)
        matrix[:, 2] = center - matrix[:, :2] @ center
        # The reference passes BORDER_REFLECT (=2) as the interpolation flags
        # argument, rather than as borderMode. Preserve that observable choice.
        return cv2.warpAffine(patch, matrix, (patch.shape[1], patch.shape[0]), flags=2)

    def init(self, image, box):
        x1, y1, x2, y2 = map(float, box)
        if not np.isfinite(box).all() or min(x2 - x1, y2 - y1) < 2:
            raise ValueError("tracking rectangle must be finite and at least 2px")
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
        w = cv2.getOptimalDFTSize(int(x2 - x1))
        h = cv2.getOptimalDFTSize(int(y2 - y1))
        x = math.floor((2 * x1 + x2 - x1 - w) / 2)
        y = math.floor((2 * y1 + y2 - y1 - h) / 2)
        self.pos = np.array([x + w // 2, y + h // 2], np.float64)
        self.size = w, h
        self.hann = cv2.createHanningWindow(self.size, cv2.CV_32F)
        goal = np.zeros((h, w), np.float32)
        goal[h // 2, w // 2] = 1.
        goal = cv2.GaussianBlur(goal, (0, 0), 2.)
        goal = cv2.divide(goal, float(goal.max()))
        self.G = cv2.dft(goal, flags=cv2.DFT_COMPLEX_OUTPUT)
        patch = cv2.getRectSubPix(gray, self.size, tuple(self.pos))
        self.A, self.B = np.zeros_like(self.G), np.zeros_like(self.G)
        for _ in range(8):
            spectrum = cv2.dft(self._preprocess(self._warp(patch)), flags=cv2.DFT_COMPLEX_OUTPUT)
            self.A = cv2.add(self.A, cv2.mulSpectrums(self.G, spectrum, 0, conjB=True))
            self.B = cv2.add(self.B, cv2.mulSpectrums(spectrum, spectrum, 0, conjB=True))
        self._update_filter()
        self.failed = False
        return True

    def _spectrum_at(self, image, center):
        patch = cv2.getRectSubPix(image, self.size, tuple(center))
        if patch.ndim == 3:
            patch = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)
        return cv2.dft(self._preprocess(patch), flags=cv2.DFT_COMPLEX_OUTPUT)

    def update(self, image):
        if self.pos is None:
            raise RuntimeError("tracker is not initialized")
        spectrum = self._spectrum_at(image, self.pos)
        response = cv2.idft(cv2.mulSpectrums(spectrum, self.H, 0, conjB=True),
                            flags=cv2.DFT_SCALE | cv2.DFT_REAL_OUTPUT)
        _, peak, _, loc = cv2.minMaxLoc(response)
        mean, std = cv2.meanStdDev(response)
        self.psr = (peak - float(mean[0, 0])) / (float(std[0, 0]) + 1e-5)
        # Degenerate black/constant input can produce non-finite spectra. The
        # original's NaN < threshold comparison incorrectly accepts that case.
        self.failed = not np.isfinite(response).all() or not math.isfinite(self.psr) or self.psr < 5.7
        if self.failed:
            return self.box, False
        center = self.pos + (loc[0] - self.size[0] // 2, loc[1] - self.size[1] // 2)
        spectrum = self._spectrum_at(image, center)
        self.A = cv2.add(cv2.multiply(self.A, .8),
                        cv2.multiply(cv2.mulSpectrums(self.G, spectrum, 0, conjB=True), .2))
        self.B = cv2.add(cv2.multiply(self.B, .8),
                        cv2.multiply(cv2.mulSpectrums(spectrum, spectrum, 0, conjB=True), .2))
        self._update_filter()
        self.pos = center
        return self.box, True

    @property
    def center(self):
        return None if self.pos is None else tuple(self.pos)

    @property
    def box(self):
        if self.pos is None:
            return None
        w, h = self.size
        x, y = self.pos
        return x - w / 2, y - h / 2, x + w / 2, y + h / 2
