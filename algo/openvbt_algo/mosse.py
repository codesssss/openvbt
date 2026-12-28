"""
MOSSE 相关滤波跟踪回退器（纯 NumPy FFT 实现）

依据 `libnative_opencv.so`：
    cv::legacy::tracking::TrackerMOSSE
    cv::tracking::impl::MosseImpl
    "Tracking failed. Switching to MOSSE tracker."

python 环境里的 cv2 5.0 是 headless 版，`cv2.legacy.tracking` 被裁掉了
（MOSSE 在 contrib 模块里），所以这里用 numpy 重写一份等价实现。

算法（Bolme et al. 2010, "Visual Object Tracking using Adaptive
Correlation Filters"）：

  1. 每帧在目标中心取一个比目标框大一圈的窗口（padding）
  2. 预处理：log 变换 → 零均值 → 单位方差 → 乘 Hann 窗（抑制边缘周期性）
  3. 相关滤波器  H = A / B
        A = G · conj(F)      G = 高斯响应的频谱
        B = F · conj(F)      能量谱
  4. 新一帧：R = ifft(H · F)，R 的峰值位置相对窗口中心的偏移就是位移
  5. 峰值做抛物线亚像素插值
  6. 用当前帧更新 A、B（指数滑动平均，learning_rate）
  7. 用峰值旁瓣比 PSR 判断跟丢

跟丢之后**不自动重建滤波器**。曾经加过「连续 3 帧 PSR 不达标就在当前框重建」，
实测它会在连续黑帧上第 4 帧就直接返回成功（PSR=0、A/B 已被黑帧重建为零），
调用方会据此永久接管到一个空模型上。重建出来的东西只能算候选，不能自称恢复，
所以这里一律如实返回失败，恢复交给上层（HybridTracker 还有 KLT 在跑）。

与 KLT 的分工：
  KLT 靠稀疏角点光流，目标纹理弱 / 框内混入背景时会崩（硬拉就是）；
  MOSSE 靠稠密外观相关，对纹理弱的目标更稳，但只输出平移、不估尺度
  （这一点和 OpenCV 的 MosseImpl 一致，纯 MOSSE 没有尺度估计）。
"""
from __future__ import annotations

import cv2
import numpy as np

Box = tuple[float, float, float, float]
EPS = 1e-6


def _preprocess(patch: np.ndarray) -> np.ndarray:
    """log 变换 + 零均值单位方差（对应 mosse.cpp 里的 preprocess）。"""
    x = patch.astype(np.float32)
    x = np.log(x + 1.0)
    x = x - x.mean()
    x = x / (x.std() + EPS)
    return x


def _hann(h: int, w: int) -> np.ndarray:
    """二维 Hann 窗（可分离），比 cv2.createHanningWindow 更省事。"""
    return np.outer(np.hanning(h), np.hanning(w)).astype(np.float32)


def _gaussian_kernel(h: int, w: int, sigma: float) -> np.ndarray:
    """中心化二维高斯，峰值在 (h//2, w//2)。"""
    ys = np.arange(h, dtype=np.float32) - h // 2
    xs = np.arange(w, dtype=np.float32) - w // 2
    gx = np.exp(-(xs ** 2) / (2.0 * sigma ** 2))
    gy = np.exp(-(ys ** 2) / (2.0 * sigma ** 2))
    g = np.outer(gy, gx)
    s = g.sum()
    return (g / s if s > 0 else g).astype(np.float32)


def _subpixel_peak(resp: np.ndarray, py: int, px: int) -> tuple[float, float]:
    """对峰值做抛物线插值，拿到亚像素位置（数组下标坐标）。"""
    h, w = resp.shape

    def fit(m1: float, c: float, p1: float) -> float:
        denom = (m1 - 2.0 * c + p1)
        if abs(denom) < 1e-12:
            return 0.0
        d = 0.5 * (m1 - p1) / denom
        return float(np.clip(d, -0.5, 0.5))

    dy = fit(resp[(py - 1) % h, px], resp[py, px], resp[(py + 1) % h, px])
    dx = fit(resp[py, (px - 1) % w], resp[py, px], resp[py, (px + 1) % w])
    return px + dx, py + dy


