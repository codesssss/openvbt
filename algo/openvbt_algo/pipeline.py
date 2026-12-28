"""视频 → 指标 的完整管线。"""
from __future__ import annotations

import json
from dataclasses import dataclass, replace
from typing import Callable, Iterable, Iterator

import numpy as np

from .analysis import (FrameSample, SetAnalysis, analyze, build_track, calibrate,
                       smooth, median_filter, DEFAULT_PLATE_DIAMETER_M)
from .model import PlateDetector
from .calibration import (Calibration, automatic_calibration, box_calibration,
                          select_reference_box, select_reference_frame, touches_border)
from .exact import recover_center_y


@dataclass
class PipelineConfig:
    plate_diameter_m: float = DEFAULT_PLATE_DIAMETER_M
    score_threshold: float = 0.30      # 低于这个分数当帧无检测
    smooth_window: int = 1           # Extra position filtering changes App metrics
    velocity_window: int = 3          # Six frame-displacement velocity average
    aspect_ratio: float = 1.0
    max_frames: int | None = None
    effective_diameter_px: float | None = None
    phase_order: str = "auto"
    median_window: int = 1
    recover_clipped_centers: bool = True
    progress: Callable[[str, float], None] | None = None


def _analyze_raw(raw: list, height: float, fps: float,
                 cfg: PipelineConfig, estimate_source: str, *, width: float = 0,
                 boxes: dict | None = None,
                 calibration: Calibration | None = None) -> SetAnalysis:
    if not raw:
        return SetAnalysis(fps=fps, plate_diameter_m=cfg.plate_diameter_m,
                           meters_per_pixel_h=0.0, meters_per_pixel_v=0.0,
                           calibration_source="unavailable")
    if cfg.effective_diameter_px is not None:
        plate_px = cfg.effective_diameter_px
        calibration = Calibration(plate_px, plate_px, "provided_effective_diameter")
    elif calibration is None and boxes:
        calibration = automatic_calibration(
            boxes, [(r[0], *r[2]) for r in raw], width, height,
            fallback_source=estimate_source)
    elif calibration is None:
        plate_px = float(np.median([r[4] for r in raw]))
        calibration = Calibration(plate_px, plate_px, estimate_source)
    mpp_h, _ = calibrate(calibration.horizontal_diameter_px,
                          cfg.plate_diameter_m, cfg.aspect_ratio)
    _, mpp_v = calibrate(calibration.vertical_diameter_px,
                          cfg.plate_diameter_m, cfg.aspect_ratio)
    corrected, unresolved = 0, 0
    if cfg.recover_clipped_centers and boxes:
        recovered = []
        for i, t, (x, y), score, diameter in raw:
            box = boxes.get(i)
            if box is not None:
                try:
                    new_y = recover_center_y(box[1], box[3],
                                             calibration.vertical_diameter_px, height)
                except ValueError:
                    unresolved += 1
                else:
                    corrected += new_y != y
                    y = new_y
            recovered.append((i, t, (x, y), score, diameter))
        raw = recovered
    track = build_track(raw, mpp_h, mpp_v, height)
    # Apply optional filters within contiguous runs so missing frames do not
    # become adjacent samples during position filtering either.
    runs: list[list[FrameSample]] = []
    for sample in track:
        if not runs or sample.index != runs[-1][-1].index + 1:
            runs.append([])
        runs[-1].append(sample)
    track = [s for run in runs
             for s in smooth(median_filter(run, cfg.median_window), cfg.smooth_window)]
    result = analyze(track, fps, cfg.plate_diameter_m, mpp_h, mpp_v,
                     cfg.velocity_window, phase_order=cfg.phase_order)
    result.calibration_source = calibration.source
    result.calibration_details = calibration.to_dict()
    result.center_recovery = dict(enabled=cfg.recover_clipped_centers,
                                  corrected_frames=corrected,
                                  unresolved_frames=unresolved,
                                  method="visible_edge_plus_known_radius")
    return result


