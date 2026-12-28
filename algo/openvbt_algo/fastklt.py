"""
FastKltTracker —— 面向现有应用的独立光流跟踪近似

注意：下述符号是最初调研记录，不代表实现逐行等价。当前代码实际使用
网格 Shi–Tomasi（goodFeaturesToTrack）特征提取 + 金字塔 LK 光流 + 中位刚性平移，
配套 MOSSE 相关滤波回退器见 opencv_mosse.py / mosse.py。

依据 `libnative_opencv.so` 的符号表（C++ console 类，导出符号完整）：

    FastKltTracker::init(cv::Mat const&, cv::Rect const&)
    FastKltTracker::update(cv::Mat const&, cv::Rect<double>&)
    FastKltTracker::detectGridFASTpoints(cv::Mat, cv::Rect)
    FastKltTracker::keepStrongest(int, vector<KeyPoint>&)
    FastKltTracker::shrinkRect(cv::Rect<int> const&)
    FastKltTracker::track(Mat const&, Mat const&, vector<Point2f>&, vector<Point2f>&)
    FastKltTracker::boundingRect2d(vector<Point2f> const&)
    FastKltTracker::findIntersection(cv::Rect<double> const&)

以及回退：
    cv::legacy::tracking::TrackerMOSSE
    cv::tracking::impl::MosseImpl
    日志串 "Tracking failed. Switching to MOSSE tracker."

流程还原：
  1. init：把确认框内**网格化**采样 FAST 角点，`keepStrongest` 留最强的 N 个
  2. update：金字塔 LK 光流把点从前一帧跟到当前帧
  3. boundingRect2d：用追踪后的点重算外接矩形 → **框会跟着缩放，不是刚性平移**
     （这一点是我上一版跟不上的根本原因：旧实现锁死框尺寸）
  4. findIntersection：与画面求交，防越界
  5. 点数不够 → 判失败 → 切 MOSSE

关键区别（相对于我之前的 FlowPlateTracker）：
  旧：框整体平移，尺寸恒定
  新：每帧由追踪点重算外框，允许缩放/轻微变形
"""
from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

Box = tuple[float, float, float, float]


def _clip_rect(r: Box, w: int, h: int) -> Box:
    x1, y1, x2, y2 = r
    x1 = max(0.0, min(float(w - 1), x1))
    y1 = max(0.0, min(float(h - 1), y1))
    x2 = max(x1 + 1.0, min(float(w), x2))
    y2 = max(y1 + 1.0, min(float(h), y2))
    return (x1, y1, x2, y2)


def find_intersection(rect: Box, width: int, height: int,
                      previous: Box | None = None) -> Box:
    """
    对应 `findIntersection`：框与画面求交。

    完全出画时退回到上一帧的框（避免直接崩掉）。
    """
    x1, y1, x2, y2 = rect
    ix1, iy1 = max(0.0, x1), max(0.0, y1)
    ix2, iy2 = min(float(width), x2), min(float(height), y2)
    if ix2 - ix1 < 2.0 or iy2 - iy1 < 2.0:
        return previous if previous is not None else _clip_rect(rect, width, height)
    return (ix1, iy1, ix2, iy2)


def bounding_rect_2d(points: np.ndarray) -> Box:
    """对应 `boundingRect2d`：点集的外接矩形。"""
    xs = points[:, 0]
    ys = points[:, 1]
    return (float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max()))


@dataclass
class KltParams:
    max_corners: int = 100          # keepStrongest 的 N
    grid: tuple[int, int] = (4, 4)  # detectGridFASTpoints 的网格
    quality: float = 0.01           # FAST 响应阈值比例
    min_distance: float = 5.0
    block_size: int = 7
    win: tuple[int, int] = (21, 21)  # LK 窗口
    max_level: int = 3
    fb_thresh: float = 1.5           # 前后向一致性阈值（像素）
    min_points: int = 8              # 少于此数判失败
    margin_ratio: float | None = None  # None = 初始化时自动学习「框 / 点云」比例


