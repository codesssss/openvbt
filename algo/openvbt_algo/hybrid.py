"""
HybridTracker —— KLT 主跟踪 + MOSSE 回退（历史独立近似）

跟踪管线组合策略：
    FastKltTracker 负责主跟踪；
    跟踪失败时打一行 "Tracking failed. Switching to MOSSE tracker."
    然后由 cv2::legacy::tracking::TrackerMOSSE 接管。

## 实测为什么必须两个

    深蹲片（白/彩片贴满框，纹理强）
        KLT   : a=1.0117  R²=0.9847  y 残差中位 14.3 px
        MOSSE : a=0.9038  R²=0.8923  （反向那趟直接跑到画面外，NCC=-1）
    → KLT 明显更好

    硬拉片（黑胶片，框里混入地板和阴影）
        KLT   : a=3.5597  R²=0.8132  框在第 260 帧静默冻死
        MOSSE : a=1.0173  R²=0.9992  y 残差中位 0.7 px
    → KLT 崩，MOSSE 稳

KLT 的失败是**静默**的：update() 仍然返回 True，但位移中位数被框内的静态背景点
稀释掉了（地板不动、片子动 → 中位数趋近 0），框冻在原地。

## 判据为什么最终用「外观一致性（NCC）」

试过三代判据，前两代都有反例，记在这里免得再走一遍：

1. **瞬时比较**「连续 2 帧 |dy_klt| < 0.3|dy_mosse|」
   深蹲在上下转折点会短暂近乎不动，两帧就够触发误切。

2. **滑动窗口累计比较**「12 帧内 sum|dy_klt| < 0.3·sum|dy_mosse| 且 KLT 位置跨度
   < 5 px」
   仍然误切。根因是这类判据只能看出「两者不一致」，分不清谁错：
   硬拉是「KLT 冻住、MOSSE 对」，深蹲反向是「KLT 对、MOSSE 跑飞」，
   两者在位移比值上长得一样。

3. **外观一致性**（现在用的）：拿种子帧的杠铃片当模板，每帧在各自的框里取同样
   大小的块，缩到 48×48 算归一化互相关 NCC。
      硬拉 260 帧之后：KLT 掉到 0.06~0.42，MOSSE 保持 0.47~0.89  → 换 MOSSE
      深蹲反向全程：KLT 0.64~0.99，MOSSE 0.30 甚至 -1.0（跑出画面）→ 留 KLT
   判据直接问「你这个框里现在还是不是那片杠铃片」，这是唯一有物理含义的问法。

## 其它设计约束

· 两个跟踪器并行从种子帧起步、各自维护位置，所以切换那一刻 MOSSE 的轨迹
  没有被 KLT 的错误污染，直接接管即可。
· 切换后保持 MOSSE 跟踪至该方向结束，避免频繁抖动切换。
  已验证的新控制器见 reference_tracking.py。
· MOSSE 自己判定失败时**不切过去**，继续用 KLT，只置 `blocked_by_mosse`，
  等 MOSSE 恢复的下一帧再切。
· 本帧没切成就把 KLT 的结果交出去，**KLT 自己报的成功与否原样透传**：
  硬写 True 会让「KLT 失败 + MOSSE 失败」的帧也报告成功，调用方会把冻结的
  旧坐标当成有效测量。
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from .fastklt import FastKltTracker, KltParams
from .mosse import MosseParams, MosseTracker

Box = tuple[float, float, float, float]
PATCH = 48


def _crop(gray: np.ndarray, box: Box) -> np.ndarray | None:
    """按框取块并缩放到 PATCH×PATCH；框大部分出画时返回 None。"""
    x1, y1, x2, y2 = [int(round(v)) for v in box]
    h, w = gray.shape[:2]
    x1, y1 = max(0, x1), max(0, y1)
    x2, y2 = min(w, x2), min(h, y2)
    if x2 - x1 < 6 or y2 - y1 < 6:
        return None
    return cv2.resize(gray[y1:y2, x1:x2], (PATCH, PATCH)).astype(np.float32)


def _ncc(a: np.ndarray, b: np.ndarray) -> float:
    """归一化互相关，范围 [-1, 1]。"""
    a = a - a.mean()
    b = b - b.mean()
    d = float(np.sqrt((a * a).sum() * (b * b).sum()))
    return float((a * b).sum() / d) if d > 1e-9 else 0.0


@dataclass
class HybridParams:
    klt: KltParams | None = None
    mosse: MosseParams | None = None
    # KLT 框里的外观与模板的 NCC 低于这个值 → 疑似跟丢
    ncc_threshold: float = 0.45
    # 还必须比 MOSSE 的 NCC 高出这么多，才认为「换过去确实更好」
    ncc_margin: float = 0.15
    # 需要连续满足几帧才切
    confirm_frames: int = 3
    # 存活点数跌破初始值的这个比例 → 视为外观失配。
    # 默认关闭：深蹲反向跟踪到第 22 帧点数就会自然掉到 60% 以下（片子出画、
    # 角点被淘汰），而那时 KLT 依然准（a=1.0117）。
    inlier_ratio: float | None = None


class HybridTracker:
    """KLT + MOSSE 双引擎；对外接口与 FastKltTracker 一致。"""

    def __init__(self, params: HybridParams | None = None):
        self.p = params or HybridParams()
        self.klt = FastKltTracker(self.p.klt or KltParams())
        self.mosse = MosseTracker(self.p.mosse or MosseParams())
        self.box: Box | None = None
        self.switched = False
        self.switch_frame: int | None = None
        self.frame = -1
        self.reason: str | None = None
        self.blocked_by_mosse = False
        self.ncc_klt: float = 1.0
        self.ncc_mosse: float = 1.0
        self._template: np.ndarray | None = None
        self._init_inliers = 0
        self._strikes = 0

    # ------------------------------------------------------------------
    @property
    def center(self) -> tuple[float, float] | None:
        if self.box is None:
            return None
        return ((self.box[0] + self.box[2]) / 2.0, (self.box[1] + self.box[3]) / 2.0)

    # ------------------------------------------------------------------
    def init(self, gray: np.ndarray, box: Box) -> bool:
        self.frame = 0
        ok_klt = self.klt.init(gray, box)
        self.mosse.init(gray, box)
        self.box = box
        self.switched = False
        self.switch_frame = None
        self.reason = None
        self.blocked_by_mosse = False
        self.ncc_klt = 1.0
        self.ncc_mosse = 1.0
        self._strikes = 0
        self._init_inliers = 0 if self.klt.points is None else len(self.klt.points)
        self._template = _crop(gray, box)
        if not ok_klt:
            self.switched = True
            self.switch_frame = 0
            self.reason = "klt_init_failed"
        return True

    # ------------------------------------------------------------------
    def update(self, gray: np.ndarray) -> tuple[Box, bool]:
        self.frame += 1

        if self.switched:
            mbox, mok = self.mosse.update(gray)
            self.box = mbox
            return mbox, mok

        kbox, kok = self.klt.update(gray)
        mbox, mok = self.mosse.update(gray)

        ck = _crop(gray, kbox)
        cm = _crop(gray, mbox)
        self.ncc_klt = _ncc(self._template, ck) if (ck is not None and self._template is not None) else -1.0
        self.ncc_mosse = _ncc(self._template, cm) if (cm is not None and self._template is not None) else -1.0

        bad: str | None = None
        if not kok or self.klt.points is None:
            bad = "klt_tracking_failed"
        else:
            n_in = len(self.klt.points)
            if (self.p.inlier_ratio is not None and self._init_inliers
                    and n_in < self._init_inliers * self.p.inlier_ratio):
                bad = "klt_点数失配"
            elif (self.ncc_klt < self.p.ncc_threshold
                  and self.ncc_mosse > self.ncc_klt + self.p.ncc_margin):
                # 框里已经不是那片杠铃片了，而 MOSSE 的框还像
                bad = "klt_外观漂移"

        if bad is None:
            self._strikes = 0
            self.box = kbox
            return kbox, True

        self._strikes += 1
        if self._strikes >= self.p.confirm_frames and mok:
            self.switched = True
            self.switch_frame = self.frame
            self.reason = bad
            self.blocked_by_mosse = False
            self.box = mbox
            return mbox, True
        if self._strikes >= self.p.confirm_frames:
            # MOSSE 自己也判定失败 → 不切过去（切了只会更糟），继续用 KLT。
            # 保留待命，等 MOSSE 恢复的下一帧立刻切。
            self.blocked_by_mosse = True
            self._strikes = self.p.confirm_frames - 1
        self.box = kbox
        return kbox, bool(kok)
