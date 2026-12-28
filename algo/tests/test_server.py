"""本地分析服务的冒烟测试。

直接在本进程里起一个 `ThreadingHTTPServer`（端口用 0 让系统分配），
不依赖固定端口，也不会和已经在跑的 `serve.py` 冲突。
"""
from __future__ import annotations

import json
import os
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import serve  # noqa: E402

GT_ROOT = Path(os.environ["OPENVBT_GT_ROOT"]) if os.environ.get("OPENVBT_GT_ROOT") else None
needs_gt = pytest.mark.skipif(GT_ROOT is None or not GT_ROOT.is_dir(),
                              reason="设置 OPENVBT_GT_ROOT 指向真机 ground truth 目录才跑")


@pytest.fixture(scope="module")
def base_url(tmp_path_factory):
    srv = serve.create_server(port=0, data_dir=tmp_path_factory.mktemp('openvbt-server'))
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        srv.shutdown()
        srv.server_close()
        th.join(timeout=5)
        srv.application.close()


def get_json(url: str, timeout: float = 60) -> tuple[int, dict]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def post(url: str, body: bytes, timeout: float = 300) -> tuple[int, dict]:
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": "application/octet-stream"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_index_page_served(base_url):
    with urllib.request.urlopen(f"{base_url}/", timeout=30) as r:
        assert r.status == 200
        assert "text/html" in r.headers["Content-Type"]
        assert "训练分析" in r.read().decode("utf-8")


def test_static_assets_served(base_url):
    for name in ("app.css", "app.js", "manifest.webmanifest", "sw.js", "assets/BebasNeue-Regular.ttf"):
        with urllib.request.urlopen(f"{base_url}/{name}", timeout=30) as r:
            assert r.status == 200
            assert len(r.read()) > 100


def test_path_traversal_blocked(base_url):
    code, body = get_json(f"{base_url}/api/..%2f..%2fetc%2fpasswd")
    # 走不到静态分支就给 404/403，反正不能把外部文件吐出来
    assert code in (403, 404)


def test_health_reports_model(base_url):
    code, body = get_json(f"{base_url}/api/health")
    assert code == 200 and body["ok"] is True
    expected_model = serve.MODEL.is_file()
    assert body["model"] is expected_model
    if expected_model:
        assert body["detector_mode"] in ("kinedet", "generic_3out", "custom", "unloaded")
    else:
        assert body["detector_mode"] == "manual"
        assert body["model_loaded"] is False
    assert body["storage"] == "sqlite"
    assert body["api_version"] == 2


def test_rejects_empty_body(base_url):
    code, body = post(f"{base_url}/api/analyze", b"")
    assert code == 400
    assert body["ok"] is False


def test_rejects_bad_diameter(base_url):
    code, body = post(f"{base_url}/api/analyze?diameter=99", b"\x00" * 16)
    assert code == 400
    assert "直径" in body["error"]


def test_reference_mode_requires_first_frame_confirmation(base_url):
    for query in ('tracker=reference&seed_box=1,1,30,30&seed_time=1',):
        code,body=post(f'{base_url}/api/jobs?{query}',b'not a real video')
        assert code==400 and '首帧' in body['error']


def test_garbage_video_fails_cleanly(base_url):
    """不是视频的字节流要报错，不能把服务搞崩。"""
    code, body = post(f"{base_url}/api/analyze?name=x.mp4", b"not a video" * 100)
    assert code == 500
    assert body["ok"] is False
    assert body["error"]
    # 服务还活着
    assert get_json(f"{base_url}/api/health")[0] == 200


@needs_gt
def test_analyze_real_video_end_to_end(base_url):
    """真视频跑完整链路：上传 → 自动找片 → 跟踪 → 分段 → 指标。"""
    video = GT_ROOT / "squats/squats_sample.mp4"
    data = video.read_bytes()
    code, body = post(
        f"{base_url}/api/analyze?diameter=0.45&order=eccentric_first&name=squat.mp4",
        data)
    assert code == 202 and body["status"] == 'awaiting_confirmation', body.get("error")
    assert 'analysis' not in body
    preview=body['seed_preview']
    confirm=dict(revision=preview['revision'],box=preview['box'],diameter_m=.45,
                 target_confirmed=True,diameter_confirmed=True)
    code, accepted=post(f"{base_url}/api/jobs/{body['id']}/confirm",json.dumps(confirm).encode())
    assert code==202, accepted
    import time
    deadline=time.monotonic()+120
    while time.monotonic()<deadline:
        code,result=get_json(f"{base_url}/api/result/{body['id']}")
        if result['status'] not in ('queued','running'): break
        time.sleep(.1)
    body=result
    assert body['status']=='done',body.get('error')
    assert body['plate_confirmation']['diameter_m']==.45

    a = body["analysis"]
    assert a["tracking_method"] == "hybrid_klt_mosse"
    assert len(a["repetitions"]) == 10
    assert a["rep_count"] == 5 and a["complete_rep_count"] == 5
    # App 自身速度损失 17.59%
    assert abs(a["velocity_loss"] - 17.59) < 1.5
    assert len(a["bar_path"]) > 500

    seed = body["seed"]
    assert 0 <= seed["frame"] < seed["frames"]
    assert seed["selection"] == 'user_confirmed'

    # 结果能按 id 取回来
    code2, again = get_json(f"{base_url}/api/result/{body['id']}")
    assert code2 == 200 and again["ok"] is True
    assert len(again["analysis"]["repetitions"]) == 10
