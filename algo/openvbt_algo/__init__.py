"""OpenVBT monocular barbell tracking, calibration, and velocity analysis package."""
from .model import PlateDetector, NullPlateDetector, Detection, MEAN, STD
from .analysis import (
    FrameSample, RepMetrics, SetAnalysis,
    analyze, build_track, calibrate, smooth, median_filter, degrees_to_radians,
    MIN_SEGMENT_DISPLACEMENT_M, MIN_ROM_M, DEFAULT_PLATE_DIAMETER_M,
)
from .exact import (analyze as analyze_exact, VELOCITY_THRESHOLD_M_S,
                    MIN_RUN_FRAMES, RELATIVE_ROM_FRACTION, recover_center_y)
from .calibration import (Calibration, automatic_calibration, select_reference_frame,
                          scale_prediction_box, align_reference_track)
from .pipeline import (PipelineConfig, analyze_video, analyze_video_tracked,
                       analyze_video_auto, analyze_frames, iter_video_frames, save_json)
from .autoseed import find_seed
from .fastklt import FastKltTracker, KltParams
from .mosse import MosseTracker, MosseParams
from .hybrid import HybridTracker, HybridParams

__all__ = [
    "PlateDetector", "NullPlateDetector", "Detection", "MEAN", "STD",
    "FrameSample", "RepMetrics", "SetAnalysis",
    "analyze", "build_track", "calibrate", "smooth", "median_filter", "degrees_to_radians",
    "MIN_SEGMENT_DISPLACEMENT_M", "MIN_ROM_M", "DEFAULT_PLATE_DIAMETER_M",
    "analyze_exact", "VELOCITY_THRESHOLD_M_S", "MIN_RUN_FRAMES",
    "RELATIVE_ROM_FRACTION", "recover_center_y", "Calibration", "automatic_calibration",
    "select_reference_frame", "scale_prediction_box", "align_reference_track",
    "PipelineConfig", "analyze_video", "analyze_video_tracked", "analyze_video_auto",
    "analyze_frames", "iter_video_frames", "save_json", "find_seed",
    "FastKltTracker", "KltParams", "MosseTracker", "MosseParams",
    "HybridTracker", "HybridParams",
]
__version__ = "1.0.0"