def iter_video_frames(path: str, fps_out: float | None = None) -> tuple[Iterator[np.ndarray], float]:
    """
    读视频帧。优先用 OpenCV；没有就退到 imageio。
    返回 (帧迭代器, 实际 fps)
    """
    try:
        import cv2  # type: ignore
        cap = cv2.VideoCapture(path)
        if not cap.isOpened():
            raise IOError(f"打不开视频: {path}")
        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0

        def gen() -> Iterator[np.ndarray]:
            while True:
                ok, frame = cap.read()
                if not ok:
                    break
                yield cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            cap.release()
        return gen(), fps
    except ImportError:
        pass

    import imageio.v3 as iio  # type: ignore
    meta = iio.immeta(path, plugin="pyav")
    fps = float(meta.get("fps", 30.0))

    def gen2() -> Iterator[np.ndarray]:
        for frame in iio.imiter(path, plugin="pyav"):
            yield frame
    return gen2(), fps


def analyze_video(video_path: str, detector: PlateDetector,
                  cfg: PipelineConfig | None = None) -> SetAnalysis:
    cfg = cfg or PipelineConfig()
    frames, fps = iter_video_frames(video_path)
    return analyze_frames(frames, fps, detector, cfg)


def analyze_frames(frames: Iterable[np.ndarray], fps: float, detector: PlateDetector,
                   cfg: PipelineConfig | None = None) -> SetAnalysis:
    """核心：逐帧检测 → 标定 → 跟踪 → 分段 → 指标"""
    cfg = cfg or PipelineConfig()

    raw = []          # (idx, t, (cx, cy), score, plate_px)
    boxes = {}
    h, w = 0, 0
    for idx, frame in enumerate(frames):
        if cfg.max_frames is not None and idx >= cfg.max_frames:
            break
        h, w = frame.shape[:2]
        det = detector.detect_best(frame, cfg.score_threshold)
        if det is None:
            continue
        cx, cy = det.center
        boxes[idx] = det.box
        raw.append((idx, idx / fps, (cx, cy), det.score, det.diameter_px))

    result = _analyze_raw(raw, float(h), fps, cfg, "estimated_detection_median",
                          width=float(w), boxes=boxes)
    result.tracking_method = "per_frame_detection"
    return result


def save_json(result: SetAnalysis, path: str) -> None:
    with open(path, "w", encoding="utf-8") as stream:
        json.dump(result.to_dict(), stream, ensure_ascii=False, indent=2)


def _seq_frames(cap, start: int, stop: int):
    """从 start 顺序读到 stop（不含），只定位一次。

    实测这段 720×1280 素材：顺序读 1.7 ms/帧，逐帧 `cap.set()` 定位 70.3 ms/帧，
    差 42 倍。整个 pipeline 以前就是逐帧定位，深蹲 555 帧要跑 90 秒。
    """
    import cv2

    if start >= stop:
        return
    cap.set(cv2.CAP_PROP_POS_FRAMES, start)
    for i in range(start, stop):
        ok, frame = cap.read()
        if not ok:
            return
        yield i, cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)


