<div align="center">
  <img src="ui/assets/icon.svg" alt="OpenVBT Logo" width="96" height="96">
  <h1>OpenVBT</h1>
  <p><strong>Self-hosted monocular barbell velocity (VBT) and 2D pose biomechanics analyzer — Web app &amp; mobile PWA.</strong></p>
  <p>
    <a href="LICENSE"><img src="https://img.shields.io/badge/License-AGPL--3.0-blue.svg" alt="License: AGPL-3.0"></a>
    <a href="https://github.com/codesssss/openvbt/actions/workflows/ci.yml"><img src="https://github.com/codesssss/openvbt/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
    <img src="https://img.shields.io/badge/Weights-Apache--2.0-green.svg" alt="Weights: Apache-2.0">
    <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB.svg" alt="Python 3.10+">
    <img src="https://img.shields.io/badge/Docker-Ready-2496ED.svg" alt="Docker Ready">
  </p>
  <p>
    <a href="README.zh-CN.md">简体中文</a> ·
    <a href="#preview">Preview</a> ·
    <a href="#quick-start">Quick Start</a> ·
    <a href="#open-source-models--attribution">Models</a>
  </p>
</div>

OpenVBT turns a single side-view phone video into barbell velocity metrics, bar path overlays, and coupled **barbell × 2D pose biomechanics diagnostics** for squat, deadlift, bench press, and barbell row. Run it locally on a laptop, NAS, or VPS and install it to your iPhone or Android home screen as a standalone PWA — **no cloud uploads, no subscriptions**.

---

## Preview

<table>
  <tr>
    <td align="center" width="35%">
      <img src="docs/media/demo-overlay.gif" alt="OpenVBT exported back-squat bar-path &amp; live velocity HUD overlay" width="270"><br>
      <sub><b>Exported Squat Bar-Path &amp; Velocity HUD</b><br>Clean vertical blue/orange bar path + live velocity curve</sub>
    </td>
    <td align="center" width="65%">
      <img src="docs/media/desktop-detail.png" alt="OpenVBT desktop back squat replay with vertical bar path overlay"><br>
      <sub><b>Desktop Analysis Replay</b><br>Back squat working set with bar path, midfoot plumb line &amp; per-frame speed</sub>
    </td>
  </tr>
</table>

<details open>
<summary><b>More Screenshots — Velocity &amp; Path Charts, 2D Pose Mechanics, Plate Confirm &amp; Mobile PWA</b></summary>
<br>
<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/media/desktop-charts.png" alt="Back squat velocity takeaways and 10 cm bar path grid"><br>
      <sub><b>VBT Takeaways &amp; 10 cm Bar-Path Grid</b><br>Mean/peak speed, velocity loss, loop gap &amp; vertical ROM</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/media/desktop-mechanics.png" alt="Coupled deadlift barbell and 2D pose biomechanics diagnostics"><br>
      <sub><b>Coupled Barbell × 2D Pose Mechanics</b><br>Deadlift floor-break hip shoot check &amp; top hip lockout</sub>
    </td>
  </tr>
</table>
<p align="center">
  <img src="docs/media/desktop-confirm.png" alt="KineDet plate proposal and user confirmation step" width="680"><br>
  <sub><b>Auto Plate Proposal + One-Tap Confirm</b> — KineDet (Apache-2.0) auto-boxes the plate, with zero-model manual draw fallback</sub>
</p>
<p align="center">
  <img src="docs/media/mobile-home.png" alt="OpenVBT mobile PWA home screen" width="270">&nbsp;&nbsp;&nbsp;
  <img src="docs/media/mobile-detail.png" alt="OpenVBT mobile PWA back squat replay with bar path overlay" width="270"><br>
  <sub><b>iOS &amp; Android Standalone PWA</b> — Add to Home Screen with no App Store or developer slots required</sub>
</p>
</details>

---

## Why OpenVBT?

Commercial VBT apps track only the barbell plate behind recurring subscriptions, while generic pose-demo scripts draw noisy stick figures without barbell kinematics. OpenVBT couples both signals together from first principles:

- **Barbell VBT & Trajectory Engine (`algo/openvbt_algo/`)**
  - Automatic plate proposal via open-source **KineDet** (`YOLOX-Tiny`, Apache-2.0, ~20 MB) with **zero-model manual box fallback**.
  - Bidirectional optical-flow (**KLT**) + **MOSSE** correlation-filter tracking with automatic clipped-border center recovery.
  - Per-rep mean/peak velocity, range of motion, duration, velocity loss, Brzycki 1RM estimates (on user-confirmed failure sets), intra-set / cross-set video comparison, CSV/JSON export, and FFmpeg bar-path overlay MP4 export.
- **Coupled Barbell × 2D Pose Mechanics (`pose_mechanics.py`)**
  - **Squat**: hip-vs-knee parallel depth, ascent torso pitch (`good-morning` detection), and bar-to-midfoot plumb offset.
  - **Deadlift**: pre-lift & floor-break hip shoot detection, setup bar-to-midfoot offset, and top hip lockout check.
  - **Bench Press**: bottom forearm stack off plumb, bar-height-verified touch depth stability, and median-shoulder touch-point spread.
  - **Barbell Row**: torso swing / heave angle, set-long posture drift, and dorsal-plane elbow finish.
  - **Velocity × Form Coupling**: detects *"steady speed achieved via late technical compensation"* (technical failure) vs. *"clean form maintained under heavy velocity loss"*.
