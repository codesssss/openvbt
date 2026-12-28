"""Reference-frame re-detection and constant center alignment for clipped seed boxes.

When a user-confirmed seed box touches a frame border, this helper extracts a
clean interior reference frame for re-calibration and aligns track centers.
"""
from __future__ import annotations

import cv2

from .calibration import (align_reference_track, box_calibration, scale_prediction_box,
                          select_reference_box, select_reference_frame, touches_border)


def reference_image(video, frame, fps):
    time_ms = int(frame / fps * 1000)
    if hasattr(cv2, 'referenceImage'):
        return cv2.referenceImage(str(video), time_ms), 'android_public_thumbnail_JPEG80'
    cap = cv2.VideoCapture(str(video))
    try:
        cap.set(cv2.CAP_PROP_POS_FRAMES, frame)
        ok, image = cap.read()
        if not ok:
            raise ValueError('无法提取标定参考帧，请换一段杠铃片完整入画的视频')
    finally:
        cap.release()
    height, width = image.shape[:2]
    factor = 1920. / max(width, height)
    image = cv2.resize(image, (int(width * factor + .5), int(height * factor + .5)))
    ok, encoded = cv2.imencode('.jpg', image, [cv2.IMWRITE_JPEG_QUALITY, 80])
    if not ok:
        raise ValueError('无法生成标定参考图')
    return cv2.cvtColor(cv2.imdecode(encoded, cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB), 'desktop_approximate_thumbnail_JPEG80'


def calibrate_track(video, detector, points, seed_box, seed_frame, width, height, fps,
                    *, native_sample_offset=0):
    calibration = box_calibration(seed_box, 'selected_seed_box', seed_frame)
    if not touches_border(seed_box, width, height):
        return points, calibration, dict(offset_px=[0., 0.], image_source='confirmation_frame')
    samples = [(i + native_sample_offset, *p) for i, p in sorted(points.items())]
    if native_sample_offset:
        x1, y1, x2, y2 = seed_box
        samples.insert(0, (0, int(x1) + int(x2-x1)//2, int(y1) + int(y2-y1)//2))
    frame = select_reference_frame(samples, width, height)
    image, source = reference_image(video, frame, fps)
    ih, iw = image.shape[:2]
    boxes = [scale_prediction_box(d.box, iw, ih, width, height)
             for d in detector.detect(image, .5)]
    center = next((p[1:] for p in samples if p[0] == frame), None)
    selected = select_reference_box(boxes, center)
    if selected is None:
        raise ValueError('标定参考帧未检出对应杠铃片；请让杠铃片完整入画后重试')
    samples, offset = align_reference_track(samples, frame, selected)
    aligned = {i-native_sample_offset: (x, y) for i, x, y in samples
               if i-native_sample_offset in points}
    calibration = box_calibration(selected, 'detected_reference_box', frame-native_sample_offset)
    return aligned, calibration, dict(offset_px=list(offset), image_source=source,
                                      reference_sample=frame, time_ms=int(frame / fps * 1000),
                                      same_public_image_api=source.startswith('android_'))
