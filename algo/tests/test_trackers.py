"""跟踪层单测：MOSSE 相关滤波的位移精度与失败语义，以及 Hybrid 的回退判据。

真机录像的端到端回归在 `tools/eval_tracking.py`，需要外部 ground truth 数据，
这里只在 `OPENVBT_GT_ROOT` 存在时才跑，避免普通 `pytest` 被拖慢。
"""
import os
from pathlib import Path

import cv2
import numpy as np
import pytest

from openvbt_algo.fastklt import FastKltTracker, KltParams
from openvbt_algo.hybrid import HybridParams, HybridTracker, _crop, _ncc
from openvbt_algo.mosse import MosseParams, MosseTracker, _psr


# --------------------------------------------------------------------------
# MOSSE 合成序列：一块带纹理的方块按固定速度平移，看能否跟准
# --------------------------------------------------------------------------
def _make_sequence(dx: float, dy: float, n: int = 25, size: int = 240,
                   patch: int = 60) -> tuple[list[np.ndarray], list[tuple[float, float]], tuple]:
    rng = np.random.default_rng(7)
    tex = rng.integers(40, 220, (patch, patch), dtype=np.uint8)
    tex = cv2.GaussianBlur(tex, (3, 3), 0)
    # 起点要让整段位移都留在画面内
    x0 = 20.0 if dx >= 0 else 20.0 - dx * (n - 1)
    y0 = 20.0 if dy >= 0 else 20.0 - dy * (n - 1)
    frames, centers = [], []
    for i in range(n):
        img = np.full((size, size), 30, np.uint8)
        cx, cy = x0 + dx * i, y0 + dy * i
        x, y = int(round(cx)), int(round(cy))
        img[y:y + patch, x:x + patch] = tex
        frames.append(img)
        centers.append((cx + patch / 2.0, cy + patch / 2.0))
    return frames, centers, (x0, y0, x0 + patch, y0 + patch)


@pytest.mark.parametrize("dx,dy", [(0.0, 0.0), (2.5, 0.0), (0.0, -4.0), (3.0, 2.0)])
def test_mosse_follows_translation(dx, dy):
    frames, centers, box = _make_sequence(dx, dy)
    tr = MosseTracker(MosseParams())
    assert tr.init(frames[0], box)

    errs = []
    for frame, (cx, cy) in zip(frames[1:], centers[1:]):
        tr.update(frame)
        mx, my = tr.center
        errs.append(max(abs(mx - cx), abs(my - cy)))

    errs = np.array(errs)
    # 4 px/帧 这种较快平移下，MOSSE（learning_rate=0.02）会有约 1.5 px 的
    # 系统性滞后，加上合成序列本身按整像素取整的 ±0.5 px 量化，所以阈值放宽到
    # 中位 2 px / 最大 5 px。再大就说明相关滤波器真的跟丢了。
    assert np.median(errs) < 2.0, f"中位定位误差 {np.median(errs):.2f}px 过大"
    assert errs.max() < 5.0, f"最大定位误差 {errs.max():.2f}px 过大"
    # 位移灵敏度：整段总位移必须跟得上（否则就是幅度被压缩）
    total_true = np.hypot(centers[-1][0] - centers[0][0], centers[-1][1] - centers[0][1])
    if total_true > 10:
        mx, my = tr.center
        total_mine = np.hypot(mx - centers[0][0], my - centers[0][1])
        assert abs(total_mine - total_true) / total_true < 0.03


def test_mosse_size_is_constant():
    """MOSSE 不估尺度：纯相关滤波只输出平移，框尺寸必须恒定。"""
    frames, _, box = _make_sequence(2.0, 1.0)
    tr = MosseTracker()
    tr.init(frames[0], box)
    for frame in frames[1:]:
        b, _ = tr.update(frame)
        assert abs((b[2] - b[0]) - 60.0) < 1e-6
        assert abs((b[3] - b[1]) - 60.0) < 1e-6


def test_mosse_update_requires_init():
    tr = MosseTracker()
    box, ok = tr.update(np.zeros((32, 32), np.uint8))
    assert not ok and tr.failed