def _psr(resp: np.ndarray, py: int, px: int, exclude: int = 3) -> float:
    """峰值旁瓣比。排除区按**周期距离**算：resp 是 ifft2 的输出，本身就是环形的，
    峰值贴在数组边界时它真正的邻域会绕到另一侧，只裁剪会把主瓣算进旁瓣。"""
    h, w = resp.shape
    peak = float(resp[py, px])
    ry = np.abs(np.arange(h) - py)
    ry = np.minimum(ry, h - ry)
    rx = np.abs(np.arange(w) - px)
    rx = np.minimum(rx, w - rx)
    lobe = (ry[:, None] <= exclude) & (rx[None, :] <= exclude)
    side = resp[~lobe]
    if side.size == 0:
        return 0.0
    return float((peak - side.mean()) / (side.std() + EPS))


def _get_patch(gray: np.ndarray, cx: float, cy: float,
               h: int, w: int) -> np.ndarray:
    """以 (cx, cy) 为中心取 h×w 的窗口，越界用边缘像素补齐。"""
    H, W = gray.shape
    x1 = int(round(cx - w / 2.0))
    y1 = int(round(cy - h / 2.0))
    x2, y2 = x1 + w, y1 + h
    pl = max(0, -x1)
    pt = max(0, -y1)
    pr = max(0, x2 - W)
    pb = max(0, y2 - H)
    sx1, sy1 = max(0, x1), max(0, y1)
    sx2, sy2 = min(W, x2), min(H, y2)
    if sx2 - sx1 < 1 or sy2 - sy1 < 1:
        return np.zeros((h, w), np.uint8)
    patch = gray[sy1:sy2, sx1:sx2]
    if pl or pt or pr or pb:
        patch = cv2.copyMakeBorder(patch, pt, pb, pl, pr, cv2.BORDER_REPLICATE)
    if patch.shape[:2] != (h, w):
        patch = cv2.resize(patch, (w, h), interpolation=cv2.INTER_LINEAR)
    return patch


class MosseParams:
    """参数默认值参考 mosse.cpp 的 TrackerMOSSE::Params。"""
    def __init__(self,
                 padding: float = 0.15,          # 窗口相对目标框的加边倍数
                 output_sigma_factor: float = 0.1,
                 learning_rate: float = 0.02,
                 psr_threshold: float = 3.0,
                 reanchor: bool = True,
                 psr_exclude: int = 3):
        self.padding = padding
        self.output_sigma_factor = output_sigma_factor
        self.learning_rate = learning_rate
        # PSR 门限必须按真实数据定，不能拍脑袋。两段真机录像实测（周期距离
        # 掩码修好、排除区 7×7 之后）：
        #   硬拉 真实帧 min 4.17 / p1 4.33 / 中位 5.53
        #        无目标噪声 p50 0.00 / p95 2.44 / max 3.46
        #   深蹲 真实帧 min 3.34 / p1 3.56 / 中位 4.39
        #        无目标噪声 p50 0.00 / p95 0.00 / max 2.99
        #   全黑帧 0.00
        # 取 3.0：真实帧两段都是 100% 通过（最低 3.34，余量 0.34），
        # 噪声误接受降到 0.5% / 0.0%。
        # 曾经写过 6.0（把 100% 的帧全判失败）和 2.5（噪声误接受 3.0%），都不对。
        # 注意：这里的噪声是「无关随机图」，只是误报的下界，真实场景要另配验证集。
        self.psr_threshold = psr_threshold
        # True = 用「新位置」重取的 patch 更新模板（否则用旧位置、带偏移和运动模糊的 patch）
        self.reanchor = reanchor
        # PSR 排除区半径。原论文（Bolme 2010）用 11×11（半径 5），但本工程实测
        # 7×7（半径 3）分离得更好：阈值 3.0 时，7×7 是「真实帧 100% 通过 / 噪声
        # 误接受 0.5%」，11×11 是「100% / 3.5%」。所以保留 7×7。
        self.psr_exclude = psr_exclude


