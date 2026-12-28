<div align="center">
  <img src="ui/assets/icon.svg" alt="OpenVBT Logo" width="96" height="96">
  <h1>OpenVBT</h1>
  <p><strong>可自托管的单目视觉杠铃速度（VBT）与 2D 骨架动作力学分析工具 —— Web 应用 &amp; 手机桌面 PWA。</strong></p>
  <p>
    <a href="LICENSE"><img src="https://img.shields.io/badge/License-AGPL--3.0-blue.svg" alt="License: AGPL-3.0"></a>
    <a href="https://github.com/codesssss/openvbt/actions/workflows/ci.yml"><img src="https://github.com/codesssss/openvbt/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
    <img src="https://img.shields.io/badge/Weights-Apache--2.0-green.svg" alt="Weights: Apache-2.0">
    <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB.svg" alt="Python 3.10+">
    <img src="https://img.shields.io/badge/Docker-Ready-2496ED.svg" alt="Docker Ready">
  </p>
  <p>
    <a href="README.md">English</a> ·
    <a href="#效果预览">效果预览</a> ·
    <a href="#快速开始">快速开始</a> ·
    <a href="#开源模型与协议致谢">开源模型</a>
  </p>
</div>

只需用手机从正侧面拍一段训练视频，OpenVBT 即可在本地或个人服务器上完成杠铃追踪、速度/掉速统计、轨迹叠图导出，以及**「杠铃轨迹 × 2D 骨架关键点」联立动作诊断**。支持直接添加到 iPhone / Android 主屏幕作为独立 PWA 使用，**零云端上传、零订阅费、无需 App Store 或开发者签名名额**。

---

## 效果预览

<table>
  <tr>
    <td align="center" width="35%">
      <img src="docs/media/demo-overlay.gif" alt="OpenVBT 导出的深蹲杠铃轨迹与实时速度 HUD 视频" width="270"><br>
      <sub><b>深蹲轨迹与速度 HUD 叠加导出</b><br>干净笔直的上行蓝线 / 下行橙线 + 实时速度波形</sub>
    </td>
    <td align="center" width="65%">
      <img src="docs/media/desktop-detail.png" alt="OpenVBT 桌面端深蹲轨迹与速度联动回放界面"><br>
      <sub><b>桌面端深蹲分析回放</b><br>杠铃轨迹、足中铅垂线与逐帧速度联动回看</sub>
    </td>
  </tr>
</table>

<details open>
<summary><b>更多界面截图 —— 速度与轨迹网格、2D 骨架力学诊断、自动选片与手机端 PWA</b></summary>
<br>
<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/media/desktop-charts.png" alt="深蹲速度总结与 10 cm 轨迹网格"><br>
      <sub><b>VBT 速度复盘与 10 cm 轨迹网格</b><br>均速 / 峰速、速度损失、上下行回环差与竖直行程</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/media/desktop-mechanics.png" alt="硬拉杠铃与 2D 骨架联立生物力学诊断界面"><br>
      <sub><b>杠铃 × 2D 骨架生物力学诊断</b><br>硬拉离地髋杠同步检测与顶峰伸髋锁定角</sub>
    </td>
  </tr>
</table>
<p align="center">
  <img src="docs/media/desktop-confirm.png" alt="KineDet 深蹲红片自动选片与人工一键确认界面" width="680"><br>
  <sub><b>自动选片推荐 + 一键确认</b> —— KineDet（Apache-2.0）自动框选杠铃片，无模型时可无缝手动拖框</sub>
</p>
<p align="center">
  <img src="docs/media/mobile-home.png" alt="OpenVBT 手机端 PWA 首页" width="270">&nbsp;&nbsp;&nbsp;
  <img src="docs/media/mobile-detail.png" alt="OpenVBT 手机端 PWA 深蹲轨迹回放界面" width="270"><br>
  <sub><b>iOS / Android 桌面独立 PWA</b> —— 添加到主屏幕全屏运行，自托管私密训练库</sub>
</p>
</details>

---

## 核心特性

1. **单目杠铃 VBT 与轨迹引擎（`algo/openvbt_algo/`）**
   - 默认采用开源 **KineDet**（`YOLOX-Tiny`，Apache-2.0，20 MB）自动推荐候选杠铃片，并支持**无模型手动框选兜底**；
   - 双向光流（**KLT**）+ **MOSSE** 相关滤波混合追踪，支持贴边裁切圆心恢复；
   - 输出每次向心/离心均速、峰速、行程（ROM）、时长、速度损失、Brzycki 1RM 估算、同组首末次/跨组视频并排对比、CSV/JSON 导出及 FFmpeg 速度轨迹叠加 MP4 导出。