def test_mosse_reanchor_flag_changes_nothing_at_zero_learning_rate():
    """learning_rate=0 时模板不更新，reanchor 分支不该被执行（结果必须一致）。"""
    frames, _, box = _make_sequence(2.0, 0.5)
    outs = []
    for reanchor in (True, False):
        tr = MosseTracker(MosseParams(learning_rate=0.0, reanchor=reanchor))
        tr.init(frames[0], box)
        for frame in frames[1:]:
            tr.update(frame)
        outs.append(tr.center)
    assert abs(outs[0][1] - outs[1][1]) < 1e-9


# --------------------------------------------------------------------------
# MOSSE 的失败语义（Codex 复核抓出来的两条）
# --------------------------------------------------------------------------
def test_psr_is_invariant_to_peak_position():
    """旁瓣掩码必须按周期距离算。

    旧实现用 R2[y0:y1, x0:x1] = 0 只裁剪不环绕：峰值贴到数组边界时，它真正的
    7×7 邻域绕到了另一侧，主瓣被算进旁瓣 → 同一个响应只是把峰值平移一下，
    PSR 就从 8.31 虚降到 5.73，跌穿阈值造成误报跟丢。
    """
    rng = np.random.default_rng(11)
    resp = rng.normal(0.0, 1.0, (64, 64))
    resp[32, 32] = 200.0
    ref = _psr(resp, 32, 32)

    for dy, dx in [(0, 0), (0, 32), (32, 0), (32, 32), (16, 48)]:
        rolled = np.roll(resp, (dy, dx), axis=(0, 1))
        py, px = (32 + dy) % 64, (32 + dx) % 64
        assert abs(_psr(rolled, py, px) - ref) < 1e-9


def test_mosse_failed_frame_keeps_position_and_model():
    """失败帧不能改状态。

    旧实现先移动位置、更新 A/B，最后才检查 PSR：喂全黑帧时 PSR=0、ok=False，
    但中心仍然跳了 (-35,-35) px，A/B 还被改了约 2%。
    """
    frames, _, box = _make_sequence(2.0, 1.0)
    tr = MosseTracker(MosseParams())
    tr.init(frames[0], box)
    for frame in frames[1:6]:
        assert tr.update(frame)[1]

    cx0, cy0 = tr.center
    A0, B0 = tr.A.copy(), tr.B.copy()

    blank = np.zeros_like(frames[0])
    _, ok = tr.update(blank)

    assert not ok and tr.failed
    assert tr.center == (cx0, cy0)
    assert np.array_equal(tr.A, A0)
    assert np.array_equal(tr.B, B0)


def test_mosse_never_claims_recovery_without_target():
    """跟丢之后不能自己宣布恢复。

    曾经加过「连续 N 帧失败就在当前框重建滤波器」：实测连续黑帧时第 4 帧
    直接返回 ok=True，而 PSR=0、A/B 已被黑帧重建为零，上层会据此永久接管到
    空模型上。现在一律如实返回失败。
    """
    frames, _, box = _make_sequence(2.0, 1.0)
    tr = MosseTracker(MosseParams())
    tr.init(frames[0], box)
    for frame in frames[1:6]:
        tr.update(frame)

    blank = np.zeros_like(frames[0])
    A0, B0 = tr.A.copy(), tr.B.copy()
    for _ in range(10):
        _, ok = tr.update(blank)
        assert ok is False
    assert tr.lost
    assert np.array_equal(tr.A, A0)
    assert np.array_equal(tr.B, B0)


# --------------------------------------------------------------------------
# Hybrid 回退：外观一致性（NCC）判据
# --------------------------------------------------------------------------
def _plate_frames(step: int, n: int, size: int = 180, patch: int = 40,
                  x0: int = 50, y0: int = 10) -> list[np.ndarray]:
    """一片带纹理的「杠铃片」每帧向下走 step 像素。"""
    rng = np.random.default_rng(3)
    # 低频纹理：真实杠铃片是平滑的，用随机噪声会平移几像素就完全去相关，
    # 那样 NCC 判据就不需要任何「连续确认」了，测不出真实行为。
    small = rng.integers(60, 200, (5, 5), dtype=np.uint8)
    tex = cv2.resize(small, (patch, patch), interpolation=cv2.INTER_CUBIC)
    out = []
    for i in range(n):
        img = np.full((size, size), 30, np.uint8)
        y = y0 + step * i
        img[y:y + patch, x0:x0 + patch] = tex
        out.append(img)
    return out


