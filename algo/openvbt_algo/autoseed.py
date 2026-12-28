"""
自动找片：在整段视频里挑一帧干净（不贴边）的杠铃片检测，当作跟踪的种子。

在导入预览阶段自动扫描推荐候选杠铃片，供用户确认或手动重新框选。

挑选规则：
  1. 每隔 `step` 帧跑一次检测
  2. 丢掉贴边的框（贴边意味着被画面裁切，框心会偏向画面内侧，标定会偏小）
  3. 丢掉长宽比离谱的框（0.6~1.6 之外，基本是检到了别的物体）
  4. 在剩下的候选里取**离视频中点最近**的那一帧

为什么取中点：跟踪是双向的，种子在中间时前后两趟都短，且不会有一头缺一大段。

性能：用 `grab()` 跳帧而不是 `set()` 定位。实测这段 720×1280 素材上
顺序读 1.7 ms/帧、逐帧 seek 70.3 ms/帧，差 42 倍。
"""
from __future__ import annotations

import cv2

Box = tuple[float, float, float, float]


def find_seed(video_path: str, detector, *,
              step: int = 10,
              score_threshold: float = 0.5,
              aspect_range: tuple[float, float] = (0.6, 1.6),
              border_tol: float = 1.0,
              min_span_fraction: float = .08,
              minimum_support: int = 3,
              band: tuple[float, float] = (0.2, 0.8)) -> dict | None:
    """扫描视频挑一帧干净的检测当种子。

    返回 {"frame", "box", "score", "width", "height", "frames", "candidates"}，
    一个候选都没有时返回 None。
    """
    from .calibration import touches_border

    if (step < 1 or minimum_support < 1 or not 0 <= score_threshold <= 1 or
            not 0 <= min_span_fraction <= 1 or not 0 <= band[0] < band[1] <= 1):
        raise ValueError('invalid automatic seed search parameters')
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise IOError(f"打不开视频: {video_path}")
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    if n <= 0 or w <= 0 or h <= 0:
        cap.release()
        return None

    mid = n / 2.0
    best = None            # (到中点的距离, 帧号, box, score)
    candidates = 0
    found = {}

    def scan(lo: int, hi: int) -> None:
        """在 [lo, hi) 里按 step 扫一遍；用 grab 跳帧，不解码不转换。"""
        nonlocal best, candidates
        cap.set(cv2.CAP_PROP_POS_FRAMES, lo)
        i = lo
        while i < hi:
            if not cap.grab():
                return
            if (i - lo) % step == 0:
                ok, frame = cap.retrieve()
                if not ok:
                    return
                # A high scoring clipped/invalid prediction must not hide a
                # usable lower ranked plate in the same frame.
                detections = detector.detect(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB),
                                             score_threshold)
                for det in detections:
                    x1, y1, x2, y2 = det.box
                    bw, bh = x2 - x1, y2 - y1
                    ok_aspect = (bw > 0 and bh > 0
                                 and aspect_range[0] < bw / bh < aspect_range[1])
                    # Too few pixels cannot distinguish a small false positive
                    # (e.g. a hand) from a plate reliably. This quality gate is
                    # ours; explicit confirmation can still select a small box.
                    large_enough = min(bw, bh) >= min(w, h) * min_span_fraction
                    if ok_aspect and large_enough and not touches_border(det.box, w, h, tol=border_tol):
                        candidates += 1
                        found[(i, tuple(det.box))] = (abs(i-mid), i, det.box, det.score)
                        dist = abs(i - mid)
                        if (best is None or dist < best[0]
                                or dist == best[0] and det.score > best[3]):
                            best = (dist, i, det.box, det.score)
            i += 1

    def supported_choice():
        supported = []
        for candidate in found.values():
            _, frame, box, _ = candidate
            x1,y1,x2,y2 = box
            size = max(x2-x1,y2-y1)
            support = {frame}
            for _, other_frame, other, _ in found.values():
                if abs(other_frame-frame) > 3*step: continue
                ox1,oy1,ox2,oy2 = other
                if (max(abs((ox1+ox2-x1-x2)/2), abs((oy1+oy2-y1-y2)/2)) <= size
                        and .65 <= (ox2-ox1)/(x2-x1) <= 1.5
                        and .65 <= (oy2-oy1)/(y2-y1) <= 1.5):
                    support.add(other_frame)
            if len(support) >= minimum_support: supported.append(candidate)
        return min(supported, key=lambda v: (v[0], -v[3])) if supported else None

    # 先在中间段扫（种子本来就该在中点附近，跟踪是双向的），找不到再扫全片。
    # 中间段只是一半的帧数，省掉大约一半的检测开销。
    try:
        scan(max(0, int(n * band[0])), min(n, int(n * band[1])))
        best = supported_choice()
        if best is None:
            scan(0, n)
            best = supported_choice()
    finally:
        cap.release()

    if best is None:
        return None
    return {
        "frame": best[1],
        "box": best[2],
        "score": best[3],
        "width": w,
        "height": h,
        "frames": n,
        "candidates": candidates,
        "selection": "automatic_unconfirmed",
        "min_span_fraction": min_span_fraction,
        "minimum_support": minimum_support,
    }