2. **杠铃 × 2D 骨架联立生物力学诊断（`pose_mechanics.py`）**
   - **深蹲（Squat）**：髋-膝平行蹲深、起身前倾增量（防早安蹲）、底部杠铃距足中铅垂线偏移；
   - **硬拉（Deadlift）**：起拉前/离地初段臀部先起检测、起拉距足中偏移、顶峰伸髋锁定；
   - **卧推（Bench Press）**：触胸小臂偏垂角、基于杠铃高度交叉确认的触胸深度稳定性、抗肩点抖动的落点一致性；
   - **杠铃划船（Barbell Row）**：起身甩背幅度、组内俯身角漂移、顶峰大臂过背线与行程完整性；
   - **VBT × 姿态联合判据**：结合掉速与后程代偿，自动区分「看似稳速、实为代偿保速（接近技术力竭）」与「高疲劳下动作极稳」。

3. **克制且诚实的 2D 单目物理边界**
   - 严格拒绝单目侧拍无法在物理上准确测量的 3D/冠状面指标：**不瞎判脊柱圆背、膝内扣、左右不对称**；对正面机位、严重遮挡帧与残缺首 rep 自动降级或剔除，不靠幻觉硬报数据。

---

## 快速开始

### 方式一：Docker Compose 一键自托管（推荐，适合 NAS / VPS / 本机）

```bash
git clone https://github.com/codesssss/openvbt.git
cd openvbt
docker compose up -d
```

浏览器访问 `http://localhost:8765`。首次启动会自动下载并校验 Apache-2.0 开源模型权重（约 34 MB）持久化到 `./model/`。

默认 `docker-compose.yml` 仅绑定本机回环 `127.0.0.1:8765`。如需在局域网或通过 Caddy / Nginx 挂到公网 HTTPS 域名，请按需调整端口绑定，并取消注释 `OPENVBT_ACCESS_PASSWORD`、`OPENVBT_SECURE_COOKIE=1` 与 `OPENVBT_TRUST_PROXY=1`（反代部署时启用），即可开启内置口令登录、服务端会话过期/登出失效与防爆破限流。

### 方式二：本机 Python 运行（macOS / Linux / Windows 推荐 WSL2 或 Docker）

依赖 Python 3.10+（推荐 3.11 / 3.13，Windows 用户建议直接使用上方的 Docker Compose 或 WSL2）；可选安装 `ffmpeg` 用于导出轨迹视频和兼容手机 HEVC/高帧率录像。

```bash
git clone https://github.com/codesssss/openvbt.git
cd openvbt
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 下载并 SHA-256 校验开源模型权重（KineDet + RTMPose-t，共 ~34 MB）
python3 scripts/download_models.py

# 启动服务并自动打开浏览器
python3 serve.py --warm --open
```

> **无模型手动模式**：即使不运行 `download_models.py`，服务也会自动降级为手动选框模式——在视频预览帧上拖框包住杠铃片，即可使用纯 OpenCV KLT/MOSSE 引擎完成全套 VBT 速度与轨迹分析。

### iPhone / Android 免安装 PWA 使用

1. 将 OpenVBT 部署在受信任的 **HTTPS** 域名后（例如 Caddy / Nginx 反向代理或 Tailscale HTTPS；纯局域网 HTTP 可正常上传分析视频，但移动端完整 PWA 离线缓存与网页相机录制需要 HTTPS 安全上下文）；
2. 用 **iOS Safari** 或 **Android Chrome** 打开网址；
3. 点击 **分享 → 添加到主屏幕**（iOS）或 **安装应用**（Android），即可像独立 App 一样全屏运行。

---

## 开源模型与协议致谢

所有推理权重均由 `scripts/download_models.py` 直接从官方上游拉取并强制校验 SHA-256：

| 用途 | 模型 | 体积 | 许可证 | 上游来源 |
| :--- | :--- | ---: | :--- | :--- |
| 杠铃片检测 | KineDet `kd-gym-tiny-640.onnx` | 20.2 MB | Apache-2.0 | [bubba-fit/kinedet](https://huggingface.co/bubba-fit/kinedet) |
| 2D 姿态（默认） | RTMPose-t Halpe26（`256×192` ONNX） | 13.4 MB | Apache-2.0 | [OpenMMLab MMPose](https://github.com/open-mmlab/mmpose) |
| 2D 姿态（可选） | MediaPipe Pose Landmarker Lite（`--all`） | 5.5 MB | Apache-2.0 | [Google MediaPipe](https://github.com/google-ai-edge/mediapipe) |

完整第三方许可证与字体声明（Google Fonts SIL OFL-1.1）见 [`third-party/`](third-party/) 与 [`algo/third-party/`](algo/third-party/)。

上方界面截图与轨迹叠图演示均由 OpenVBT 在开源举铁实拍视频上真实运行生成：深蹲来自 [arithman34/plate_tracker](https://github.com/arithman34/plate_tracker)（MIT），硬拉来自 Wikimedia Commons（[FitnessScape](https://commons.wikimedia.org/wiki/File:Deadlift_-_exercise_demonstration_video.webm)，CC BY 3.0）。

---

## 开源协议

本项目基于 **GNU Affero General Public License v3.0（AGPL-3.0）** 开源，完整条款见 [`LICENSE`](LICENSE)。