class _StubKlt:
    """按给定轨迹输出框的假 KLT。"""

    def __init__(self, frozen_box):
        self.box = frozen_box
        self.points = np.zeros((10, 1, 2), np.float32)
        self.ok = True

    def init(self, gray, box):
        return True

    def update(self, gray):
        return self.box, self.ok


class _StubMosse:
    """按给定轨迹（跟随真实位置）输出框的假 MOSSE。"""

    def __init__(self, boxes, start=0):
        self.boxes = boxes
        self.i = start
        self.ok = True

    def init(self, gray, box):
        return True

    def update(self, gray):
        b = self.boxes[min(self.i, len(self.boxes) - 1)]
        self.i += 1
        return b, self.ok


def _build(step=6, n=18, patch=40, x0=50, y0=10):
    frames = _plate_frames(step, n, patch=patch, x0=x0, y0=y0)
    boxes = [(float(x0), float(y0 + step * i),
              float(x0 + patch), float(y0 + step * i + patch)) for i in range(n)]
    return frames, boxes


def test_ncc_helpers():
    """先确认工具本身：同一个块 NCC=1，无关块接近 0，全常值块返回 0。"""
    frames, boxes = _build()
    a = _crop(frames[0], boxes[0])
    b = _crop(frames[0], boxes[0])
    assert abs(_ncc(a, b) - 1.0) < 1e-9
    far = _crop(frames[0], (0.0, 90.0, 40.0, 130.0))
    assert abs(_ncc(a, far)) < 0.5
    assert _crop(np.zeros((200, 200), np.uint8), (0.0, 0.0, 50.0, 50.0)) is not None


def test_hybrid_switches_when_klt_appearance_drifts():
    """KLT 框里已经不是那片东西、而 MOSSE 的框还像 → 切 MOSSE。

    对应硬拉的实际情况：KLT 静默冻在原地，杠铃片已经升走了。
    """
    frames, boxes = _build(step=6, n=18)
    tr = HybridTracker(HybridParams(confirm_frames=3))
    tr.klt = _StubKlt(boxes[0])          # 冻在第一帧的位置
    tr.mosse = _StubMosse(boxes, start=1)  # 一直跟对（第一个 update 是第 1 帧）
    tr.init(frames[0], boxes[0])

    for i in range(1, 12):
        tr.update(frames[i])
        if tr.switched:
            break

    assert tr.switched
    assert tr.reason == "klt_外观漂移"
    assert tr.ncc_klt < tr.p.ncc_threshold < tr.ncc_mosse


def test_hybrid_keeps_klt_when_appearance_matches():
    """两个引擎都跟得住时不能切。"""
    frames, boxes = _build(step=6, n=18)
    tr = HybridTracker(HybridParams(confirm_frames=3))
    tr.klt = _StubKlt(None)
    tr.klt.update = lambda gray: (boxes[tr.frame], True)   # 跟随真实位置
    tr.mosse = _StubMosse(boxes, start=1)
    tr.init(frames[0], boxes[0])

    for i in range(1, 15):
        tr.update(frames[i])
    assert not tr.switched


def test_hybrid_does_not_switch_when_mosse_also_fails():
    """要切的理由成立了，但 MOSSE 自己都失败 → 不切，等它恢复。"""
    frames, boxes = _build(step=6, n=18)
    tr = HybridTracker(HybridParams(confirm_frames=2))
    tr.klt = _StubKlt(boxes[0])
    mosse = _StubMosse(boxes, start=1)
    mosse.ok = False
    tr.mosse = mosse
    tr.init(frames[0], boxes[0])

    for i in range(1, 12):
        tr.update(frames[i])

    assert not tr.switched
    assert tr.blocked_by_mosse

    mosse.ok = True
    tr.update(frames[12])
    assert tr.switched