def analyze_video_tracked(video_path: str, detector: PlateDetector,
                          seed_frame: int, seed_box: tuple[float, float, float, float],
                          cfg: PipelineConfig | None = None,
                          tracker: str = "hybrid") -> SetAnalysis:
    """
    先确认一次杠铃片，然后逐帧跟踪。

    seed_frame / seed_box 相当于用户点选并微调后的结果
    先由用户或自动找片确认一次种子杠铃片框，再做双向连续跟踪。
    不想手动点就用 `analyze_video_auto()`，它会自动找那一帧。

    跟踪是**双向**的：从种子帧往后、也往前。因为用户通常在动作中间或开头确认，
    只往后跟会丢掉前面的向心段（实测样片会丢 0.6 m 的上升行程）。

    tracker 选哪个跟踪器：
      "hybrid"（默认）: `hybrid.HybridTracker`，KLT 主跟 + 外观漂移时切 MOSSE，
                        双向 KLT + MOSSE 跟踪管线，**逐帧跟踪阶段不使用检测器反复覆盖**，
                        因为它自己已经有 KLT/MOSSE 双引擎和 NCC 仲裁。
      "plate"          : 旧的 `tracker.PlateTracker`（模板 + 检测器校正），
                        会自己漂，留着做对照和回归。

    检测器仍然用于「参考帧重检测」——那是标定来源，和跟踪是两件事。
    """
    import cv2

    cfg = cfg or PipelineConfig()
    if tracker == "reference":
        from .reference_tracking import track_video
        from .reference_calibration import calibrate_track
        def report_reference(index):
            if cfg.progress and index % 15 == 0:
                cfg.progress('正在跟踪（KLT 失败时整段重跑 MOSSE）', .55)
        points, quality, (w, h, fps) = track_video(video_path, seed_box, seed_frame, progress=report_reference)
        failed = set(quality['failed_frames'])
        valid = {i: p for i, p in points.items() if i not in failed}
        if not valid:
            raise ValueError('未获得有效杠铃轨迹，请重新确认杠铃片或改善拍摄位置')
        if cfg.effective_diameter_px is None:
            valid, calibration, details = calibrate_track(
                video_path, detector, points, seed_box, seed_frame, w, h, fps,
                native_sample_offset=quality['original_mosse_sample_offset'])
            valid = {i: p for i, p in valid.items() if i not in failed}
        else:
            calibration, details = None, dict(source='provided_effective_diameter')
        diameter = calibration.vertical_diameter_px if calibration else cfg.effective_diameter_px
        raw = [(i, i/fps, p, 1., diameter) for i, p in sorted(valid.items())]
        result = _analyze_raw(raw, float(h), fps, replace(cfg, recover_clipped_centers=False),
                              'unavailable', width=float(w), calibration=calibration)
        result.calibration_details.update(details)
        result.tracking_method = 'reference_FAST_LK_whole_pass_MOSSE_retry'
        result.tracking_quality = quality
        if quality['failed_frames']:
            result.velocity_loss = None
            quality['velocity_loss_unavailable_reason'] = 'tracking_gaps'
        return result
    if tracker not in ("hybrid", "plate"):
        raise ValueError(f"未知 tracker: {tracker}")

    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise IOError(f"打不开视频: {video_path}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))

    def rgb_at(idx: int):
        cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
        ok, fr = cap.read()
        return cv2.cvtColor(fr, cv2.COLOR_BGR2RGB) if ok else None

    seed = rgb_at(seed_frame)
    if seed is None:
        cap.release()
        raise ValueError(f"读不到种子帧 {seed_frame}")
    h, w = seed.shape[:2]

    raw = []
    failures = []
    processed = 0
    boxes = {seed_frame: seed_box}
    sx1, sy1, sx2, sy2 = seed_box
    raw.append((seed_frame, seed_frame / fps, ((sx1 + sx2) / 2, (sy1 + sy2) / 2),
                1.0, (sx2 - sx1 + sy2 - sy1) / 2))  # 种子的偏移会在下面被 fw/bw 的 point 覆盖

    def push(i: int, box, score: float) -> None:
        boxes[i] = box
        px, py = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        raw.append((i, i / fps, (px, py), score, (box[2] - box[0] + box[3] - box[1]) / 2))

    def report() -> None:
        nonlocal processed
        processed += 1
        if cfg.progress and (processed % 15 == 0 or processed == n - 1):
            cfg.progress("正在跟踪杠铃轨迹", .30 + .55 * processed / max(1, n - 1))

    if tracker == "hybrid":
        from .hybrid import HybridParams, HybridTracker

        def make_hybrid():
            tr = HybridTracker(HybridParams())
            tr.init(cv2.cvtColor(seed, cv2.COLOR_RGB2GRAY), seed_box)
            return tr

        fw = make_hybrid()
        for i, rgb in _seq_frames(cap, seed_frame + 1, n):
            box, ok = fw.update(cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY))
            if ok:
                push(i, box, 1.0)
            else:
                failures.append(i)
            report()

        # 反向：倒着走，但读片还是顺序读——按块缓冲后倒序喂给跟踪器。
        # 每块只多一次定位，摊到 64 帧上约 1 ms/帧。
        bw = make_hybrid()
        chunk = 64
        end = seed_frame
        while end > 0:
            start = max(0, end - chunk)
            buf = [rgb for _, rgb in _seq_frames(cap, start, end)]
            if len(buf) != end - start:
                break
            for k in range(len(buf) - 1, -1, -1):
                box, ok = bw.update(cv2.cvtColor(buf[k], cv2.COLOR_RGB2GRAY))
                if ok:
                    push(start + k, box, 1.0)
                else:
                    failures.append(start + k)
                report()
            end = start
    else:
        from .tracker import PlateTracker

        fw = PlateTracker()
        fw.seed(seed, seed_box)
        for i, rgb in _seq_frames(cap, seed_frame + 1, n):
            st = fw.update(rgb, detector=detector, detector_threshold=0.75)
            if st:
                push(i, st.box, st.score)
            else:
                failures.append(i)
            report()

        bw = PlateTracker()
        bw.seed(seed, seed_box)
        chunk = 64
        end = seed_frame
        while end > 0:
            start = max(0, end - chunk)
            buf = [rgb for _, rgb in _seq_frames(cap, start, end)]
            if len(buf) != end - start:
                break
            for k in range(len(buf) - 1, -1, -1):
                st = bw.update(buf[k], detector=detector, detector_threshold=0.75)
                if st:
                    push(start + k, st.box, st.score)
                else:
                    failures.append(start + k)
                report()
            end = start

    raw.sort(key=lambda r: r[0])
    calibration = None
    if cfg.effective_diameter_px is None:
        if not touches_border(seed_box, w, h):
            calibration = box_calibration(seed_box, "selected_seed_box", seed_frame)
        else:
            # Re-detect on the representative frame. Do not calibrate from
            # tracker rectangles, whose scale can drift independently.
            idx = select_reference_frame([(r[0], *r[2]) for r in raw], w, h)
            image = rgb_at(idx) if idx is not None else None
            candidate = None
            if image is not None:
                center = next(r[2] for r in raw if r[0] == idx)
                predictions = detector.detect(image, cfg.score_threshold)
                candidate = select_reference_box([d.box for d in predictions], center)
            if candidate is not None and not touches_border(candidate, w, h):
                calibration = box_calibration(candidate, "detected_reference_box", idx)
            else:
                # A clipped seed is still an estimate: expose the fallback.
                calibration = box_calibration(seed_box, "estimated_clipped_seed_box", seed_frame)
    cap.release()
    if cfg.progress:
        cfg.progress("正在标定与计算动作指标", .90)
    result = _analyze_raw(raw, float(h), fps, cfg, "estimated_tracking_median",
                          width=float(w), boxes=boxes, calibration=calibration)
    result.tracking_method = "hybrid_klt_mosse" if tracker == "hybrid" else "template"
    result.tracking_quality = dict(total_frames=n, valid_frames=len(raw),
                                   failed_frames=sorted(failures),
                                   coverage=len(raw) / max(1, n))
    if failures:
        result.velocity_loss = None
        result.tracking_quality['velocity_loss_unavailable_reason'] = 'tracking_gaps'
    return result


def analyze_video_auto(video_path: str, detector: PlateDetector,
                       cfg: PipelineConfig | None = None,
                       tracker: str = "hybrid",
                       seed_step: int = 10) -> tuple[SetAnalysis, dict]:
    """
    自动找种子帧 → 跟踪 → 出指标。给「上传视频就能看数」的场景用。

    返回 (结果, 种子信息)。种子信息来自 `autoseed.find_seed()`，
    一眼能看出这次挑的是哪一帧、多少分、几个候选。
    一个候选都没有时抛 ValueError。
    """
    from .autoseed import find_seed

    cfg = cfg or PipelineConfig()
    if cfg.progress:
        cfg.progress("正在自动寻找杠铃片", .08)
    seed = find_seed(video_path, detector, step=seed_step)
    if seed is None:
        raise ValueError("未找到连续可靠、完整入画的杠铃片。请用首帧选框确认，或换一段片更清晰的视频。")
    if cfg.progress:
        cfg.progress("已找到杠铃片，开始双向跟踪", .30)
    result = analyze_video_tracked(video_path, detector, seed["frame"], seed["box"],
                                   cfg, tracker=tracker)
    return result, seed
