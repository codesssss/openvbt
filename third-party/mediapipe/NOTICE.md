# MediaPipe Pose Landmarker

Runtime: Android Tasks Vision 0.10.26 (CPU); optional desktop MediaPipe 0.10.32.
Model: official Pose Landmarker Lite float16 v1, unmodified.
Source: https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task
Repository/license: https://github.com/google-ai-edge/mediapipe (Apache-2.0; accompanying LICENSE)
Model card: https://storage.googleapis.com/mediapipe-assets/Model%20Card%20BlazePose%20GHUM%203D.pdf

Size: 5777746 bytes
SHA256: 59929e1d1ee95287735ddd833b19cf4ac46d29bc7afddbbf6753c459690d574a

Weights can be fetched on demand via `scripts/download_models.py --all` with SHA-256 verification.
The 2D joint-angle and subject/visibility gates are OpenVBT application code, not a clinical validation of BlazePose.
