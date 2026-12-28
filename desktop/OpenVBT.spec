# Build via desktop/build.py; only independent application modules are included.
import os
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

project = Path(SPECPATH).parent
stage = Path(os.environ['OPENVBT_DESKTOP_STAGE'])
data = [(str(project/'ui'), 'ui'), (str(stage/'assets'), 'ui/assets'), (str(project/'model'), 'model'),
        (str(stage/'examples'), 'examples'), (str(project/'third-party'), 'third-party')]
data += collect_data_files('mediapipe')
data += collect_data_files('onnxruntime', includes=['capi/*.json'])
binaries = collect_dynamic_libs('mediapipe') + collect_dynamic_libs('onnxruntime')
binaries.append((str(stage/'bin/ffmpeg'), 'bin'))
a = Analysis([str(project/'desktop_entry.py')],
    pathex=[str(project), str(project/'algo')], binaries=binaries, datas=data,
    hiddenimports=['mediapipe.tasks.c', 'mediapipe.tasks.python.vision',
                   'onnxruntime.capi.onnxruntime_pybind11_state'],
    excludes=['pytest','IPython','notebook','tensorflow','torch','jax','PyQt5','PyQt6'],
    noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='OpenVBT Desktop',
    debug=False, strip=False, upx=False, console=False, argv_emulation=False,
    target_arch='arm64', codesign_identity=None, entitlements_file=None)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='OpenVBT Desktop')
app = BUNDLE(coll, name='OpenVBT.app', icon=str(stage/'OpenVBT.icns'),
    bundle_identifier='org.openvbt.desktop', version='0.12.2',
    info_plist={'CFBundleDisplayName':'OpenVBT 桌面版', 'CFBundleShortVersionString':'0.12.2',
                'NSHighResolutionCapable':True, 'NSCameraUsageDescription':'录制本机训练视频以进行离线分析。'})
