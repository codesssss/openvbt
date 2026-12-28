"""Calibration and track adapter for the validated phase metric engine.

Calibration and optional position filters remain approximations. Raw contiguous
pixel coordinates use the same engine as exact.py; frame gaps are never
collapsed into adjacent samples. See GROUND_TRUTH.md for validation scope.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, asdict

from .exact import (DIFF_HALF, MIN_ROM_M, VELOCITY_THRESHOLD_M_S,
                    analyze_positions, velocity_series, _positive, _sequential_sum)

DEFAULT_PLATE_DIAMETER_M = 0.45
# Deprecated compatibility name. 0.03 is a SPEED threshold, not displacement.
MIN_SEGMENT_DISPLACEMENT_M = VELOCITY_THRESHOLD_M_S


@dataclass
class FrameSample:
    """一帧的检测结果（已换算成米）。"""
    index: int
    t: float                      # 秒
    y_m: float                    # 竖直位置（米，向上为正）
    x_m: float                    # 水平位置（米）
    score: float
    plate_px: float               # 杠铃片像素直径
    raw_y_px: float | None = None  # Only retained for unfiltered pixel tracks


@dataclass
class RepMetrics:
    kind: str                     # "concentric" | "eccentric"
    start_frame: int
    end_frame: int
    average_velocity: float       # m/s
    peak_velocity: float          # m/s
    peak_velocity_frame: int
    range_of_motion: float        # m
    duration_ms: int
    rep_number: int = 0
    peak_velocity_height: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class SetAnalysis:
    fps: float
    plate_diameter_m: float
    meters_per_pixel_h: float
    meters_per_pixel_v: float
    repetitions: list[RepMetrics] = field(default_factory=list)
    velocity_loss: float | None = None
    mean_velocity: float = 0.0
    peak_velocity: float = 0.0
    bar_path: list[tuple[float, float]] = field(default_factory=list)
    rep_count: int = 0
    complete_rep_count: int = 0
    incomplete_rep_numbers: list[int] = field(default_factory=list)
    phase_order: str = "auto"
    segmentation_mode: str = "automatic"
    calibration_source: str = "provided_scale"
    frame_gaps: list[tuple[int, int]] = field(default_factory=list)
    calibration_details: dict = field(default_factory=dict)
    center_recovery: dict = field(default_factory=dict)
    tracking_method: str = "provided_track"
    frame_indices: list[int] = field(default_factory=list)
    velocities: list[float | None] = field(default_factory=list)
    tracking_quality: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["repetitions"] = [r.to_dict() for r in self.repetitions]
        d["bar_path"] = [[round(x, 4), round(y, 4)] for x, y in self.bar_path]
        return d


# ---------------------------------------------------------------- 标定
def calibrate(plate_diameter_px: float, plate_diameter_m: float = DEFAULT_PLATE_DIAMETER_M,
              aspect_ratio: float = 1.0) -> tuple[float, float]:
    """Return horizontal/vertical scales using an explicit aspect-ratio guess.

    This is not the App's unverified clipped-box/perspective recovery. Pass
    an independently known effective diameter whenever available.
    """
    _positive(plate_diameter_m, "plate_diameter_m")
    _positive(plate_diameter_px, "plate_diameter_px")
    _positive(aspect_ratio, "aspect_ratio")
    mpp = plate_diameter_m / plate_diameter_px
    return mpp * aspect_ratio, mpp / aspect_ratio


# ---------------------------------------------------------------- 跟踪
def build_track(detections_per_frame: list[tuple[int, float, tuple[float, float], float, float]],
                mpp_h: float, mpp_v: float,
                image_height_px: float) -> list[FrameSample]:
    """
    detections_per_frame: [(frame_index, timestamp_s, (cx_px, cy_px), score, plate_px), ...]

    坐标转换：图像 y 轴向下，杠铃向上运动 = y 变小。
    这里翻转成「向上为正」，后续分段逻辑更直观。
    """
    track: list[FrameSample] = []
    for idx, t, (cx, cy), score, plate_px in detections_per_frame:
        x_m = cx * mpp_h
        y_m = (image_height_px - cy) * mpp_v
        track.append(FrameSample(idx, t, y_m, x_m, score, plate_px, cy))
    track.sort(key=lambda s: s.index)
    return track


def smooth(track: list[FrameSample], window: int = 3) -> list[FrameSample]:
    """滑动平均，压掉检测抖动。window=1 表示不平滑。"""
    if window <= 1 or len(track) < window:
        return track
    half = window // 2
    out = []
    for i, s in enumerate(track):
        lo, hi = max(0, i - half), min(len(track), i + half + 1)
        seg = track[lo:hi]
        out.append(FrameSample(
            s.index, s.t,
            sum(p.y_m for p in seg) / len(seg),
            sum(p.x_m for p in seg) / len(seg),
            s.score, s.plate_px))
    return out


# ---------------------------------------------------------------- 分段 / 指标
def analyze(track: list[FrameSample], fps: float,
            plate_diameter_m: float = DEFAULT_PLATE_DIAMETER_M,
            mpp_h: float = 1.0, mpp_v: float = 1.0,
            velocity_window: int = DIFF_HALF, *, phase_order: str = "auto"
            ) -> SetAnalysis:
    """Analyze fixed-FPS samples with signed OpenVBT metrics and paired numbering.

    Original pixel positions avoid a round trip through metric coordinates.
    For manually built/filtered tracks use y_m directly. Missing frames split
    the track into independent runs, retaining original frame numbers. Phase
    pairs cannot span a gap. Auto phase order uses the first accepted phase.
    """
    _positive(fps, "fps")
    _positive(mpp_h, "mpp_h")
    _positive(mpp_v, "mpp_v")
    _positive(plate_diameter_m, "plate_diameter_m")
    # Validate settings even on empty input.
    empty = analyze_positions([], 1.0, fps, phase_order=phase_order,
                              half=velocity_window)
    res = SetAnalysis(fps, plate_diameter_m, mpp_h, mpp_v,
                      bar_path=[(s.x_m, s.y_m) for s in track],
                      frame_indices=[s.index for s in track],
                      phase_order=empty["phase_order"])
    runs: list[list[FrameSample]] = []
    previous = None
    for sample in track:
        if (not isinstance(sample.index, int) or sample.index < 0
                or not all(math.isfinite(x) for x in (sample.t, sample.y_m, sample.x_m))):
            raise ValueError("track must contain finite samples with nonnegative frame indices")
        if previous is not None:
            if sample.index <= previous.index:
                raise ValueError("track frame indices must be strictly increasing")
            expected_dt = (sample.index - previous.index) / fps
            if not math.isclose(sample.t - previous.t, expected_dt, rel_tol=1e-6, abs_tol=1e-8):
                raise ValueError("timestamps must agree with frame indices and fixed fps")
        if previous is None or sample.index != previous.index + 1:
            runs.append([])
            if previous is not None:
                res.frame_gaps.append((previous.index + 1, sample.index - 1))
        runs[-1].append(sample)
        previous = sample

    rep_offset = 0
    resolved_order = phase_order
    for run in runs:
        raw = all(s.raw_y_px is not None for s in run)
        y = [s.raw_y_px if raw else -s.y_m for s in run]
        res.velocities.extend(velocity_series(y, mpp_v if raw else 1.0, fps,
                                             half=velocity_window))
        result = analyze_positions(y, mpp_v if raw else 1.0, fps,
                                   phase_order=resolved_order, half=velocity_window)
        if result["repetitions"]:
            resolved_order = result["phase_order"]
            res.phase_order = resolved_order
        for phase in result["repetitions"]:
            res.repetitions.append(RepMetrics(
                kind="concentric" if phase["is_concentric"] else "eccentric",
                start_frame=run[phase["start_frame"]].index,
                end_frame=run[phase["end_frame"]].index,
                average_velocity=phase["average_velocity"],
                peak_velocity=phase["peak_velocity"],
                peak_velocity_frame=run[phase["peak_velocity_frame"]].index,
                range_of_motion=phase["range_of_motion"],
                duration_ms=phase["duration_millis"],
                rep_number=rep_offset + phase["rep_number"],
                peak_velocity_height=phase["peak_velocity_height"],
            ))
        res.complete_rep_count += result["complete_rep_count"]
        res.incomplete_rep_numbers.extend(rep_offset + n
                                         for n in result["incomplete_rep_numbers"])
        rep_offset += max((p["rep_number"] for p in result["repetitions"]), default=0)
    conc = [r for r in res.repetitions if r.kind == "concentric"]
    res.rep_count = len(conc)
    if conc:
        res.mean_velocity = _sequential_sum(r.average_velocity for r in conc) / len(conc)
        res.peak_velocity = max(r.peak_velocity for r in conc)
        if len(conc) >= 2 and conc[0].average_velocity > 0:
            first, last = conc[0].average_velocity, conc[-1].average_velocity
            res.velocity_loss = (first - last) / first * 100
    return res


# ---------------------------------------------------------------- 工具
def degrees_to_radians(deg: float) -> float:
    """App 里的 180 + π，用于把相机倾角换成弧度做透视校正。"""
    return deg * math.pi / 180.0


def median_filter(track: list[FrameSample], k: int = 5) -> list[FrameSample]:
    """
    中值滤波，专治单帧跳变（跟踪跟丢一帧又跳回来）。

    实测：光流跟踪在片尾 389-392 帧跳了一下，产生 1.94 m/s 的假速度段；
    5 点中值滤波后消失，而且不会抹平真实的匀速/匀加速运动。
    """
    if k < 3 or len(track) < k:
        return track
    half = k // 2
    out = []
    for i, s in enumerate(track):
        lo, hi = max(0, i - half), min(len(track), i + half + 1)
        ys = sorted(p.y_m for p in track[lo:hi])
        xs = sorted(p.x_m for p in track[lo:hi])
        out.append(FrameSample(s.index, s.t,
                               ys[len(ys) // 2], xs[len(xs) // 2],
                               s.score, s.plate_px))
    return out
