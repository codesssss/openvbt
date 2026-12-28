"""Run the automatic per-frame detection pipeline on a local video."""
import argparse
from pathlib import Path

from .model import PlateDetector
from .pipeline import PipelineConfig, analyze_video, save_json


def main():
    parser = argparse.ArgumentParser(description="OpenVBT video analysis with automatic reference-box calibration")
    parser.add_argument("video", type=Path)
    parser.add_argument("--model", type=Path,
                        default=Path(__file__).resolve().parents[2] / "model/kd-gym-tiny-640.onnx")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--plate-diameter-m", type=float, default=.45)
    parser.add_argument("--effective-diameter-px", type=float, default=None)
    parser.add_argument("--phase-order", choices=("auto", "eccentric_first", "concentric_first"), default="auto")
    parser.add_argument("--no-center-recovery", action="store_true")
    args = parser.parse_args()
    config = PipelineConfig(plate_diameter_m=args.plate_diameter_m,
                            effective_diameter_px=args.effective_diameter_px,
                            phase_order=args.phase_order,
                            recover_clipped_centers=not args.no_center_recovery)
    result = analyze_video(str(args.video), PlateDetector(str(args.model)), config)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    save_json(result, str(args.output))
    print(f"{result.rep_count} reps / {len(result.repetitions)} phases")
    print(f"Calibration: {result.calibration_source} {result.calibration_details}")
    print(args.output.resolve())


if __name__ == "__main__":
    main()
