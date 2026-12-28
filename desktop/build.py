"""Build an ARM64 Mac app without bundling user archives or test tooling."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys

project = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--examples-root', type=Path, required=True)
    parser.add_argument('--work-dir', type=Path, required=True)
    parser.add_argument('--dist-dir', type=Path, required=True)
    args = parser.parse_args()
    stage = args.work_dir.resolve()/'stage'
    stage.mkdir(parents=True, exist_ok=True)
    import cv2
    import imageio_ffmpeg
    clips = {'squats': ('squats/squats_sample.mp4', 281),
             'deadlift': ('deadlift/deadlift_sample.mp4', 280)}
    manifest = []
    for name, (relative, frame) in clips.items():
        source = args.examples_root/relative
        dest = stage/'examples'/relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, dest)
        cap = cv2.VideoCapture(str(source))
        try:
            cap.set(cv2.CAP_PROP_POS_FRAMES, frame)
            ok, image = cap.read()
            if not ok:
                raise RuntimeError('Cannot extract sample poster: '+str(source))
            h, w = image.shape[:2]
            image = cv2.resize(image, (round(w*400/h), 400))
            (stage/'assets').mkdir(parents=True, exist_ok=True)
            if not cv2.imwrite(str(stage/'assets'/f'demo-{name}.jpg'), image, [cv2.IMWRITE_JPEG_QUALITY,85]):
                raise RuntimeError('Cannot save sample poster')
            manifest.append(dict(id=name, path=relative, bytes=source.stat().st_size,
                sha256=hashlib.sha256(source.read_bytes()).hexdigest(), frames=int(cap.get(7)), fps=cap.get(5)))
        finally:
            cap.release()
    (stage/'examples/manifest.json').write_text(json.dumps(manifest, indent=2))
    (stage/'bin').mkdir(exist_ok=True)
    shutil.copy2(imageio_ffmpeg.get_ffmpeg_exe(), stage/'bin/ffmpeg')
    (stage/'bin/ffmpeg').chmod(0o755)
    iconset = stage/'OpenVBT.iconset'
    iconset.mkdir(exist_ok=True)
    for size in (16,32,128,256,512):
        for scale in (1,2):
            name = f'icon_{size}x{size}'+('@2x' if scale==2 else '')+'.png'
            subprocess.run(['sips','-z',str(size*scale),str(size*scale),str(project/'ui/assets/icon-512.png'),
                            '--out',str(iconset/name)],check=True,stdout=subprocess.DEVNULL)
    subprocess.run(['iconutil','-c','icns',str(iconset),'-o',str(stage/'OpenVBT.icns')],check=True)
    env = dict(os.environ, OPENVBT_DESKTOP_STAGE=str(stage))
    subprocess.run([sys.executable,'-m','PyInstaller','--noconfirm','--distpath',str(args.dist_dir.resolve()),
                    '--workpath',str(args.work_dir.resolve()/'pyinstaller'),str(project/'desktop/OpenVBT.spec')],
                   env=env,check=True)


if __name__ == '__main__':
    main()