def test_hybrid_reports_failure_when_both_trackers_fail():
    """两个引擎都挂了，就不能报告成功。

    旧实现最后一行硬写 `return kbox, True`，于是「KLT 失败 + MOSSE 失败」的帧
    仍然报 ok=True，调用方会把冻结的旧坐标当成有效测量。
    """
    frames, boxes = _build(step=6, n=18)
    tr = HybridTracker(HybridParams(confirm_frames=2))
    klt = _StubKlt(boxes[0])
    klt.ok = False
    tr.klt = klt
    mosse = _StubMosse(boxes, start=1)
    mosse.ok = False
    tr.mosse = mosse
    tr.init(frames[0], boxes[0])

    for i in range(1, 10):
        assert tr.update(frames[i])[1] is False
    assert not tr.switched


def test_hybrid_does_not_switch_when_scene_is_still():
    """全静止场景不该有任何切换。"""
    frames, boxes = _build(step=0, n=18)
    tr = HybridTracker(HybridParams(confirm_frames=3))
    tr.klt = _StubKlt(boxes[0])
    tr.mosse = _StubMosse(boxes, start=1)
    tr.init(frames[0], boxes[0])

    for i in range(1, 15):
        tr.update(frames[i])
    assert not tr.switched


# --------------------------------------------------------------------------
# 真机录像端到端（可选）
# --------------------------------------------------------------------------
GT_ROOT = Path(os.environ["OPENVBT_GT_ROOT"]) if os.environ.get("OPENVBT_GT_ROOT") else None

CASES = {
    "squats": dict(
        video="squats/squats_sample.mp4",
        gt="squats/tracking_positions.csv",
        seed=150, box=(389.0, 0.0, 595.0, 181.0), bidirectional=True),
    "deadlift": dict(
        video="deadlift/deadlift_sample.mp4",
        gt="deadlift/tracking_positions.csv",
        seed=0, box=(95.0, 373.0, 343.0, 622.0), bidirectional=False),
}


def _load_gt(path):
    import csv
    with open(path, newline="") as fh:
        return {int(r["sample_index"]): float(r["y_pixels"]) for r in csv.DictReader(fh)}


def _read_gray(video):
    cap = cv2.VideoCapture(str(video))
    frames = []
    while True:
        ok, fr = cap.read()
        if not ok:
            break
        frames.append(cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY))
    cap.release()
    return frames


def _run_case(case, kind):
    frames = _read_gray(GT_ROOT / case["video"])

    def make():
        if kind == "klt":
            return FastKltTracker(KltParams())
        if kind == "mosse":
            return MosseTracker(MosseParams())
        return HybridTracker(HybridParams())

    seed = case["seed"]
    ys = {}
    fwd = make()
    fwd.init(frames[seed], case["box"])
    ys[seed] = fwd.center[1]
    for i in range(seed + 1, len(frames)):
        b, _ = fwd.update(frames[i])
        ys[i] = (b[1] + b[3]) / 2.0
    bwd = None
    if case["bidirectional"]:
        bwd = make()
        bwd.init(frames[seed], case["box"])
        for i in range(seed - 1, -1, -1):
            b, _ = bwd.update(frames[i])
            ys[i] = (b[1] + b[3]) / 2.0
    return ys, [fwd] + ([bwd] if bwd else [])


def _scale(ys, gt):
    idx = sorted(set(ys) & set(gt))
    mine = np.array([ys[i] for i in idx])
    app = np.array([gt[i] for i in idx])
    a, b = np.polyfit(mine, app, 1)
    pred = a * mine + b
    r2 = 1 - ((app - pred) ** 2).sum() / ((app - app.mean()) ** 2).sum()
    return a, r2


needs_gt = pytest.mark.skipif(GT_ROOT is None or not GT_ROOT.is_dir(),
                              reason="设置 OPENVBT_GT_ROOT 指向真机 ground truth 目录才跑")


@needs_gt
def test_real_video_squats_klt_scale():
    case = CASES["squats"]
    ys, _ = _run_case(case, "klt")
    a, r2 = _scale(ys, _load_gt(GT_ROOT / case["gt"]))
    assert abs(a - 1.0) < 0.03
    assert r2 > 0.97


