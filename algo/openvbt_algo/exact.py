"""OpenVBT phase metrics from a contiguous, constant-FPS pixel trajectory.

Validated against two App exports (12 phases, 2026-11-09). This trajectory
API takes an explicit effective diameter; video calibration lives in
calibration.py. See GROUND_TRUTH.md for evidence and limitations.

Keep the floating-point operation order below. Algebraically simplifying
the six-sample velocity average changes both low bits and peak frame ties.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Iterable

DIFF_HALF = 3
VELOCITY_THRESHOLD_M_S = 0.03
MIN_RUN_FRAMES = 5
MIN_ROM_M = 0.02
RELATIVE_ROM_FRACTION = 0.7
PHASE_ORDERS = ("auto", "concentric_first", "eccentric_first")


@dataclass
class Rep:
    rep_number: int
    is_concentric: int
    average_velocity: float
    peak_velocity: float
    peak_velocity_frame: int
    range_of_motion: float
    start_frame: int
    end_frame: int
    duration_millis: int
    peak_velocity_height: float

    def to_dict(self) -> dict:
        return asdict(self)


def _positive(value: float, name: str) -> None:
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be finite and positive")


def _sequential_sum(values: Iterable[float]) -> float:
    # Dart's loop uses fadd, in order. Python 3.12 sum/statistics.mean differ.
    total = 0.0
    for value in values:
        total += value
    return total


def m_per_px(plate_diameter_m: float, effective_diameter_px: float) -> float:
    """Use a supplied effective diameter, not an assumed bounding-box height."""
    _positive(plate_diameter_m, "plate_diameter_m")
    _positive(effective_diameter_px, "effective_diameter_px")
    return plate_diameter_m / float(effective_diameter_px)


def velocity_series(y_px: list[float], mpp: float, fps: float,
                    half: int = DIFF_HALF) -> list[float | None]:
    """Scale each signed frame displacement, then average [i-half:i+half].

    In the interior this is mathematically a centered difference over six
    frames. The App clips the window at the edges. There are n-1 frame
    displacements; pad the final position with None to retain frame indices.
    """
    _positive(mpp, "mpp")
    _positive(fps, "fps")
    if not isinstance(half, int) or isinstance(half, bool) or half < 1:
        raise ValueError("half must be a positive integer")
    if any(not math.isfinite(y) for y in y_px):
        raise ValueError("positions must be finite; preserve gaps outside this API")
    raw = [-(b - a) * mpp * fps for a, b in zip(y_px, y_px[1:])]
    out: list[float | None] = []
    for i in range(len(raw)):
        lo, hi = max(0, i - half), min(len(raw), i + half)
        out.append(_sequential_sum(raw[lo:hi]) / (hi - lo))
    if y_px:
        out.append(None)
    return out


def _rom(y_px: list[float], start: int, end: int, mpp: float) -> float:
    # App helper 0x6be9c0 sums the original pixel deltas, then scales once.
    return _sequential_sum(y_px[i + 1] - y_px[i]
                           for i in range(start, end)) * (-mpp)


def analyze_segment(y_px: list[float], v: list[float | None],
                    start: int, end: int, mpp: float, fps: float,
                    rep_number: int, is_concentric: bool) -> Rep:
    """Analyze one supplied interval; this does not validate auto segmentation."""
    _positive(mpp, "mpp")
    _positive(fps, "fps")
    if len(v) != len(y_px) or not (0 <= start < end < len(y_px)):
        raise ValueError("segment must satisfy 0 <= start < end < len(positions)")
    duration_ms = int((end - start) / fps * 1000)
    if duration_ms <= 0 or end - start < 2:
        raise ValueError("segment is too short to calculate metrics")
    rom = _rom(y_px, start, end, mpp)
    # The peak scan includes the trigger frame (start-1), excludes end,
    # and retains the first STRICT maximum of the actual computed speeds.
    valid = [i for i in range(max(0, start - 1), end) if v[i] is not None]
    if not valid or any(v[i] is None for i in range(start, end - 1)):
        raise ValueError("segment contains unavailable velocity samples")
    peak_i = max(valid, key=lambda i: abs(v[i]))
    peak = v[peak_i]
    if is_concentric:
        avg = rom / (duration_ms / 1000.0)
    else:
        # App helper 0x6be83c: end-1 is exclusive; accumulate left to right.
        avg = _sequential_sum(v[start:end - 1]) / (end - start - 1)
    return Rep(rep_number, int(is_concentric), avg, peak, peak_i, rom,
               start, end, duration_ms, peak / avg if avg else 0.0)


def segment_candidates(y_px: list[float], v: list[float | None], mpp: float,
                       *, velocity_threshold: float = VELOCITY_THRESHOLD_M_S,
                       min_run_frames: int = MIN_RUN_FRAMES,
                       min_rom_m: float = MIN_ROM_M,
                       relative_rom_fraction: float = RELATIVE_ROM_FRACTION
                       ) -> list[tuple[int, int, bool]]:
    """Threshold runs: trigger i, start i+1, end first nonmatching frame j.

    The run [i,j) must contain at least five samples and the signed ROM
    from start to end must have magnitude >= 0.02 m. Threshold equality
    ends the run. Then remove phases below 70% of their direction's mean
    ROM (App 0x6bcefc). Set relative_rom_fraction=0 to inspect raw candidates.
    """
    _positive(mpp, "mpp")
    _positive(velocity_threshold, "velocity_threshold")
    if len(v) != len(y_px):
        raise ValueError("positions and velocity must have the same length")
    if not isinstance(min_run_frames, int) or min_run_frames < 3:
        raise ValueError("min_run_frames must be an integer >= 3")
    if not math.isfinite(min_rom_m) or min_rom_m < 0:
        raise ValueError("min_rom_m must be finite and nonnegative")
    if not math.isfinite(relative_rom_fraction) or not 0 <= relative_rom_fraction <= 1:
        raise ValueError("relative_rom_fraction must be in [0, 1]")
    segments = []
    for up in (True, False):
        direction = 1 if up else -1

        def moving(i: int) -> bool:
            return v[i] is not None and direction * v[i] > velocity_threshold

        i = 0
        while i < len(v) - 1:
            if not moving(i):
                i += 1
                continue
            j = i + 1
            while j < len(v) - 1 and moving(j):
                j += 1
            start = i + 1
            rom = _rom(y_px, start, j, mpp)
            if (j - i >= min_run_frames
                    and (rom if up else abs(rom)) >= min_rom_m):
                segments.append((start, j, up))
            i = j + 1
    kept = []
    for up in (True, False):
        group = [s for s in segments if s[2] == up]
        if not group:
            continue
        # Original helper computes the signed mean once, not repeatedly
        # after each removal, and treats ascent/descent lists separately.
        mean_rom = _sequential_sum(_rom(y_px, s, e, mpp)
                                   for s, e, _ in group) / len(group)
        threshold = abs(mean_rom) * relative_rom_fraction
        kept.extend(s for s in group if abs(_rom(y_px, s[0], s[1], mpp)) >= threshold)
    return sorted(kept)


def number_phases(segments: list[tuple[int, int, bool]], phase_order: str = "auto"
                  ) -> tuple[list[int], str]:
    """Pair E→C for squats or C→E for deadlifts; keep orphan phases visible.

    Auto uses the first accepted phase. Supply the exercise's order for a
    clip starting mid-repetition; an opening phase starts a new repetition.
    Repeated same-direction phases are never silently merged or discarded.
    """
    if phase_order not in PHASE_ORDERS:
        raise ValueError(f"phase_order must be one of {PHASE_ORDERS}")
    if phase_order == "auto" and segments:
        phase_order = "concentric_first" if segments[0][2] else "eccentric_first"
    opening = phase_order == "concentric_first"
    numbers = []
    num, pending = 0, False
    for _, _, up in segments:
        if up == opening:
            num += 1
            pending = True
        elif pending:
            pending = False
        else:
            num += 1
        numbers.append(num)
    return numbers, phase_order


def analyze_positions(y_px: list[float], mpp: float, fps: float,
                      segments: list[tuple[int, int, bool]] | None = None,
                      *, phase_order: str = "auto", half: int = DIFF_HALF,
                      relative_rom_fraction: float = RELATIVE_ROM_FRACTION) -> dict:
    """Common metric engine; y increases downward, mpp converts its units."""
    v = velocity_series(y_px, mpp, fps, half)
    automatic = segments is None
    if automatic:
        segments = segment_candidates(y_px, v, mpp,
                                      relative_rom_fraction=relative_rom_fraction)
    else:
        segments = sorted(segments)
        previous_end = -1
        for start, end, up in segments:
            if not (isinstance(start, int) and isinstance(end, int)
                    and isinstance(up, bool) and 0 <= start < end < len(y_px)):
                raise ValueError("invalid supplied segment")
            if start < previous_end:
                raise ValueError("supplied segments must not overlap")
            previous_end = end
    numbers, resolved_order = number_phases(segments, phase_order)
    reps = [analyze_segment(y_px, v, s, e, mpp, fps, num, up)
            for (s, e, up), num in zip(segments, numbers)]
    conc = [r for r in reps if r.is_concentric]
    directions: dict[int, set[int]] = {}
    for rep in reps:
        directions.setdefault(rep.rep_number, set()).add(rep.is_concentric)
    loss = None
    if len(conc) >= 2 and conc[0].average_velocity > 0:
        first, last = conc[0].average_velocity, conc[-1].average_velocity
        loss = (first - last) / first * 100
    return {
        "m_per_px": mpp,
        "fps": fps,
        "segmentation_mode": "automatic" if automatic else "supplied_boundaries",
        "relative_rom_fraction": relative_rom_fraction if automatic else None,
        "phase_order": resolved_order,
        "repetitions": [r.to_dict() for r in reps],
        "rep_count": len(conc),
        "complete_rep_count": sum(len(d) == 2 for d in directions.values()),
        "incomplete_rep_numbers": [n for n, d in directions.items() if len(d) != 2],
        "mean_velocity": (_sequential_sum(r.average_velocity for r in conc)
                          / len(conc)) if conc else 0.0,
        "peak_velocity": max((r.peak_velocity for r in conc), default=0.0),
        "velocity_loss": loss,
    }


def analyze(y_px: list[float], effective_diameter_px: float, plate_diameter_m: float,
            fps: float, segments: list[tuple[int, int, bool]] | None = None,
            *, phase_order: str = "auto",
            relative_rom_fraction: float = RELATIVE_ROM_FRACTION) -> dict:
    """Analyze a raw track using an externally supplied effective diameter.

    Result phases are chronological. Both phases share a rep_number.
    Tracker equivalence and App ghost-section merging are outside the
    currently validated reference implementation.
    """
    mpp = m_per_px(plate_diameter_m, effective_diameter_px)
    result = analyze_positions(y_px, mpp, fps, segments, phase_order=phase_order,
                               relative_rom_fraction=relative_rom_fraction)
    result.update(plate_diameter_m=plate_diameter_m,
                  effective_diameter_px=effective_diameter_px,
                  calibration_source="provided_effective_diameter")
    return result


def recover_center_y(box_top: float, box_bottom: float, diameter_px: float,
                     frame_height: float | None = None,
                     clip_tol: float = 1.0) -> float:
    """
    出画时按已知直径估计圆心。这是几何近似，未证明 App 使用相同方法。

    问题：杠铃片升到画面顶部被裁切时，检测框会被画面边缘钳制（y1≈0），
    框心因此偏低（偏向画面内侧），导致 y 曲线被压扁、ROM 被低估。

    外部直径 214 px 时的逐帧检测实测（深蹲样本 555 帧，172 帧补偿）：
        用框心         y 误差中位 17.4 px
        用 (框底 − R)  y 误差中位 14.6 px
        端到端 ROM 误差中位 0.0328 m → 0.0069 m

    规则：框顶贴到画面边缘时，真实圆心 = 框底 − 半径。
    假设另一侧边缘可靠且该轴直径不变。两侧同时被裁切时无法恢复。
    """
    _positive(diameter_px, "diameter_px")
    if not all(math.isfinite(x) for x in (box_top, box_bottom, clip_tol)):
        raise ValueError("box coordinates and clip_tol must be finite")
    if box_bottom <= box_top or clip_tol < 0:
        raise ValueError("box_bottom must exceed box_top; clip_tol must be nonnegative")
    if frame_height is not None:
        _positive(frame_height, "frame_height")
    top_clipped = box_top <= clip_tol
    bottom_clipped = frame_height is not None and box_bottom >= frame_height - clip_tol
    if top_clipped and bottom_clipped:
        raise ValueError("cannot recover center when both vertical edges are clipped")
    # Touching an edge alone is insufficient: only infer missing area if
    # the visible span is actually smaller than the supplied diameter.
    if box_bottom - box_top >= diameter_px - clip_tol:
        return (box_top + box_bottom) / 2.0
    if bottom_clipped:
        return box_top + diameter_px / 2.0
    if top_clipped:
        return box_bottom - diameter_px / 2.0
    return (box_top + box_bottom) / 2.0
