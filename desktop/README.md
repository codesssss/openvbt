# OpenVBT 桌面版 0.12.1

Apple Silicon Mac 独立本地应用。双击 `OpenVBT.app` 后打开默认浏览器，分析服务只监听 `127.0.0.1`。包内自带 Python、NumPy、OpenCV、ONNX Runtime、MediaPipe Lite、检测模型和 FFmpeg，不需要用户安装 Python 或 Homebrew。

首页有深蹲 5 次、硬拉 1 次两段真实素材。点击“用这段体验全流程”，会复制源视频并重新分析：先确认运动中的杠铃片和实际直径，再运行跟踪和分段。示例实际片径为 45 cm。不会提供伪造的已完成训练，也不会跳过找片确认。

想看骨架时，在训练详情的“人体骨架与角度”中框选训练者完整活动范围，避开其他人，确认后分析。暂停后可纠正当前帧关键点；这只改变当前帧的人工记录，不传播到整段，也不改变杠铃指标。

记录保存在 `~/Library/Application Support/OpenVBT Desktop/`，独立于旧工程的 `data/`。移动或覆盖替换 `.app` 不删除记录。示例和自己的训练都支持编辑、导出、删除整条或只删视频。浏览器偏好随浏览器保留。

退出时使用体验包的“关闭 OpenVBT 桌面版.command”。只关闭浏览器页不会自动退出分析服务。再次双击应用会重新打开现有服务，避免重复写同一个档案。日志位于数据目录的 `logs/desktop.log`。

## 构建

使用 ARM64 macOS 和 Python 3.13，安装工程 `requirements.txt`、`requirements-pose.txt` 以及 `pyinstaller==6.22.3`、`imageio-ffmpeg==0.8.1`。示例根目录需要包含工程既有的两条源视频：

- `squats/squats_sample.mp4`
- `deadlift/deadlift_sample.mp4`

运行：

```sh
python desktop/build.py --examples-root /absolute/path/to/examples \
  --work-dir /absolute/path/to/build-work --dist-dir /absolute/path/to/dist
```

输出 `dist/OpenVBT.app`。首次构建需安装打包依赖；生成后的应用执行分析无需联网。构建脚本仅复制已有示例，不自动下载视频。

程序入口 `desktop_entry.py` 接受 `--data-dir`、`--port`、`--no-open`、`--stop` 便于独立验收。默认端口 8876，占用时在后续 9 个端口寻找空闲。数据锁和健康检查保证同一档案只有一个服务。

目前在本机 Apple Silicon / macOS 26.6.2 验证；这份 ARM64 macOS 包不适用于 Windows 或 Intel Mac。分发包使用本机临时签名，未进行 Apple Developer ID 公证。
