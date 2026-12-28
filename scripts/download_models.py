#!/usr/bin/env python3
"""Download and SHA-256 verify open-source Apache-2.0 model weights for OpenVBT.

Uses only the Python standard library so it works in fresh local venvs and
Docker containers without extra packages.
"""
from __future__ import annotations

import argparse
import hashlib
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DIR = ROOT / "model"

MODELS = {
    "detector": {
        "filename": "kd-gym-tiny-640.onnx",
        "url": "https://huggingface.co/bubba-fit/kinedet/resolve/main/kd-gym-tiny-640.onnx",
        "sha256": "347febb3bd58be198d8664b1b6fd98098e5cb82b869b949a0cf785650693ac04",
        "license": "Apache-2.0 (bubba-fit/kinedet)",
        "zip_member": None,
        "max_bytes": 80 * 1024 * 1024,
        "default": True,
    },
    "rtmpose": {
        "filename": "rtmpose_t_halpe26.onnx",
        "url": "https://download.openmmlab.com/mmpose/v1/projects/rtmposev1/onnx_sdk/rtmpose-t_simcc-body7_pt-body7-halpe26_700e-256x192-6020f8a6_20230605.zip",
        "sha256": "7d0075fbc44b2e696af21ac4555333fbb43405bf8dcc8d44c17c98d23818c710",
        "license": "Apache-2.0 (OpenMMLab MMPose)",
        "zip_member": "end2end.onnx",
        "max_bytes": 80 * 1024 * 1024,
        "default": True,
    },
    "mediapipe": {
        "filename": "pose_landmarker_lite.task",
        "url": "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task",
        "sha256": "59929e1d1ee95287735ddd833b19cf4ac46d29bc7afddbbf6753c459690d574a",
        "license": "Apache-2.0 (Google MediaPipe)",
        "zip_member": None,
        "max_bytes": 40 * 1024 * 1024,
        "default": False,
    },
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _copy_limited(src, dst, max_bytes: int, label: str) -> int:
    total = 0
    while True:
        chunk = src.read(1024 * 1024)
        if not chunk:
            return total
        total += len(chunk)
        if total > max_bytes:
            raise RuntimeError(f"{label} exceeds size limit ({max_bytes} bytes)")
        dst.write(chunk)


def _download_to(url: str, dest: Path, max_bytes: int) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "OpenVBT-ModelDownloader/1.0"})
    with urllib.request.urlopen(req, timeout=120) as resp, dest.open("wb") as out:
        _copy_limited(resp, out, max_bytes, dest.name)


def ensure_model(key: str, model_dir: Path, *, force: bool = False) -> Path:
    spec = MODELS[key]
    model_dir.mkdir(parents=True, exist_ok=True)
    target = model_dir / spec["filename"]
    expected = spec["sha256"]
    max_bytes = int(spec.get("max_bytes") or 100 * 1024 * 1024)
    had_mismatch = False

    if not force and target.is_file():
        actual = sha256_file(target)
        if actual == expected:
            print(f"[ok] {target.name} verified ({spec['license']})", flush=True)
            return target
        had_mismatch = True
        print(f"[warn] {target.name} checksum mismatch; re-downloading...", flush=True)

    print(f"[download] {target.name} <- {spec['url']}", flush=True)
    try:
        with tempfile.TemporaryDirectory(dir=str(model_dir)) as tmp:
            tmp_path = Path(tmp)
            raw = tmp_path / "download.bin"
            _download_to(spec["url"], raw, max_bytes)
            extracted = tmp_path / spec["filename"]
            if spec["zip_member"]:
                with zipfile.ZipFile(raw) as zf:
                    member = next(
                        (n for n in zf.namelist() if n.endswith("/" + spec["zip_member"]) or n == spec["zip_member"]),
                        None,
                    )
                    if member is None:
                        raise RuntimeError(f"Archive missing {spec['zip_member']}")
                    if zf.getinfo(member).file_size > max_bytes:
                        raise RuntimeError(f"{spec['zip_member']} exceeds size limit ({max_bytes} bytes)")
                    with zf.open(member) as src_f, extracted.open("wb") as dst_f:
                        _copy_limited(src_f, dst_f, max_bytes, spec["zip_member"])
            else:
                raw.replace(extracted)

            actual = sha256_file(extracted)
            if actual != expected:
                raise RuntimeError(
                    f"SHA-256 mismatch for {target.name}: expected {expected}, got {actual}"
                )
            extracted.replace(target)
    except Exception:
        if had_mismatch and target.is_file():
            invalid = target.with_name(target.name + ".invalid")
            try:
                target.replace(invalid)
            except OSError:
                pass
        raise
    print(f"[ok] {target.name} saved & verified ({target.stat().st_size / 1024 / 1024:.1f} MB)", flush=True)
    return target


def ensure_models(keys: list[str] | None = None, model_dir: Path = DEFAULT_DIR, *, force: bool = False) -> dict[str, Path]:
    selected = keys or [k for k, v in MODELS.items() if v["default"]]
    return {k: ensure_model(k, model_dir, force=force) for k in selected}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Download open-source ONNX models for OpenVBT.")
    parser.add_argument("--dir", type=Path, default=DEFAULT_DIR, help="Destination model directory")
    parser.add_argument("--all", action="store_true", help="Include optional MediaPipe pose landmarker model")
    parser.add_argument("--detector-only", action="store_true", help="Only download the plate detector model")
    parser.add_argument("--force", action="store_true", help="Re-download even if checksum matches")
    args = parser.parse_args(argv)

    if args.detector_only:
        keys = ["detector"]
    elif args.all:
        keys = ["detector", "rtmpose", "mediapipe"]
    else:
        keys = ["detector", "rtmpose"]

    ensure_models(keys, args.dir, force=args.force)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
