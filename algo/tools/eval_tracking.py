"""
跟踪层回归评估：把 fastklt / mosse / hybrid 三个跟踪器放到两段真机录像上跑，
和 App 自己导出的 tracking_positions.csv 逐帧对齐，再走一遍算法层出分段指标。

用法：
    python3 algo/tools/eval_tracking.py            # 三个跟踪器全跑
    python3 algo/tools/eval_tracking.py hybrid     # 只跑一个

口径说明：
  · 跟踪层：做一次 affine 拟合 app_y ≈ a·tracked_y + b，报 a / R² / 残差。
    a 才是有意义的量（尺度）；b 是常数偏移，对 ROM、速度、分段全部无影响。
  · 算法层：把跟踪出来的 y 直接喂给 exact.analyze()，和把 App 导出的 y 喂进去的
    结果比，看段数、边界帧、ROM、平均速度、速度损失。
  · 跟踪是双向的：从种子帧往后、也往前（用户在动作中间确认时，只往后会丢掉向心段）。
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "algo"))

from openvbt_algo.analysis import FrameSample, analyze as analyze_samples  # noqa: E402
from openvbt_algo.fastklt import FastKltTracker, KltParams  # noqa: E402
from openvbt_algo.hybrid import HybridParams, HybridTracker  # noqa: E402
from openvbt_algo.mosse import MosseParams, MosseTracker   # noqa: E402

GT_ROOT = Path("/Users/danbao/Documents/Codex/2026-11-09/ni-k/outputs")

CASES = [
    dict(
        name="深蹲 5 reps",
        video=GT_ROOT / "squats/squats_sample.mp4",
        gt=GT_ROOT / "squats/tracking_positions.csv",
        seed=150,
        box=(389.0, 0.0, 595.0, 181.0),
        diameter_px=214.0,
        phase_order="eccentric_first",
        bidirectional=True,
    ),
    dict(
        name="硬拉 1 rep",
        video=GT_ROOT / "deadlift/deadlift_sample.mp4",
        gt=GT_ROOT / "deadlift/tracking_positions.csv",
        seed=0,
        box=(95.0, 373.0, 343.0, 622.0),
        diameter_px=249.0,
        phase_order="concentric_first",
        bidirectional=False,
    ),
]

PLATE_DIAMETER_M = 0.45


def load_gt(path: Path) -> dict[int, float]:
    out: dict[int, float] = {}
    with open(path, newline="") as fh:
        for row in csv.DictReader(fh):
            out[int(row["sample_index"])] = float(row["y_pixels"])
    return out


def make_tracker(kind: str):
    if kind == "klt":
        return FastKltTracker(KltParams())
    if kind == "mosse":
        return MosseTracker(MosseParams())
    if kind == "hybrid":
        return HybridTracker(HybridParams())
    raise SystemExit(f"未知跟踪器 {kind}")


def read_gray(video: Path) -> tuple[list[np.ndarray], float]:
    cap = cv2.VideoCapture(str(video))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    frames = []
    while True:
        ok, fr = cap.read()
        if not ok:
            break
        frames.append(cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY))
    cap.release()
    return frames, fps


def track(case: dict, frames: list[np.ndarray], kind: str
          ) -> tuple[dict[int, float], list]:
    seed = case["seed"]
    box = case["box"]
    ys: dict[int, float] = {}

    fwd = make_tracker(kind)
    initialized = fwd.init(frames[seed], box)
    if initialized and fwd.center is not None and np.isfinite(fwd.center[1]):
        ys[seed] = fwd.center[1]
    for i in range(seed + 1, len(frames)):
        b, ok = fwd.update(frames[i])
        if ok and np.isfinite(b).all():
            ys[i] = (b[1] + b[3]) / 2.0

    if case["bidirectional"]:
        bwd = make_tracker(kind)
        bwd.init(frames[seed], box)
        for i in range(seed - 1, -1, -1):
            b, ok = bwd.update(frames[i])
            if ok and np.isfinite(b).all():
                ys[i] = (b[1] + b[3]) / 2.0

    return ys, [fwd] + ([bwd] if case["bidirectional"] else [])


def tracking_metrics(ys: dict[int, float], gt: dict[int, float]) -> dict:
    idx = sorted(set(ys) & set(gt))
    mine = np.array([ys[i] for i in idx])
    app = np.array([gt[i] for i in idx])
    a, b = np.polyfit(mine, app, 1)
    pred = a * mine + b
    r2 = 1.0 - ((app - pred) ** 2).sum() / ((app - app.mean()) ** 2).sum()
    # 残差按 affine 拟合后算：b 是纯常数偏移（我们输出的框心 y 与 App 内部 y 的
    # 定义差），对 ROM / 速度 / 分段全部无影响。所以形状误差里先减掉它，
    # 只看尺度 a 和残差；b 单独报出来备查。
    res = np.abs(app - pred)
    return dict(
        n=len(idx),
        coverage=f"{len(idx)}/{len(gt)}",
        b=float(b),
        a=float(a),
        r2=float(r2),
        med=float(np.median(res)),
        mx=float(res.max()),
        span_mine=float(mine.max() - mine.min()),
        span_app=float(app.max() - app.min()),
    )


def analysis_metrics(ys: dict[int, float], case: dict, fps: float) -> dict:
    # Match the production pipeline: failures remain gaps and phase pairs may
    # not cross them. Nearest-neighbour filling would fabricate measurements.
    scale = PLATE_DIAMETER_M / case["diameter_px"]
    samples = [FrameSample(i, i / fps, -y * scale, 0.0, 1.0,
                           case["diameter_px"], y)
               for i, y in sorted(ys.items())]
    result = analyze_samples(samples, fps, PLATE_DIAMETER_M, scale, scale,
                             phase_order=case["phase_order"]).to_dict()
    for phase in result["repetitions"]:
        phase["is_concentric"] = int(phase["kind"] == "concentric")
        phase["duration_millis"] = phase["duration_ms"]
    return result


def rep_rows(res: dict) -> list[tuple[int, bool, int, int, float, float]]:
    return [(r["rep_number"], bool(r["is_concentric"]), r["start_frame"],
             r["end_frame"], r["range_of_motion"], r["average_velocity"])
            for r in res["repetitions"]]


def main(argv: list[str]) -> None:
    kinds = argv or ["klt", "mosse", "hybrid"]
    for case in CASES:
        print("=" * 78)
        print(f"【{case['name']}】  {case['video'].name}")
        frames, fps = read_gray(case["video"])
        gt = load_gt(case["gt"])
        print(f"  帧数 {len(frames)}   fps {fps}   App 轨迹 {len(gt)} 点   "
              f"有效直径 {case['diameter_px']:.0f}px")

        ref = analysis_metrics(gt, case, fps)
        ref_loss = ("—" if ref["velocity_loss"] is None
                    else f"{ref['velocity_loss']:.2f}%")
        print(f"  App 自身：{len(ref['repetitions'])} 段  "
              f"完整组 {ref['complete_rep_count']}  速度损失 {ref_loss}")

        for kind in kinds:
            ys, trackers = track(case, frames, kind)
            print(f"\n  有效视频帧 {len(ys)}/{len(frames)}；失败帧不补点")
            if len(ys) < 2:
                print(f"  ── {kind}: 有效点不足，无法比较轨迹或完整动作")
                continue
            tm = tracking_metrics(ys, gt)
            am = analysis_metrics(ys, case, fps)
            notes = []
            for tag, tk in zip(("正向", "反向"), trackers):
                if isinstance(tk, HybridTracker) and tk.switched:
                    notes.append(f"{tag}切MOSSE@{tk.switch_frame}({tk.reason})")
            note = ("  " + " ".join(notes)) if notes else ""
            print(f"\n  ── {kind} {note}")
            print(f"     覆盖 {tm['coverage']}  a={tm['a']:.4f}  偏移b={tm['b']:+.1f}px  "
                  f"R²={tm['r2']:.4f}  "
                  f"残差 中位 {tm['med']:.1f}px / max {tm['mx']:.1f}px  "
                  f"跨度 {tm['span_mine']:.0f}(真 {tm['span_app']:.0f})")
            mine = rep_rows(am)
            refs = rep_rows(ref)
            print(f"     段数 {len(mine)}/{len(refs)}")
            if mine and len(mine) == len(refs) and [m[:2] for m in mine] == [r[:2] for r in refs]:
                db = [max(abs(m[2] - r[2]), abs(m[3] - r[3])) for m, r in zip(mine, refs)]
                drom = [abs(m[4] - r[4]) for m, r in zip(mine, refs)]
                dv = [abs(m[5] - r[5]) for m, r in zip(mine, refs)]
                print(f"     边界帧差 max {max(db)}    "
                      f"ROM 误差 中位 {np.median(drom)*1000:.1f}mm / max {max(drom)*1000:.1f}mm    "
                      f"平均速度误差 中位 {np.median(dv):.4f} / max {max(dv):.4f} m/s")
            elif len(mine) == len(refs):
                print("     配对编号或方向不一致，不按行强配来计算指标误差")
            loss = am["velocity_loss"]
            rloss = ref["velocity_loss"]
            print(f"     速度损失 {loss if loss is None else f'{loss:.2f}%'}"
                  f"  (App {rloss if rloss is None else f'{rloss:.2f}%'})")
        print()


if __name__ == "__main__":
    main(sys.argv[1:])