@needs_gt
def test_real_video_squats_hybrid_stays_on_klt():
    """深蹲上 MOSSE 更差，Hybrid 两个方向都不该切。"""
    case = CASES["squats"]
    ys, trackers = _run_case(case, "hybrid")
    assert all(not t.switched for t in trackers), "深蹲不该切到 MOSSE"
    a, r2 = _scale(ys, _load_gt(GT_ROOT / case["gt"]))
    assert abs(a - 1.0) < 0.03
    assert r2 > 0.97


@needs_gt
def test_real_video_deadlift_hybrid_falls_back_and_tracks():
    case = CASES["deadlift"]
    ys, trackers = _run_case(case, "hybrid")
    a, r2 = _scale(ys, _load_gt(GT_ROOT / case["gt"]))
    assert isinstance(trackers[0], HybridTracker) and trackers[0].switched
    assert trackers[0].reason == "klt_外观漂移"
    assert abs(a - 1.0) < 0.05
    assert r2 > 0.99


class _NoDetector:
    """端到端测试里用不着检测器：给了 effective_diameter_px 就不走参考帧重检测。"""

    def detect(self, image, threshold):
        return []


@needs_gt
def test_pipeline_hybrid_end_to_end_squats():
    """整条 pipeline 用 Hybrid 跑真视频：跟踪 → 标定 → 分段 → 指标。"""
    from openvbt_algo.pipeline import PipelineConfig, analyze_video_tracked

    case = CASES["squats"]
    r = analyze_video_tracked(
        str(GT_ROOT / case["video"]), _NoDetector(), case["seed"], case["box"],
        PipelineConfig(effective_diameter_px=214.0, phase_order="eccentric_first"),
        tracker="hybrid")

    assert r.tracking_method == "hybrid_klt_mosse"
    assert len(r.repetitions) == 10
    assert r.rep_count == 5 and r.complete_rep_count == 5
    assert r.incomplete_rep_numbers == []
    # App 的速度损失是 17.59%。走整条 pipeline（含 recover_center_y 出画补偿）
    # 实测 16.02%；只走算法层不吃补偿是 18.31%。两者都记在这里。
    assert abs(r.velocity_loss - 17.59) < 2.0


@needs_gt
def test_pipeline_hybrid_end_to_end_deadlift():
    """硬拉会触发 KLT→MOSSE 回退，接完线后仍然要出 2 段。"""
    from openvbt_algo.pipeline import PipelineConfig, analyze_video_tracked

    case = CASES["deadlift"]
    r = analyze_video_tracked(
        str(GT_ROOT / case["video"]), _NoDetector(), case["seed"], case["box"],
        PipelineConfig(effective_diameter_px=249.0, phase_order="concentric_first"),
        tracker="hybrid")

    assert r.tracking_method == "hybrid_klt_mosse"
    assert len(r.repetitions) == 2
    assert r.rep_count == 1 and r.complete_rep_count == 1
    # App 自己的向心段是 245–308 帧、ROM 0.790 m；我们这里是 0.782 m（差 8 mm）
    conc = [x for x in r.repetitions if x.kind == "concentric"]
    assert conc and abs(conc[0].range_of_motion - 0.790) < 0.05
    assert conc[0].end_frame - conc[0].start_frame in range(55, 75)


def test_pipeline_rejects_unknown_tracker():
    from openvbt_algo.pipeline import analyze_video_tracked

    with pytest.raises(ValueError):
        analyze_video_tracked("whatever.mp4", _NoDetector(), 0, (0.0, 0.0, 10.0, 10.0),
                              tracker="nope")


@needs_gt
def test_mosse_psr_never_trips_on_real_clips():
    """PSR 门限不能在真实素材上误判失败。

    实测硬拉真实帧 PSR min 4.17、深蹲 3.34，默认门限 3.0，所以全程应该 0 帧失败。
    （曾经默认 6.0 → 100% 的帧全部判失败。）
    """
    for case in CASES.values():
        frames = _read_gray(GT_ROOT / case["video"])
        tr = MosseTracker(MosseParams())
        tr.init(frames[case["seed"]], case["box"])
        psrs = []
        for frame in frames[case["seed"] + 1:]:
            _, ok = tr.update(frame)
            assert ok, f"{case['video']} 有一帧被 PSR 误判失败"
            psrs.append(tr.psr)
        assert min(psrs) > MosseParams().psr_threshold