class MosseTracker:
    """MOSSE 相关滤波跟踪器，输出与 KLT 一致的 (x1,y1,x2,y2) 框。"""

    def __init__(self, params: MosseParams | None = None):
        self.p = params or MosseParams()
        self.pos: np.ndarray | None = None       # 中心 (cx, cy)
        self.size: tuple[int, int] | None = None  # (w, h) 目标框尺寸，恒定
        self.win: np.ndarray | None = None
        self.wsize: tuple[int, int] | None = None  # (w, h) 窗口尺寸
        self.G: np.ndarray | None = None
        self.A: np.ndarray | None = None
        self.B: np.ndarray | None = None
        self.psr: float = 0.0
        self.failed: bool = False
        self._psr_fails: int = 0
        self.lost: bool = False

    # ------------------------------------------------------------------
    def init(self, gray: np.ndarray, box: Box) -> bool:
        x1, y1, x2, y2 = box
        w = max(8, int(round(x2 - x1)))
        h = max(8, int(round(y2 - y1)))
        self.size = (w, h)
        self.pos = np.array([x1 + w / 2.0, y1 + h / 2.0], dtype=np.float64)

        ww = max(8, int(round(w * (1.0 + self.p.padding))))
        wh = max(8, int(round(h * (1.0 + self.p.padding))))
        ww += ww % 2  # 用偶数边长，窗口中心对齐到像素中心，避免半像素歧义
        wh += wh % 2
        self.wsize = (ww, wh)
        self.win = _hann(wh, ww)

        sigma = np.sqrt(ww * wh) * self.p.output_sigma_factor
        self.G = np.fft.fft2(_gaussian_kernel(wh, ww, sigma))

        patch = _get_patch(gray, float(self.pos[0]), float(self.pos[1]), wh, ww)
        F = np.fft.fft2(_preprocess(patch) * self.win)
        self.A = self.G * np.conj(F)
        self.B = F * np.conj(F)
        self.failed = False
        self.lost = False
        self._psr_fails = 0
        return True

    # ------------------------------------------------------------------
    def update(self, gray: np.ndarray) -> tuple[Box, bool]:
        if self.pos is None or self.A is None or self.B is None:
            self.failed = True
            return (0.0, 0.0, 1.0, 1.0), False

        ww, wh = self.wsize  # type: ignore[misc]
        patch = _get_patch(gray, float(self.pos[0]), float(self.pos[1]), wh, ww)
        F = np.fft.fft2(_preprocess(patch) * self.win)

        H = self.A / (self.B + EPS)
        R = np.real(np.fft.ifft2(H * F))

        py, px = np.unravel_index(int(np.argmax(R)), R.shape)
        sx, sy = _subpixel_peak(R, py, px)

        # 窗口中心下标（偶数边长 → 中心在两像素之间，偏移用 ww/2 计算）
        dcx = ww / 2.0
        dcy = wh / 2.0
        dx = sx - dcx
        dy = sy - dcy
        # 环绕：把偏移折回 [-N/2, N/2)
        dx = (dx + ww / 2.0) % ww - ww / 2.0
        dy = (dy + wh / 2.0) % wh - wh / 2.0

        # ── PSR：峰值旁瓣比，用于判跟丢（掩码按周期距离，见 _psr） ──
        self.psr = _psr(R, py, px, self.p.psr_exclude)

        # 先判失败、再提交状态。
        # 之前是「先移动位置 → 更新 A/B → 最后检查 PSR」，于是失败帧也会把错误
        # 位移和错误模板写进去：实测喂全黑帧时 PSR=0、ok=False，但中心仍跳了
        # (-35,-35) px，A/B 还被改了约 2%。
        self.failed = self.psr < self.p.psr_threshold
        if self.failed:
            self._psr_fails += 1
            self.lost = True
            return self.box, False
        self._psr_fails = 0

        self.pos = self.pos + np.array([dx, dy])

        lr = self.p.learning_rate
        if lr > 0.0:
            if self.p.reanchor:
                # 模板更新必须用「对正之后」的新位置 patch，否则模板会持续注入
                # 位移偏差与运动模糊，导致响应峰逐帧欠冲（实测 a=1.37 的幅度压缩）
                patch2 = _get_patch(gray, float(self.pos[0]), float(self.pos[1]),
                                    wh, ww)
                F2 = np.fft.fft2(_preprocess(patch2) * self.win)
            else:
                F2 = F
            self.A = lr * (self.G * np.conj(F2)) + (1.0 - lr) * self.A
            self.B = lr * (F2 * np.conj(F2)) + (1.0 - lr) * self.B

        return self.box, True

    # ------------------------------------------------------------------
    @property
    def box(self) -> Box:
        if self.pos is None or self.size is None:
            return (0.0, 0.0, 1.0, 1.0)
        w, h = self.size
        cx, cy = float(self.pos[0]), float(self.pos[1])
        return (cx - w / 2.0, cy - h / 2.0, cx + w / 2.0, cy + h / 2.0)

    @property
    def center(self) -> tuple[float, float] | None:
        if self.pos is None:
            return None
        return float(self.pos[0]), float(self.pos[1])