- **Honest 2D Monocular Boundaries**
  - OpenVBT deliberately refuses to fabricate 3D/coronal diagnostics that a single side-view camera cannot physically measure: **no spinal flexion / rounded back scores, no knee valgus, no bilateral asymmetry claims, and automatic rejection of front-view / heavily occluded frames**.

---

## Quick Start

### Option 1: Docker Compose (Recommended for NAS / VPS / Self-Hosting)

```bash
git clone https://github.com/codesssss/openvbt.git
cd openvbt
docker compose up -d
```

Open `http://localhost:8765`. On first start, the container downloads and SHA-256 verifies the open-source Apache-2.0 weights (~34 MB total) into `./model/`.

By default `docker-compose.yml` binds `127.0.0.1:8765` (localhost only). To expose OpenVBT on a LAN or public HTTPS domain (e.g. behind Caddy or Nginx), update the port binding as needed and enable `OPENVBT_ACCESS_PASSWORD`, `OPENVBT_SECURE_COOKIE=1`, and `OPENVBT_TRUST_PROXY=1` (when behind a trusted reverse proxy) — OpenVBT uses `HttpOnly` server-tracked session cookies with expiration, logout revocation, and brute-force rate limiting.

### Option 2: Local Python (macOS / Linux / Windows via WSL2 or Docker)

Requires Python 3.10+ (tested on 3.11 / 3.13) on macOS / Linux (on Windows, use Docker Compose or WSL2), plus optional `ffmpeg` (for MP4 overlay export and mobile HEVC/VFR video normalization).

```bash
git clone https://github.com/codesssss/openvbt.git
cd openvbt
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Download & SHA-256 verify Apache-2.0 detector + RTMPose weights (~34 MB)
python3 scripts/download_models.py

# Start server & open browser
python3 serve.py --warm --open
```

> **Zero-model mode**: If you skip `download_models.py`, OpenVBT still starts cleanly in **manual plate-box mode** — drag a box around the plate on the preview frame and KLT/MOSSE tracking runs with zero ML weights required.

### Mobile PWA (iOS & Android — No App Store Needed)

1. Host OpenVBT behind a trusted **HTTPS** domain (e.g. Caddy / Nginx reverse proxy, or Tailscale HTTPS — note that plain LAN HTTP works for video upload, while full iOS/Android PWA Service Worker caching and in-browser camera recording require HTTPS).
2. Open the URL in **Safari (iOS)** or **Chrome (Android)**.
3. Tap **Share → Add to Home Screen** (iOS) or **Install App** (Android).

---

## Open-Source Models & Attribution

All ML weights are fetched directly from their official upstream repositories by `scripts/download_models.py` and verified by SHA-256:

| Role | Model | Size | License | Upstream |
| :--- | :--- | ---: | :--- | :--- |
| Plate Detector | KineDet `kd-gym-tiny-640.onnx` (YOLOX-Tiny) | 20.2 MB | Apache-2.0 | [bubba-fit/kinedet](https://huggingface.co/bubba-fit/kinedet) |
| 2D Pose (Default) | RTMPose-t Halpe26 (`256×192` ONNX) | 13.4 MB | Apache-2.0 | [OpenMMLab MMPose](https://github.com/open-mmlab/mmpose) |
| 2D Pose (Optional) | MediaPipe Pose Landmarker Lite (`--all`) | 5.5 MB | Apache-2.0 | [Google MediaPipe](https://github.com/google-ai-edge/mediapipe) |

See [`third-party/`](third-party/) and [`algo/third-party/`](algo/third-party/) for full upstream notices and font licenses (Google Fonts Rubik / Bebas Neue / Luckiest Guy under SIL OFL-1.1).

Demo screenshots and overlay animation above were produced directly by OpenVBT on open-source lifting footage: back squat from [arithman34/plate_tracker](https://github.com/arithman34/plate_tracker) (MIT) and conventional deadlift from Wikimedia Commons ([FitnessScape](https://commons.wikimedia.org/wiki/File:Deadlift_-_exercise_demonstration_video.webm), CC BY 3.0).

---

## Configuration

| Environment Variable | Default | Purpose |
| :--- | :--- | :--- |
| `OPENVBT_DATA_DIR` | `./data` | SQLite database (`openvbt.sqlite3`) and saved videos |
| `OPENVBT_DETECTOR_MODEL` | `./model/kd-gym-tiny-640.onnx` | Custom ONNX detector path (supports KineDet YOLOX or 3-output ONNX) |
| `OPENVBT_AUTO_DOWNLOAD_MODELS` | unset | Set to `1` to fetch missing Apache-2.0 weights automatically on startup |
| `OPENVBT_ACCESS_PASSWORD` | unset | Enable built-in passphrase gate + server-tracked session cookies |
| `OPENVBT_SECURE_COOKIE` | unset | Set to `1` when serving behind HTTPS |
| `OPENVBT_TRUST_PROXY` | unset | Set to `1` only behind a trusted reverse proxy (reads `X-Real-IP` / `X-Forwarded-For` & `X-Forwarded-Proto`) |

---

## Development & Testing

```bash
pip install -r requirements-dev.txt
pytest algo/tests -q
for f in ui/*.js; do node --check "$f"; done
```

---

## License

Copyright (C) 2026 OpenVBT Contributors.

This project is licensed under the **GNU Affero General Public License v3.0 (AGPL-3.0)** — see [`LICENSE`](LICENSE) for details.
