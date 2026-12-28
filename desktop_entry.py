"""Double-clickable macOS distribution; all analysis stays on localhost."""
from __future__ import annotations
import argparse
import hashlib
import json
import logging
import os
from pathlib import Path
import signal
import sys
import threading
import urllib.request
import webbrowser

VERSION = '0.12.2'


def default_data_dir():
    return Path.home() / 'Library/Application Support/OpenVBT Desktop'


def existing_service(directory, port):
    instance = hashlib.sha256(str(directory.resolve()).encode()).hexdigest()[:12]
    for number in range(port, port + 10):
        url = f'http://127.0.0.1:{number}'
        try:
            with urllib.request.urlopen(url + '/api/health', timeout=.3) as response:
                health = json.load(response)
            if health.get('instance') == instance:
                return url
        except (OSError, ValueError):
            continue
    return None


def main():
    parser = argparse.ArgumentParser(description='OpenVBT 桌面版 · 内置实拍视频')
    parser.add_argument('--data-dir', type=Path, default=default_data_dir())
    parser.add_argument('--port', type=int, default=8876)
    parser.add_argument('--no-open', action='store_true')
    parser.add_argument('--stop', action='store_true')
    args = parser.parse_args()
    directory = args.data_dir.expanduser().resolve()
    directory.mkdir(parents=True, exist_ok=True)
    running = directory / 'desktop-instance.json'
    url = existing_service(directory, args.port)
    if args.stop:
        if not url:
            return 0
        owner = json.loads(running.read_text())
        if owner.get('url') != url or type(owner.get('pid')) is not int or owner['pid'] <= 1:
            raise RuntimeError('无法确认本机服务进程，请通过程序坞退出 OpenVBT。')
        os.kill(owner['pid'], signal.SIGTERM)
        return 0
    if url:
        if not args.no_open:
            webbrowser.open(url + '/#home')
        return 0

    # Logs and training data are writable outside the app, including when the
    # bundle is moved or replaced. The bundled sample videos remain read-only.
    logs = directory / 'logs'
    logs.mkdir(exist_ok=True)
    stream = (logs / 'desktop.log').open('a', buffering=1)
    sys.stdout = sys.stderr = stream
    logging.basicConfig(stream=stream, level=logging.INFO)
    root = Path(__file__).resolve().parent
    bundled_bin = root / 'bin'
    os.environ['PATH'] = str(bundled_bin) + os.pathsep + os.environ.get('PATH', '/usr/bin:/bin')
    import serve
    for number in range(args.port, args.port + 10):
        try:
            server = serve.create_server(port=number, data_dir=directory, examples_dir=root / 'examples')
            break
        except OSError as exc:
            if exc.errno not in (48, 98):
                raise
    else:
        raise RuntimeError('启动端口被占用，请使用 --port 指定其他端口。')
    url = f'http://127.0.0.1:{server.server_port}'
    running.write_text(json.dumps(dict(pid=os.getpid(), url=url, version=VERSION)))

    def shutdown(*_):
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    print(f'OpenVBT Desktop {VERSION}: {url}\nData: {directory}', flush=True)
    if not args.no_open:
        webbrowser.open(url + '/#home')
    try:
        server.serve_forever()
    finally:
        server.server_close()
        server.application.close()
        if running.exists() and json.loads(running.read_text()).get('pid') == os.getpid():
            running.unlink()
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception:
        logging.exception('OpenVBT Desktop startup failed')
        raise
