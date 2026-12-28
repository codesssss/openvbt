"""Reference-frame selection recovered from App ARM64, plus explicit fallbacks.

App 0x6c072c selects a tracking point near the image's vertical middle;
0xb22098..0xb22658 re-detects when the original prediction touched a border;
0x6bf6ac..0x6bf720 uses separate box width/height denominators.
Detection and tracking differences can still change which box is selected.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from statistics import median

from .exact import _positive

Box = tuple[float, float, float, float]


@dataclass
class Calibration:
    horizontal_diameter_px: float
    vertical_diameter_px: float
    source: str
    reference_frame: int | None = None
    reference_box: Box | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def touches_border(box: Box, width: float, height: float, tol: float = 1.) -> bool:
    _positive(width, "frame_width")
    _positive(height, "frame_height")
    x1, y1, x2, y2 = box
    if (not all(math.isfinite(x) for x in (*box, tol))
            or tol < 0 or x2 <= x1 or y2 <= y1):
        raise ValueError("invalid box or border tolerance")
    return x1 <= tol or y1 <= tol or x2 >= width - tol or y2 >= height - tol


def select_reference_frame(positions: list[tuple[int, float, float]],
                            width: float, height: float) -> int | None:
    """Select first closest y to H/2; if distant, prefer central-band x.

    Exact selection rule from 0x6c072c, given the same tracking points:
    return closest-y frame if distance < 0.2*(H/2). Otherwise among points
    within 0.1*(H/2) vertically, select the first closest x to W/2. If that
    band is empty, retain the original closest-y frame.
    """
    _positive(width, "frame_width")
    _positive(height, "frame_height")
    if not positions:
        return None
    if any(not all(math.isfinite(x) for x in p) for p in positions):
        raise ValueError("positions must be finite")
    cx, cy = width / 2., height / 2.
    closest = min(positions, key=lambda p: abs(p[2] - cy))
    if abs(closest[2] - cy) < cy * .2:
        return closest[0]
    band = [p for p in positions if abs(p[2] - cy) <= cy * .1]
    return min(band, key=lambda p: abs(p[1] - cx))[0] if band else closest[0]


def box_calibration(box: Box, source: str, frame: int | None = None) -> Calibration:
    """Quantize corners as the App's integer box representation, then differ."""
    if not all(math.isfinite(x) for x in box):
        raise ValueError("box coordinates must be finite")
    x1, y1, x2, y2 = (int(x) for x in box)
    _positive(x2 - x1, "reference_box_width")
    _positive(y2 - y1, "reference_box_height")
    return Calibration(float(x2 - x1), float(y2 - y1), source, frame,
                       (x1, y1, x2, y2))


def scale_prediction_box(box: Box, image_width: float, image_height: float,
                         video_width: float, video_height: float) -> Box:
    """App 0x6bfefc + 0x6c0ee4: truncate JPEG corners, scale, then round.

    Dart round uses ties away from zero, unlike Python's built-in round.
    Quantizing only after scaling can change the diameter by one pixel.
    """
    for name, value in (("image_width", image_width), ("image_height", image_height),
                        ("video_width", video_width), ("video_height", video_height)):
        _positive(value, name)
    if not all(math.isfinite(x) for x in box):
        raise ValueError("prediction coordinates must be finite")
    def scaled(value: float, ratio: float) -> int:
        value = int(value) * ratio
        return math.floor(value + .5) if value >= 0 else math.ceil(value - .5)
    return tuple(scaled(v, video_width / image_width if i % 2 == 0
                        else video_height / image_height) for i, v in enumerate(box))


def align_reference_track(positions: list[tuple[int, float, float]], frame: int,
                          box: Box) -> tuple[list[tuple[int, float, float]], tuple[float, float]]:
    """App 0xb22478..0xb2263c: apply one reference-center offset to all points.

    The native tracker already follows clipped plates. Applying per-frame
    visible-edge/radius recovery to this track would modify the App result.
    """
    ref = next((p for p in positions if p[0] == frame), None)
    if ref is None:
        raise ValueError("reference frame is absent from the track")
    if not all(math.isfinite(x) for x in (*box, *ref[1:])) or box[2] <= box[0] or box[3] <= box[1]:
        raise ValueError("invalid reference box or tracking point")
    dx, dy = (box[0] + box[2]) / 2. - ref[1], (box[1] + box[3]) / 2. - ref[2]
    return [(i, x + dx, y + dy) for i, x, y in positions], (dx, dy)


def select_reference_box(boxes: list[Box], center: tuple[float, float]) -> Box | None:
    """Use the nearest prediction only if it contains the tracked point.

    App helper 0x6bfbc4 searches all predictions, independently of score rank.
    The caller applies its detector score threshold before calling this.
    """
    if not all(math.isfinite(x) for x in center):
        raise ValueError("tracked center must be finite")
    if not boxes:
        return None
    for b in boxes:
        if not all(math.isfinite(x) for x in b) or b[2] <= b[0] or b[3] <= b[1]:
            raise ValueError("invalid reference prediction box")
    x, y = center
    box = min(boxes, key=lambda b: math.hypot((b[0] + b[2]) / 2. - x,
                                             (b[1] + b[3]) / 2. - y))
    return box if box[0] <= x <= box[2] and box[1] <= y <= box[3] else None


def automatic_calibration(boxes: dict[int, Box],
                          positions: list[tuple[int, float, float]],
                          width: float, height: float, *,
                          initial_frame: int | None = None,
                          initial_box: Box | None = None,
                          fallback_source: str = "estimated_detection_median") -> Calibration:
    """Use the original full box or a later reference detection if clipped.

    boxes must be DETECTIONS of the same plate, not tracker-sized rectangles.
    This applies the recovered selection rule; it is not proof that the
    desktop detector returns identical Android boxes. All-clipped/missing
    reference cases fall back to explicit estimates, never a magic diameter.
    """
    if not boxes and initial_box is None:
        raise ValueError("automatic calibration needs at least one detection")
    if initial_box is None:
        initial_frame = min(boxes) if initial_frame is None else initial_frame
        initial_box = boxes[initial_frame]
    if not touches_border(initial_box, width, height):
        return box_calibration(initial_box, "detected_initial_box", initial_frame)
    index = select_reference_frame(positions, width, height)
    candidate = boxes.get(index)
    if candidate is not None and not touches_border(candidate, width, height):
        return box_calibration(candidate, "detected_reference_box", index)
    # A usable visible frame is preferable to treating a clipped span as
    # a physical diameter. This fallback is ours, not a claimed App rule.
    visible = {i: b for i, b in boxes.items() if not touches_border(b, width, height)}
    if visible:
        i = min(visible, key=lambda i: abs(i - index)) if index is not None else min(visible)
        return box_calibration(visible[i], "estimated_visible_box_fallback", i)
    spans = list(boxes.values()) or [initial_box]
    h = float(median(b[2] - b[0] for b in spans))
    v = float(median(b[3] - b[1] for b in spans))
    _positive(h, "estimated_width")
    _positive(v, "estimated_height")
    return Calibration(h, v, fallback_source)
