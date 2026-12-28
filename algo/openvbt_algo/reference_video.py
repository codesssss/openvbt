"""Sequential original-colour tracking input, independent of original libraries."""
from __future__ import annotations
import shutil
import subprocess
import tempfile
import cv2
import numpy as np

def iter_reference_frames(video, width, height):
    if min(width, height) < 2 or width % 2 or height % 2:
        raise ValueError('reference reader requires positive even dimensions')
    if hasattr(cv2, 'referenceFrames'):
        yield from cv2.referenceFrames(str(video))
        return
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        raise RuntimeError('FFmpeg is required for reference tracking on desktop')
    command = [ffmpeg, '-v', 'error', '-noautorotate', '-i', str(video),
               '-f', 'rawvideo', '-pix_fmt', 'yuv420p', 'pipe:1']
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=errors)
        try:
            size = width * height * 3 // 2
            while True:
                raw = process.stdout.read(size)
                if not raw:
                    break
                if len(raw) != size:
                    raise RuntimeError('FFmpeg returned an incomplete I420 frame')
                yield cv2.cvtColor(np.frombuffer(raw, np.uint8).reshape(height * 3 // 2, width),
                                   cv2.COLOR_YUV2BGR_YV12)
            if process.wait() != 0:
                errors.seek(0)
                raise RuntimeError('FFmpeg failed: ' + errors.read(8192).decode(errors='replace'))
        finally:
            process.stdout.close()
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
