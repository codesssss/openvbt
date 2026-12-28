"""
杠铃片模板跟踪器 —— 对应「确认种子框 → 逐帧跟踪 → 周期检测校验」流程

工作流：
  1. 在预览帧上由检测器推荐候选片或用户手动框选种子（seed）；
  2. 逐帧使用模板匹配与刚性位移估计跟踪杠铃片中心；
  3. 仅在偏移较大或边界重入画时按需触发检测器辅助校正。
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

Box = tuple[float, float, float, float]   # x1, y1, x2, y2


def box_iou(a: Box, b: Box) -> float:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
    inter = iw * ih
    ua = (ax2 - ax1) * (ay2 - ay1) + (bx2 - bx1) * (by2 - by1) - inter
    return inter / ua if ua > 0 else 0.0


def contains(outer: Box, inner: Box, tol: float = 0.0) -> bool:
    """inner 是否基本落在 outer 内（对应 "new bbox not contained in old bbox" 判断）。"""
    ox1, oy1, ox2, oy2 = outer
    ix1, iy1, ix2, iy2 = inner
    mx, my = (ox2 - ox1) * tol, (oy2 - oy1) * tol
    return ix1 >= ox1 - mx and iy1 >= oy1 - my and ix2 <= ox2 + mx and iy2 <= oy2 + my


@dataclass
class TrackState:
    frame: int
    box: Box
    score: float
    source: str          # "template" | "detector" | "seed"


class PlateTracker:
    """
    模板匹配跟踪 + 检测器校正。

    search_margin : 搜索窗相对框尺寸的外扩比例
    min_score     : 低于此分数认为跟踪丢失
    update_score  : 高于此分数才更新模板（防止漂移）
    scales        : 多尺度搜索（应对轻微远近变化）
    """

    def __init__(self, search_margin: float = 0.40, min_score: float = 0.30,
                 update_score: float = 2.0, scales: tuple[float, ...] = (1.0,),
                 ema: float = 0.25, strong_score: float = 0.90,
                 lost_patience: int = 6):
        # 注意 update_score 默认 2.0 = 永不自动更新模板。
        # 实测：每帧 EMA 更新模板会让它漂到静态背景上（与检测器 IoU 从 0.895 掉到 0.152）。
        # 模板只在「检测器接管」时刷新，对应 App 的 "new bbox not contained in old bbox"。
        self.search_margin = search_margin
        self.min_score = min_score
        self.update_score = update_score
        self.scales = scales          # 默认单尺度：多尺度会让框尺寸抖动，进而带歪中心
        self.ema = ema
        self.strong_score = strong_score
        self.lost_patience = lost_patience
        self.lost_streak = 0
        self.template: np.ndarray | None = None
        self.box: Box | None = None
        self.gray_template: np.ndarray | None = None

    # ---------------- 初始化 ----------------
    def seed(self, frame_rgb: np.ndarray, box: Box) -> None:
        """用用户确认（或检测器给出）的框初始化模板。"""
        x1, y1, x2, y2 = [int(round(v)) for v in box]
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(frame_rgb.shape[1], x2), min(frame_rgb.shape[0], y2)
        if x2 - x1 < 8 or y2 - y1 < 8:
            raise ValueError("种子框太小")
        crop = frame_rgb[y1:y2, x1:x2]
        self.template = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY).astype(np.float32)
        self.box = (float(x1), float(y1), float(x2), float(y2))

    # ---------------- 单帧跟踪 ----------------
    def _match(self, gray: np.ndarray) -> tuple[Box, float]:
        assert self.box is not None and self.template is not None
        H, W = gray.shape
        x1, y1, x2, y2 = self.box
        w, h = x2 - x1, y2 - y1

        # 搜索窗
        mx, my = w * self.search_margin, h * self.search_margin
        sx1 = int(max(0, x1 - mx)); sy1 = int(max(0, y1 - my))
        sx2 = int(min(W, x2 + mx)); sy2 = int(min(H, y2 + my))
        search = gray[sy1:sy2, sx1:sx2]
        if search.shape[0] <= 4 or search.shape[1] <= 4:
            return self.box, 0.0

        best = (-1.0, self.box)
        for s in self.scales:
            tw, th = int(round(w * s)), int(round(h * s))
            if tw < 8 or th < 8 or tw >= search.shape[1] or th >= search.shape[0]:
                continue
            tpl = cv2.resize(self.template, (tw, th), interpolation=cv2.INTER_AREA)
            res = cv2.matchTemplate(search, tpl, cv2.TM_CCOEFF_NORMED)
            _, mxv, _, mxloc = cv2.minMaxLoc(res)
            if mxv > best[0]:
                # 亚像素：在相关峰 3x3 邻域上做抛物线拟合
                px, py = mxloc
                subx, suby = 0.0, 0.0
                if 0 < px < res.shape[1] - 1:
                    l, c, r = res[py, px - 1], res[py, px], res[py, px + 1]
                    den = (l - 2 * c + r)
                    if abs(den) > 1e-9:
                        subx = 0.5 * (l - r) / den
                if 0 < py < res.shape[0] - 1:
                    u, c2, d = res[py - 1, px], res[py, px], res[py + 1, px]
                    den = (u - 2 * c2 + d)
                    if abs(den) > 1e-9:
                        suby = 0.5 * (u - d) / den
                bx1 = sx1 + mxloc[0] + float(np.clip(subx, -0.5, 0.5))
                by1 = sy1 + mxloc[1] + float(np.clip(suby, -0.5, 0.5))
                best = (float(mxv), (float(bx1), float(by1),
                                     float(bx1 + tw), float(by1 + th)))
        return best[1], best[0]

    def _refresh_template(self, gray: np.ndarray, box: Box) -> None:
        """用给定框重新裁模板（只在检测器校正时调用）。"""
        x1, y1, x2, y2 = [int(round(v)) for v in box]
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(gray.shape[1], x2), min(gray.shape[0], y2)
        if x2 - x1 > 8 and y2 - y1 > 8:
            self.template = gray[y1:y2, x1:x2].astype(np.float32)

    def update(self, frame_rgb: np.ndarray, detector=None,
               detector_threshold: float = 0.75) -> TrackState | None:
        """
        返回本帧的跟踪结果。

        逻辑对应 App：
          - 先用模板跟踪
          - 若跟踪分数低，或检测器给出的新框「不包含在旧框里」→ 用检测器接管
        """
        if self.template is None or self.box is None:
            raise RuntimeError("先调用 seed()")

        gray = cv2.cvtColor(frame_rgb, cv2.COLOR_RGB2GRAY).astype(np.float32)
        box, score = self._match(gray)
        source = "template"

        self.lost_streak = 0 if score >= self.min_score else self.lost_streak + 1

        # 检测器校正
        # 不能一「不包含」就接管：检测器在片尾会把框放到 497，而跟踪在 514，
        # 直接接管会跳 17~115 px，造出 2 m/s 的假速度段。
        # 只在连续跟丢 lost_patience 帧、或检测器非常自信(>=strong_score)且框明显不符时才接管。
        if detector is not None:
            dets = detector.detect(frame_rgb, detector_threshold)
            if dets:
                d = dets[0]
                dbox = d.box
                take = (self.lost_streak >= self.lost_patience) or \
                       (d.score >= self.strong_score and not contains(self.box, dbox, tol=0.15))
                if take:
                    box, score, source = dbox, d.score, "detector"
                    self.lost_streak = 0
                    # 检测器接管时刷新模板（这是唯一允许换模板的时机）
                    self._refresh_template(gray, box)

        self.box = box

        # 更新模板（只在跟踪可靠且未被检测器接管时）
        if source == "template" and score >= self.update_score:
            x1, y1, x2, y2 = [int(round(v)) for v in box]
            x1, y1 = max(0, x1), max(0, y1)
            x2, y2 = min(gray.shape[1], x2), min(gray.shape[0], y2)
            if x2 - x1 > 8 and y2 - y1 > 8:
                crop = gray[y1:y2, x1:x2]
                if crop.shape == self.template.shape:
                    self.template = ((1 - self.ema) * self.template +
                                     self.ema * crop).astype(np.float32)
                else:
                    self.template = cv2.resize(crop, (self.template.shape[1],
                                                      self.template.shape[0])).astype(np.float32)

        return TrackState(frame=-1, box=box, score=score, source=source)

    @property
    def lost(self) -> bool:
        return self.box is None


class FlowPlateTracker:
    """
    光流跟踪器（Lucas-Kanade）。

    为什么不用模板匹配：
      模板是从种子帧裁的一块，里面除了杠铃片还有背景（腿、地板）。
      片一动，背景对不上，相关峰就滑走 —— 表现为质心抖动和框尺寸乱跳。
      实测模板匹配在运动段 cy 抖动 σ=8.4 px、框宽在 239~281 之间变。

    光流只跟「框内特征点」，天然是亚像素的，而且不会因为背景失配而漂。

    参数：
      max_features  每帧维护的特征点数
      min_inliers   少于这个数就认为跟丢，交给检测器
      fb_thresh     前后向一致性阈值（像素），过滤错误匹配
      reseed_every  每隔多少帧重新提取特征（防止特征漂尽）
    """

    def __init__(self, max_features: int = 120, min_inliers: int = 12,
                 fb_thresh: float = 1.5, reseed_every: int = 30,
                 win: int = 21, levels: int = 3,
                 refine_center: bool = True,
                 lost_patience: int = 6, strong_score: float = 0.90):
        self.max_features = max_features
        self.min_inliers = min_inliers
        self.fb_thresh = fb_thresh
        self.reseed_every = reseed_every
        self.win = win
        self.levels = levels

        self.refine_center = refine_center
        self.lost_patience = lost_patience
        self.strong_score = strong_score
        self.center_offset: tuple[float, float] = (0.0, 0.0)
        self.lost_streak = 0
        self.box: Box | None = None
        self.prev_gray: np.ndarray | None = None
        self.pts: np.ndarray | None = None
        self.since_seed = 0

    # ---------------- 初始化 ----------------
    def seed(self, frame_rgb: np.ndarray, box: Box) -> None:
        self.box = tuple(float(v) for v in box)
        self.prev_gray = cv2.cvtColor(frame_rgb, cv2.COLOR_RGB2GRAY)
        if self.refine_center:
            self.center_offset = self._hough_offset(frame_rgb, self.box)
        self._detect_features()

    def _hough_offset(self, frame_rgb: np.ndarray, box: Box) -> tuple[float, float]:
        """
        用霍夫圆找杠铃片的几何圆心，返回「圆心 - 框心」的偏移。

        只在种子帧算一次，之后保持不变 —— 因为光流跟踪是刚性平移，
        偏移恒定就不会影响速度/ROM（差分时抵消），只影响画出来的绝对位置。

        实测样片静止段：偏移 +23.7 px，σ 仅 1.2 px，非常稳定。
        """
        gray = cv2.cvtColor(frame_rgb, cv2.COLOR_RGB2GRAY)
        gray = cv2.medianBlur(gray, 5)
        bx, by = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        r = (box[2] - box[0]) / 2
        c = cv2.HoughCircles(gray, cv2.HOUGH_GRADIENT, dp=1.2, minDist=r,
                             param1=120, param2=55,
                             minRadius=int(r * 0.85), maxRadius=int(r * 1.15))
        if c is None:
            return (0.0, 0.0)
        c = c[0]
        d = np.hypot(c[:, 0] - bx, c[:, 1] - by)
        k = int(np.argmin(d))
        if d[k] > r * 0.6:
            return (0.0, 0.0)
        return (float(c[k][0] - bx), float(c[k][1] - by))

    @property
    def point(self) -> tuple[float, float]:
        """当前用于计算速度的点（框心 + 圆心校正）。"""
        assert self.box is not None
        return ((self.box[0] + self.box[2]) / 2 + self.center_offset[0],
                (self.box[1] + self.box[3]) / 2 + self.center_offset[1])

    def _detect_features(self) -> None:
        assert self.box is not None and self.prev_gray is not None
        H, W = self.prev_gray.shape
        x1, y1, x2, y2 = [int(round(v)) for v in self.box]
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(W, x2), min(H, y2)
        mask = np.zeros_like(self.prev_gray)
        # 只取框内靠中间的区域，避开边缘背景
        mx = int((x2 - x1) * 0.10); my = int((y2 - y1) * 0.10)
        mask[y1 + my:y2 - my, x1 + mx:x2 - mx] = 255
        pts = cv2.goodFeaturesToTrack(
            self.prev_gray, maxCorners=self.max_features, qualityLevel=0.01,
            minDistance=5, mask=mask, blockSize=7)
        self.pts = pts
        self.since_seed = 0

    # ---------------- 单帧 ----------------
    def update(self, frame_rgb: np.ndarray, detector=None,
               detector_threshold: float = 0.75) -> TrackState | None:
        if self.box is None or self.prev_gray is None:
            raise RuntimeError("先调用 seed()")

        gray = cv2.cvtColor(frame_rgb, cv2.COLOR_RGB2GRAY)
        moved = False

        if self.pts is not None and len(self.pts) >= self.min_inliers:
            p1, st, _ = cv2.calcOpticalFlowPyrLK(
                self.prev_gray, gray, self.pts, None,
                winSize=(self.win, self.win), maxLevel=self.levels,
                criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 30, 0.01))
            # 前后向一致性检查
            p0r, st2, _ = cv2.calcOpticalFlowPyrLK(
                gray, self.prev_gray, p1, None,
                winSize=(self.win, self.win), maxLevel=self.levels,
                criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 30, 0.01))
            fb = np.linalg.norm((self.pts - p0r).reshape(-1, 2), axis=1)
            ok = (st.reshape(-1) == 1) & (st2.reshape(-1) == 1) & (fb < self.fb_thresh)
            good0 = self.pts.reshape(-1, 2)[ok]
            good1 = p1.reshape(-1, 2)[ok]
            if len(good1) >= self.min_inliers:
                d = good1 - good0
                med = np.median(d, axis=0)
                # 用中位绝对偏差剔掉离群点，再取一次中位数
                mad = np.median(np.abs(d - med), axis=0) + 1e-6
                keep = (np.abs(d[:, 0] - med[0]) < 4 * mad[0]) & \
                       (np.abs(d[:, 1] - med[1]) < 4 * mad[1])
                if keep.sum() >= self.min_inliers:
                    med = np.median(d[keep], axis=0)
                dx, dy = float(med[0]), float(med[1])
                x1, y1, x2, y2 = self.box
                self.box = (x1 + dx, y1 + dy, x2 + dx, y2 + dy)
                self.pts = good1[keep].reshape(-1, 1, 2).astype(np.float32)
                moved = True

        self.lost_streak = 0 if moved else self.lost_streak + 1
        score = 1.0 if moved else 0.0
        source = "flow" if moved else "hold"

        # ---- 检测器校正 ----
        # 关键：不能一跟丢就交给检测器。物体静止时光流会给出 0 位移，
        # 偶发几帧"没跟到"是正常的，此时交给检测器会造成大跳变
        # （实测样片：382 → 496，凭空造出 1.94 m/s 的假段）。
        # 规则：
        #   1) 连续丢失 >= lost_patience 帧 → 接管
        #   2) 检测器非常自信(>= strong_score) 且新框明显不在旧框内 → 接管
        if detector is not None:
            dets = detector.detect(frame_rgb, detector_threshold)
            if dets:
                d = dets[0]
                take = (self.lost_streak >= self.lost_patience) or \
                       (d.score >= self.strong_score and not contains(self.box, d.box, tol=0.15))
                if take:
                    self.box = d.box
                    score, source = d.score, "detector"
                    self.lost_streak = 0
                    self.prev_gray = gray
                    self._detect_features()
                    return TrackState(-1, self.box, score, source)

        self.prev_gray = gray
        self.since_seed += 1
        if self.since_seed >= self.reseed_every or self.lost_streak > 0:
            self._detect_features()

        return TrackState(-1, self.box, score, source)
