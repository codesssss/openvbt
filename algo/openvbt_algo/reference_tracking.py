"""Whole-pass KLT -> MOSSE retry, with explicit failed-frame observations.

The original initial-frame path is forward only. A later automatic seed also
gets a backward pass, an application extension; the seed and both directions
are recorded. A failed KLT prefix is discarded, never spliced into MOSSE data.
"""
from __future__ import annotations

import cv2
import numpy as np

from .opencv_mosse import OpenCvMosseTracker, fallback_box
from .reference_klt import ReferenceKltTracker


def _jiggle(previous, current, box):
    """Original first-update-only retry order; no later target re-detection."""
    offsets = (0, 1, -1, 2, -2, 3, -3, 4, -4, 5, -5)
    attempts = 0
    for dx in offsets:
        for dy in offsets[1:]:
            attempts += 1
            shifted = tuple(v + (dx if i % 2 == 0 else dy) for i, v in enumerate(box))
            trial = OpenCvMosseTracker()
            trial.init(previous, shifted)
            _, valid = trial.update(current)
            if valid:
                return trial, dict(attempts=attempts, recovered=True, offset=[dx, dy])
    return None, dict(attempts=attempts, recovered=False)


def track_direction(frame_factory, seed_image, seed_box, seed_frame, *, progress=None):
    """frame_factory is replayable and yields (physical frame index, BGR)."""
    x1, y1, x2, y2 = seed_box
    seed_center = (int(x1) + int(x2 - x1) // 2, int(y1) + int(y2 - y1) // 2)
    points = {seed_frame: seed_center}
    klt, failure = ReferenceKltTracker(), None
    initialized = klt.init(seed_image, seed_box)
    frames = frame_factory()
    try:
        for index, image in frames:
            _, valid = klt.update(image)
            if not valid:
                failure = dict(frame=index, reason=klt.reason)
                break
            points[index] = klt.center
            if progress:
                progress(index)
    finally:
        frames.close()
    if failure is None and initialized is False and len(points) == 1:
        failure = dict(frame=seed_frame, reason='insufficient_FAST_points')
    if failure is None:
        return points, [], dict(method='FAST_LK_partial_affine', retried=False)

    # The full confirmation rectangle calibrates the image; only its inner
    # texture region trains MOSSE. No KLT position/filter state is transferred.
    mosse = OpenCvMosseTracker()
    inner = fallback_box(seed_box)
    mosse.init(seed_image, inner)
    _, valid = mosse.update(seed_image)
    seed_point = mosse.center if valid else seed_center
    jiggle = None
    if not valid:
        replacement, jiggle = _jiggle(seed_image, seed_image, mosse.box)
        if replacement is not None:
            mosse = replacement
    # The original caller retains the first update's failed observation even
    # when jiggle successfully replaces the tracker for subsequent frames.
    points = {seed_frame: seed_point}
    failures = [] if valid else [seed_frame]
    frames = frame_factory()
    try:
        for index, image in frames:
            _, valid = mosse.update(image)
            # Retain the frozen observation for diagnosis, but separately mark
            # invalid frames so the metric adapter can split the track.
            points[index] = mosse.center
            if not valid:
                failures.append(index)
            if progress:
                progress(index)
    finally:
        frames.close()
    return points, failures, dict(method='public_opencv_mosse', retried=True,
                                 klt_failure=failure,
                                 first_update_jiggle=jiggle,
                                 recovery='freeze_filter_and_position_until_valid_response')


def track_video(video, seed_box, seed_frame=0, *, progress=None):
    from .reference_video import iter_reference_frames
    cap = cv2.VideoCapture(str(video))
    try:
        if not cap.isOpened():
            raise ValueError('cannot open video')
        width, height = int(cap.get(3)), int(cap.get(4))
        count, fps = int(cap.get(7)), float(cap.get(5))
    finally:
        cap.release()
    if not 0 <= seed_frame < count or fps <= 0:
        raise ValueError('invalid seed frame or video metadata')
    if len(seed_box) != 4 or not np.isfinite(seed_box).all():
        raise ValueError('invalid seed rectangle')
    x1, y1, x2, y2 = seed_box
    if min(x1, y1) < 0 or x2 > width or y2 > height or min(x2 - x1, y2 - y1) < 4:
        raise ValueError('seed rectangle must lie inside the video')

    def forward():
        frames = iter_reference_frames(video, width, height)
        try:
            for index, image in enumerate(frames):
                if index > seed_frame:
                    yield index, image
        finally:
            frames.close()

    def backward():
        end = seed_frame
        while end > 0:
            start, buffer = max(0, end - 32), []
            frames = iter_reference_frames(video, width, height)
            try:
                for index, image in enumerate(frames):
                    if index >= end:
                        break
                    if index >= start:
                        buffer.append((index, image))
            finally:
                frames.close()
            if len(buffer) != end - start:
                raise ValueError('video ended during backward tracking')
            yield from reversed(buffer)
            end = start

    frames = iter_reference_frames(video, width, height)
    seed = None
    try:
        for index, image in enumerate(frames):
            if index == seed_frame:
                seed = image
                break
    finally:
        frames.close()
    if seed is None:
        raise ValueError('cannot decode seed frame')
    points, failed, fw = track_direction(forward, seed, seed_box, seed_frame, progress=progress)
    quality = dict(forward=fw, seed_frame=seed_frame,
                   colour_compatibility='I420_bytes_interpreted_as_YV12_for_tracking_only')
    if seed_frame:
        reverse, bad, bw = track_direction(backward, seed, seed_box, seed_frame, progress=progress)
        if fw['retried'] != bw['retried']:
            # Avoid joining two tracker conventions with a one-pixel seed jump.
            delta = np.asarray(points[seed_frame]) - np.asarray(reverse[seed_frame])
            reverse = {i: tuple(np.asarray(p) + delta) for i, p in reverse.items()}
        points.update({i: p for i, p in reverse.items() if i < seed_frame})
        failed += bad
        quality['backward'] = bw
    failed = sorted(set(failed) | (set(range(count)) - set(points)))
    valid_count = len(set(points) - set(failed))
    quality.update(total_frames=count, valid_frames=valid_count,
                   failed_frames=failed,
                   coverage=valid_count / max(1, count),
                   physical_frame_indices=True,
                   original_mosse_sample_offset=1 if fw['retried'] and seed_frame == 0 else 0)
    return points, quality, (width, height, fps)