class FastKltTracker:
    """
    Python 版 FastKltTracker。

    `update()` 用追踪点位移的中位数平移固定大小的框。
    """

    def __init__(self, params: KltParams | None = None):
        self.p = params or KltParams()
        self.prev_gray: np.ndarray | None = None
        self.points: np.ndarray | None = None      # Nx2 float32
        self.box: Box | None = None
        self._ratio: tuple[float, float] | None = self.p.margin_ratio
        self.failed = False

    # ---------------- 特征提取 ----------------
    def detect_grid_fast_points(self, gray: np.ndarray, box: Box) -> np.ndarray | None:
        """在框内按网格采样角点（对应 detectGridFASTpoints）。"""
        H, W = gray.shape
        x1, y1, x2, y2 = [int(round(v)) for v in box]
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(W, x2), min(H, y2)
        if x2 - x1 < 8 or y2 - y1 < 8:
            return None
        gw, gh = self.p.grid
        cells: list[np.ndarray] = []
        cw = max(1, (x2 - x1) // gw)
        ch = max(1, (y2 - y1) // gh)
        for gy in range(gh):
            for gx in range(gw):
                cx1 = x1 + gx * cw
                cy1 = y1 + gy * ch
                cx2 = x2 if gx == gw - 1 else cx1 + cw
                cy2 = y2 if gy == gh - 1 else cy1 + ch
                if cx2 - cx1 < 5 or cy2 - cy1 < 5:
                    continue
                roi = gray[cy1:cy2, cx1:cx2]
                pts = cv2.goodFeaturesToTrack(
                    roi, maxCorners=max(4, self.p.max_corners // (gw * gh)),
                    qualityLevel=self.p.quality, minDistance=self.p.min_distance,
                    blockSize=self.p.block_size, useHarrisDetector=False)
                if pts is None:
                    continue
                pts = pts.reshape(-1, 2).astype(np.float32)
                pts[:, 0] += cx1
                pts[:, 1] += cy1
                cells.append(pts)
        if not cells:
            return None
        return np.concatenate(cells, axis=0)

    @staticmethod
    def keep_strongest(points: np.ndarray, gray: np.ndarray, n: int) -> np.ndarray:
        """按角点响应强度保留前 n 个（对应 keepStrongest）。"""
        if len(points) <= n:
            return points
        # 用局部梯度能量近似响应强度
        scores = []
        h, w = gray.shape
        for x, y in points:
            xi, yi = int(round(x)), int(round(y))
            xi = min(max(xi, 1), w - 2)
            yi = min(max(yi, 1), h - 2)
            patch = gray[yi - 1:yi + 2, xi - 1:xi + 2]
            scores.append(float(np.abs(patch - patch.mean()).sum()))
        idx = np.argsort(scores)[::-1][:n]
        return points[idx]

    # ---------------- 初始化 ----------------
    def init(self, gray: np.ndarray, box: Box) -> bool:
        self.prev_gray = gray.copy()
        self.box = box
        pts = self.detect_grid_fast_points(gray, box)
        if pts is None or len(pts) < self.p.min_points:
            self.failed = True
            self.points = None
            return False
        pts = self.keep_strongest(pts, gray, self.p.max_corners)
        self.points = pts.reshape(-1, 1, 2).astype(np.float32)
        if self._ratio is None:
            # 学习「框尺寸 / 点云跨度」的比例，之后每帧按同样比例复原外框
            bb = bounding_rect_2d(pts)
            bw, bh = box[2] - box[0], box[3] - box[1]
            sw, sh = max(bb[2] - bb[0], 1e-3), max(bb[3] - bb[1], 1e-3)
            self._ratio = (bw / sw, bh / sh)
        self.failed = False
        return True

    # ---------------- 单帧更新 ----------------
    def update(self, gray: np.ndarray) -> tuple[Box, bool]:
        """
        返回 (新框, 是否成功)。失败时框保持不变，调用方应切 MOSSE。
        """
        if self.points is None or self.prev_gray is None or self.box is None:
            self.failed = True
            return self.box if self.box else (0.0, 0.0, 1.0, 1.0), False

        h, w = gray.shape

        # 金字塔 LK 光流（对应 track）
        p1, st1, _ = cv2.calcOpticalFlowPyrLK(
            self.prev_gray, gray, self.points, None, winSize=self.p.win,
            maxLevel=self.p.max_level,
            criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 30, 0.01))
        # 前后向一致性
        p0r, st2, _ = cv2.calcOpticalFlowPyrLK(
            gray, self.prev_gray, p1, None, winSize=self.p.win,
            maxLevel=self.p.max_level,
            criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 30, 0.01))
        fb = np.linalg.norm((self.points - p0r).reshape(-1, 2), axis=1)
        ok = ((st1.reshape(-1) == 1) & (st2.reshape(-1) == 1) & (fb < self.p.fb_thresh))
        good = p1.reshape(-1, 2)[ok]

        if len(good) < self.p.min_points:
            self.failed = True
            self.prev_gray = gray
            self.points = None
            return self.box, False

        # ── 位移估计 ──
        # 实测结论：用**追踪点位移的中位数**做刚性平移，比用 boundingRect2d
        # 重算外框好得多。原因是出画时点云只剩一段圆弧，外接矩形会暴涨
        # （实测框高从 181 涨到 528），中心随之跑偏。
        #
        #   刚性平移 + 中位位移 : 尺度 a=1.031  R²=0.9924  残差 7.9 px  跨度 370(真值390)
        #   boundingRect2d 重算 : 尺度 a=2.100  R²=0.9933  跨度 187  ← 塌了
        old_pts = self.points.reshape(-1, 2)[ok]
        disp = good - old_pts
        md = np.median(disp, axis=0)
        # 剔除离群点后再取一次中位
        dev = np.linalg.norm(disp - md, axis=1)
        thr = 3.0 * (np.median(np.abs(dev - np.median(dev))) * 1.4826 + 1e-6)
        keep2 = dev < max(thr, 2.0)
        if keep2.sum() >= self.p.min_points:
            md = np.median(disp[keep2], axis=0)
            good = good[keep2]
            old_pts = old_pts[keep2]

        dx, dy = float(md[0]), float(md[1])
        x1, y1, x2, y2 = self.box
        new_box = (x1 + dx, y1 + dy, x2 + dx, y2 + dy)

        self.box = new_box
        self.prev_gray = gray
        self.points = good.reshape(-1, 1, 2).astype(np.float32)
        self.failed = False

        # 点掉了就补采（对应 App 的周期性重检测）
        if len(good) < max(self.p.min_points, self.p.max_corners // 3):
            self.reinit_points(gray)
        return self.box, True

    def reinit_points(self, gray: np.ndarray) -> None:
        """在现有框里重新采点（不改变框）。"""
        if self.box is None:
            return
        pts = self.detect_grid_fast_points(gray, self.box)
        if pts is not None and len(pts) >= self.p.min_points:
            pts = self.keep_strongest(pts, gray, self.p.max_corners)
            self.points = pts.reshape(-1, 1, 2).astype(np.float32)

    @property
    def center(self) -> tuple[float, float] | None:
        if self.box is None:
            return None
        return ((self.box[0] + self.box[2]) / 2.0, (self.box[1] + self.box[3]) / 2.0)
