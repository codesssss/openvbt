#!/usr/bin/env python3
"""OpenVBT self-hosted server: SQLite training log, queued VBT/pose analysis, and PWA."""
from __future__ import annotations
import argparse
import csv
import fcntl
import hashlib
import hmac
import html
import io
import json
import math
import mimetypes
import os
import queue
import re
import secrets
import shutil
import sys
import threading
import time
import uuid
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, parse_qsl, unquote, urlparse
from app_store import Store
from app_features import review_features
from movement_review import review_model, validate_note
from training_features import GOALS, INTENTS, coach_features, history_comparison, report_day_window, training_report
from media_export import Exports,find_ffmpeg
from pose_analysis import PoseJobs, MODEL_NAME
import pose_corrections
import pose_mechanics

ROOT = Path(__file__).resolve().parent
UI = ROOT / 'ui'
MODEL = Path(os.environ.get('OPENVBT_DETECTOR_MODEL') or (ROOT / 'model' / 'kd-gym-tiny-640.onnx'))
sys.path.insert(0, str(ROOT / 'algo'))
MAX_BODY = 512 * 1024 * 1024
_DETECTOR = None
_DETECTOR_MODE = 'unloaded'
_DETECTOR_FAILED = None
_DETECTOR_LOCK = threading.Lock()


def get_detector():
    global _DETECTOR, _DETECTOR_MODE, _DETECTOR_FAILED
    with _DETECTOR_LOCK:
        if _DETECTOR is None:
            from openvbt_algo.model import NullPlateDetector, PlateDetector
            if not Path(MODEL).is_file():
                _DETECTOR = NullPlateDetector()
                _DETECTOR_MODE = 'manual'
                _DETECTOR_FAILED = None
            else:
                try:
                    _DETECTOR = PlateDetector(str(MODEL))
                    _DETECTOR_MODE = getattr(_DETECTOR, 'backend', 'custom')
                    _DETECTOR_FAILED = None
                except Exception as exc:
                    _DETECTOR_FAILED = str(exc)
                    _DETECTOR = NullPlateDetector()
                    _DETECTOR_MODE = 'manual'
                    sys.stderr.write(f'[openvbt] detector load failed, falling back to manual box mode: {exc}\n')
    return _DETECTOR


def analyze_file(path, diameter, order, tracker, progress=None, confirmed_seed=None):
    from openvbt_algo.pipeline import PipelineConfig, analyze_video_auto, analyze_video_tracked
    if progress: progress('正在加载分析模型', .03)
    det = get_detector()
    start = time.monotonic()
    cfg = PipelineConfig(plate_diameter_m=diameter, phase_order=order, progress=progress)
    if confirmed_seed is None:
        result, seed = analyze_video_auto(str(path), det, cfg, tracker=tracker)
    else:
        import cv2
        cap = cv2.VideoCapture(str(path))
        try:
            if not cap.isOpened(): raise ValueError('无法读取视频')
            width, height = int(cap.get(3)), int(cap.get(4))
            frames, fps = int(cap.get(7)), float(cap.get(cv2.CAP_PROP_FPS))
            if min(width, height, frames) <= 0 or not math.isfinite(fps) or fps <= 0:
                raise ValueError('无法读取视频尺寸、帧数或帧率')
            if 'frame' in confirmed_seed and confirmed_seed['frame'] is not None:
                frame = int(confirmed_seed['frame'])
            else:
                frame = int(round(float(confirmed_seed['time_s']) * fps))
            box = tuple(float(v) for v in confirmed_seed['box'])
            if (len(box) != 4 or not all(math.isfinite(v) for v in box)
                    or not (0.0 <= box[0] < box[2] <= width and 0.0 <= box[1] < box[3] <= height)
                    or min(box[2] - box[0], box[3] - box[1]) < 4.0):
                raise ValueError('杠铃片确认框超出画面或尺寸无效')
            seed = dict(frame=frame, box=box, width=width, height=height, frames=frames,
                        candidates=0, score=None, selection='user_confirmed')
            if not 0 <= seed['frame'] < seed['frames']: raise ValueError('确认帧超出视频范围')
        finally: cap.release()
        result = analyze_video_tracked(str(path), det, seed['frame'], seed['box'], cfg, tracker=tracker)
    return dict(elapsed_s=round(time.monotonic()-start, 2), seed={**seed, 'box': list(seed['box'])},
        options=dict(plate_diameter_m=diameter, phase_order=order, tracker=tracker,
                     confirmed_seed=confirmed_seed), analysis=result.to_dict())


def prepare_plate(path, tracker, poster, frame=None):
    """Propose a plate, never run tracking or compute training metrics."""
    import cv2
    detector = get_detector()
    is_manual = getattr(detector, 'backend', None) == 'manual'
    suggested = None
    if frame is None and tracker != 'reference' and not is_manual:
        from openvbt_algo.autoseed import find_seed
        suggested = find_seed(str(path), detector, score_threshold=0.45)
    cap = cv2.VideoCapture(str(path))
    try:
        if not cap.isOpened(): raise ValueError('无法读取视频，请换用常见 MP4 编码。')
        width, height = int(cap.get(3)), int(cap.get(4))
        frames, fps = int(cap.get(7)), float(cap.get(5))
        if min(width, height, frames) <= 0 or not math.isfinite(fps) or fps <= 0:
            raise ValueError('无法读取视频尺寸、帧数或帧率')
        default_frame = (0 if tracker == 'reference' else frames // 2) if is_manual else 0
        frame = suggested['frame'] if suggested else (default_frame if frame is None else frame)
        if not isinstance(frame, int) or isinstance(frame, bool) or not 0 <= frame < frames:
            raise ValueError('预览帧超出视频范围')
        if tracker == 'reference' and frame != 0: raise ValueError('首帧跟踪模式只能确认第 0 帧')
        cap.set(cv2.CAP_PROP_POS_FRAMES, frame)
        ok, image = cap.read()
        if not ok: raise ValueError('无法读取预览帧，请换一帧或重新导入视频。')
    finally:
        cap.release()
    candidates = []
    if not is_manual:
        for detection in detector.detect(cv2.cvtColor(image, cv2.COLOR_BGR2RGB), .45):
            box = [max(0., min(float(v), float(width if i % 2 == 0 else height))) for i, v in enumerate(detection.box)]
            if len(box) == 4 and all(math.isfinite(v) for v in box) and min(box[2]-box[0], box[3]-box[1]) >= 4:
                candidates.append(dict(box=box, score=float(detection.score)))
    selected = list(suggested['box']) if suggested else (candidates[0]['box'] if candidates else None)
    if not cv2.imwrite(str(poster), image): raise ValueError('无法保存选片预览')
    return dict(frame=frame, frames=frames, fps=fps, width=width, height=height,
                candidates=candidates, box=selected, tracker=tracker,
                revision=uuid.uuid4().hex[:12],
                selection='manual_required' if is_manual else 'automatic_unconfirmed')


EXAMPLES = {
    'squats': ('深蹲 · 5 次', 'squats/squats_sample.mp4', 'squat', 'eccentric_first'),
    'deadlift': ('硬拉 · 1 次', 'deadlift/deadlift_sample.mp4', 'deadlift', 'concentric_first'),
}
EXAMPLE_LIFTER_REGIONS = {'squats': [.38, 0, 1, .86], 'deadlift': [0, 0, .84, .56]}


def public_record(item, full=False, store=None):
    payload = item['payload'] or {}
    analysis = payload.get('analysis', {})
    summary = json.loads(item['summary']) if 'summary' in item else Store.summary(payload, item['metadata'])
    out = {k:item[k] for k in ('id','created_at','updated_at','status','progress','stage','metadata','error')}
    out.update(has_video=bool(item['video'] and Path(item['video']).is_file()),
        poster_url=f"/api/poster/{item['id']}" if item['poster'] else None,
        media_url=f"/api/media/{item['id']}",
        summary=summary)
    if full:
        out.update(payload)
        example_region = EXAMPLE_LIFTER_REGIONS.get((item.get('options') or {}).get('example_id'))
        if example_region is not None:
            out['example_lifter_region'] = example_region
        out['review']=review_features(item['metadata'],analysis,payload)
        facts = out['review']['insights']
        out['review']['coach'] = coach_features(item['metadata'], analysis, facts)
        out['review']['movement'] = movement_record(item, store)
        if store and item['status'] == 'done':
            out['review']['history'] = history_comparison(item, store.prior(item), facts)
    return out


def movement_record(item, store=None, starts=None):
    model = review_model(item, starts)
    if store and model['status'] == 'ready':
        selected = [p['start_frame'] for p in model['pair']]
        saved = store.movement_review(item['id'], selected)
        if saved:
            model = review_model(item, selected, saved)
    return model


class Application:
    def __init__(self, directory, examples_dir=None):
        directory=Path(directory)
        directory.mkdir(parents=True,exist_ok=True)
        self.lock=(directory/'.service.lock').open('a+')
        try:
            fcntl.flock(self.lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            self.lock.close()
            raise RuntimeError('这份训练档案已经由另一个 OpenVBT 服务打开。')
        self.store = Store(directory)
        self.exports = Exports(self.store)
        self.poses = PoseJobs(self.store, ROOT/'model'/MODEL_NAME)
        self.examples_dir = Path(examples_dir) if examples_dir else None
        self.access_password = os.environ.get('OPENVBT_ACCESS_PASSWORD', '')
        self._auth_lock = threading.Lock()
        self._auth_failures = {}
        self._sessions_file = directory / '.sessions.json'
        self._sessions = {}
        self._session_ttl = 15552000
        if self.access_password:
            sec_file = directory / '.session_secret'
            if sec_file.is_file():
                self._session_secret = sec_file.read_text(encoding='utf-8').strip().encode('utf-8')
            else:
                secret_hex = secrets.token_hex(32)
                sec_file.write_text(secret_hex, encoding='utf-8')
                try:
                    sec_file.chmod(0o600)
                except OSError:
                    pass
                self._session_secret = secret_hex.encode('utf-8')
            self._pw_digest = hmac.new(self._session_secret, b'openvbt-pw:' + self.access_password.encode('utf-8'), hashlib.sha256).hexdigest()
            self._load_sessions()
        else:
            self._session_secret = b''
            self._pw_digest = ''
        self.jobs = queue.Queue(maxsize=8)
        self.confirm_lock = threading.Lock()
        self.worker = threading.Thread(target=self._work, daemon=True, name='openvbt-analysis')
        self.worker.start()

    def _load_sessions(self):
        if not self._sessions_file.is_file():
            return
        try:
            data = json.loads(self._sessions_file.read_text(encoding='utf-8'))
            if data.get('pw') != self._pw_digest:
                self._sessions = {}
                return
            now = time.time()
            self._sessions = {k: float(v) for k, v in (data.get('tokens') or {}).items() if float(v) > now}
        except Exception:
            self._sessions = {}

    def _save_sessions(self):
        payload = json.dumps({'pw': self._pw_digest, 'tokens': self._sessions})
        tmp = self._sessions_file.with_name('.sessions.tmp')
        tmp.write_text(payload, encoding='utf-8')
        try:
            tmp.chmod(0o600)
        except OSError:
            pass
        tmp.replace(self._sessions_file)

    def issue_session(self):
        token = secrets.token_urlsafe(32)
        now = time.time()
        with self._auth_lock:
            self._sessions = {k: v for k, v in self._sessions.items() if v > now}
            if len(self._sessions) >= 32:
                oldest = sorted(self._sessions.items(), key=lambda kv: kv[1])[:-31]
                for k, _ in oldest:
                    self._sessions.pop(k, None)
            self._sessions[token] = now + self._session_ttl
            self._save_sessions()
        return token

    def verify_session(self, token):
        if not token:
            return False
        now = time.time()
        with self._auth_lock:
            matched = None
            for k, exp in list(self._sessions.items()):
                if exp <= now:
                    self._sessions.pop(k, None)
                elif hmac.compare_digest(token, k):
                    matched = k
            return matched is not None

    def revoke_session(self, token):
        if not token:
            return
        with self._auth_lock:
            removed = False
            for k in list(self._sessions):
                if hmac.compare_digest(token, k):
                    self._sessions.pop(k, None)
                    removed = True
            if removed:
                self._save_sessions()

    def is_rate_limited(self, ip):
        now = time.monotonic()
        with self._auth_lock:
            hits = [t for t in self._auth_failures.get(ip, []) if now - t < 300.0]
            if hits:
                self._auth_failures[ip] = hits
            else:
                self._auth_failures.pop(ip, None)
            return len(hits) >= 10

    def record_failure(self, ip):
        now = time.monotonic()
        with self._auth_lock:
            hits = [t for t in self._auth_failures.get(ip, []) if now - t < 300.0]
            hits.append(now)
            self._auth_failures[ip] = hits

    def clear_failures(self, ip):
        with self._auth_lock:
            self._auth_failures.pop(ip, None)

    def _needs_mobile_normalize(self, path):
        if path.suffix.lower() != '.mp4':
            return True
        ffmpeg = find_ffmpeg()
        ffprobe = shutil.which('ffprobe') or (str(Path(ffmpeg).with_name('ffprobe')) if ffmpeg and Path(ffmpeg).with_name('ffprobe').is_file() else None)
        if not ffprobe:
            return False
        import subprocess
        try:
            proc = subprocess.run([ffprobe, '-v', 'error', '-select_streams', 'v:0',
                '-show_entries', 'stream=codec_name,width,height,avg_frame_rate',
                '-of', 'json', str(path)], capture_output=True, text=True, timeout=15)
            if proc.returncode != 0:
                return True
            streams = json.loads(proc.stdout).get('streams') or []
            if not streams:
                return False
            st = streams[0]
            if st.get('codec_name') != 'h264':
                return True
            w, h = int(st.get('width') or 0), int(st.get('height') or 0)
            if w > 0 and h > 0 and min(w, h) > 1080:
                return True
            rate = str(st.get('avg_frame_rate') or '30/1')
            if '/' in rate:
                a, b = rate.split('/', 1)
                fps = float(a) / float(b) if float(b) else 30.0
            else:
                fps = float(rate)
            return fps > 40.0
        except Exception:
            return False

    def submit(self, path, metadata, options, rid):
        self.store.create(rid, metadata, options, path)
        try: self.jobs.put_nowait(rid)
        except queue.Full:
            self.store.delete(rid)
            raise ValueError('分析队列已满，请稍后重试。')
        return self.store.get(rid)

    def _work(self):
        while True:
            rid = self.jobs.get()
            if rid is None:
                self.jobs.task_done()
                return
            try:
                item = self.store.get(rid)
                self.store.update(rid, status='running', stage='开始分析', progress=.01)
                def progress(stage, value): self.store.update(rid, stage=stage, progress=value)
                src_video = Path(item['video'])
                suffix_low = src_video.suffix.lower()
                need_norm = suffix_low == '.webm'
                if not need_norm and os.environ.get('OPENVBT_NORMALIZE_MOBILE') == '1':
                    need_norm = self._needs_mobile_normalize(src_video)
                if need_norm:
                    import subprocess
                    ffmpeg=find_ffmpeg()
                    if not ffmpeg: raise ValueError('WEBM 相机视频需要 ffmpeg 预处理，请安装后重试。')
                    progress('正在整理视频格式' if suffix_low != '.webm' else '正在整理相机视频',.02)
                    dest = self.store.media/(rid+'.mp4')
                    tmp_out = self.store.media/(rid+'.norm.mp4') if src_video.resolve() == dest.resolve() else dest
                    try:
                        cmd = [ffmpeg,'-hide_banner','-loglevel','error','-y','-i',str(src_video),
                            '-map','0:v:0','-map','0:a:0?']
                        if suffix_low != '.webm':
                            cmd += ['-vf', "scale='if(gte(iw,ih),-2,min(720,iw))':'if(gte(iw,ih),min(720,ih),-2)',pad=ceil(iw/2)*2:ceil(ih/2)*2"]
                        cmd += ['-r','30','-fps_mode','cfr','-c:v','libx264',
                            '-preset','veryfast','-crf','20','-pix_fmt','yuv420p','-c:a','aac',
                            '-movflags','+faststart',str(tmp_out)]
                        subprocess.run(cmd,check=True,capture_output=True,timeout=240)
                        if tmp_out != dest:
                            tmp_out.replace(dest)
                    except Exception:
                        tmp_out.unlink(missing_ok=True)
                        raise ValueError('相机视频预处理失败，请重新录制或改用 MP4 视频。')
                    if src_video.resolve() != dest.resolve():
                        src_video.unlink(missing_ok=True)
                    self.store.update(rid,video=str(dest));item['video']=str(dest)
                opts = item['options']
                if opts.get('requires_confirmation') and not opts.get('plate_confirmation'):
                    progress('正在寻找候选杠铃片，请稍后确认', .08)
                    poster = self.store.media / (rid+'.jpg')
                    preview = prepare_plate(item['video'], opts['tracker'], poster)
                    preview['diameter_m'] = opts['plate_diameter_m']
                    self.store.update(rid, status='awaiting_confirmation', stage='请确认训练中的杠铃片和实际直径',
                        progress=.2, poster=str(poster), payload=dict(seed_preview=preview))
                    continue
                automatic_pose = bool(opts.get('plate_confirmation'))
                extra = dict(confirmed_seed=opts['confirmed_seed']) if opts.get('confirmed_seed') else {}
                def bar_progress(stage,value):
                    progress(stage, .2+.49*value if automatic_pose else value)
                payload = analyze_file(item['video'], opts['plate_diameter_m'], opts['phase_order'], opts['tracker'], bar_progress, **extra)
                if opts.get('plate_confirmation'):
                    payload['plate_confirmation'] = opts['plate_confirmation']
                if automatic_pose:
                    self.store.update(rid,payload=payload,stage='正在定位训练者',progress=.7)
                    self.poses.automatic(item,payload,lambda p:progress('正在分析骨架与角度',.74+.22*p))
                progress('正在保存训练记录', .97)
                poster = None
                try:
                    import cv2
                    cap = cv2.VideoCapture(item['video'])
                    try:
                        cap.set(cv2.CAP_PROP_POS_FRAMES, payload['seed']['frame'])
                        ok, image = cap.read()
                        if ok:
                            h,w = image.shape[:2]
                            image = cv2.resize(image, (max(1,int(w*min(1,600/h))), min(h,600)))
                            poster = self.store.media / (rid+'.jpg')
                            if not cv2.imwrite(str(poster), image): poster = None
                    finally: cap.release()
                except Exception: pass
                video = item['video']
                if not opts.get('save_video', True):
                    Path(video).unlink(missing_ok=True)
                    video = None
                self.store.update(rid, payload=payload, status='done', stage='分析完成', progress=1,
                    video=video, poster=str(poster) if poster else None)
            except Exception as exc:
                self.store.update(rid, status='error', stage='分析未完成', error=str(exc))
            finally: self.jobs.task_done()

    def close(self):
        self.jobs.join()
        self.jobs.put(None)
        self.worker.join(timeout=5)
        self.poses.close()
        self.exports.close()
        self.lock.close()

    def delete_records(self, ids, mode='record'):
        if (mode not in ('record', 'video') or not isinstance(ids, list) or not 1 <= len(ids) <= 100
                or any(not isinstance(rid, str) or not re.fullmatch(r'[a-f0-9]{12}', rid) for rid in ids)):
            raise ValueError('请选择 1–100 条记录和有效的删除方式')
        ids = list(dict.fromkeys(ids))
        with self.confirm_lock, self.exports.lock, self.poses.lock:
            items = [self.store.get(rid) for rid in ids]
            if any(item is None for item in items): raise ValueError('部分记录已不存在，请刷新后重试')
            if any(item['status'] in ('queued', 'running') or self.exports.busy(item['id']) or self.poses.busy(item['id']) for item in items):
                raise ValueError('请等所选记录的分析或视频导出完成后再删除')
            if mode == 'video' and any(item['status'] != 'done' for item in items):
                raise ValueError('尚未完成的记录请使用删除整条记录')
            for item in items:
                self.exports.remove(item['id'])
                if mode == 'record': self.store.delete(item['id'])
                else: self.store.remove_video(item['id'])
        return dict(deleted_ids=ids, mode=mode)


def validate_metadata(value):
    out = {}
    for key,default,limit in (('title','训练记录',100),('exercise','other',40),('notes','',2000),('filename','video.mp4',180)):
        out[key] = str(value.get(key, default)).strip()[:limit] or default
    for key,upper in (('weight_kg',1500),('rpe',10)):
        number = value.get(key)
        out[key] = None if number in (None,'') else float(number)
        if out[key] is not None and (not math.isfinite(out[key]) or not 0 <= out[key] <= upper):
            raise ValueError('重量或 RPE 超出有效范围')
    tags=value.get('tags',[])
    if isinstance(tags,str): tags=tags.split(',') if tags else []
    if not isinstance(tags,list) or len(tags)>20 or any(not isinstance(t,str) or not re.fullmatch(r'custom_[a-f0-9]{12}',t) for t in tags):
        raise ValueError('标签无效')
    out['tags']=list(dict.fromkeys(tags))
    if 'to_failure' in value and not isinstance(value['to_failure'],bool): raise ValueError('力竭确认无效')
    out['to_failure']=value.get('to_failure',False)
    reps=value.get('rm_reps')
    out['rm_reps']=None if reps in (None,'') else int(reps)
    if out['rm_reps'] is not None and (float(reps)!=out['rm_reps'] or not 1<=out['rm_reps']<=10): raise ValueError('估算次数须为 1–10 的整数')
    out['variation'] = str(value.get('variation') or '').strip()[:60]
    out['goal'] = value.get('goal') or None
    out['concentric_intent'] = value.get('concentric_intent') or 'unknown'
    out['progression_rule'] = value.get('progression_rule') or 'hold'
    if out['goal'] not in (*GOALS, None) or out['concentric_intent'] not in INTENTS or out['progression_rule'] not in ('hold','increase'):
        raise ValueError('训练目标、发力方式或进阶规则无效')
    for key, lower, upper in [('rir',0,4),('planned_reps',1,100),('target_rir_min',0,4),
                              ('target_rir_max',0,4),('rest_seconds',30,900)]:
        number = value.get(key)
        if number in (None,''): out[key] = None; continue
        if isinstance(number, bool): raise ValueError('训练计划须填写有效整数')
        n = float(number)
        if not math.isfinite(n) or not lower <= n <= upper or int(n) != n:
            raise ValueError('RIR、计划次数或休息时间超出范围')
        out[key] = int(n)
    if (out['target_rir_min'] is None) != (out['target_rir_max'] is None): raise ValueError('请同时填写目标余力上下限')
    if out['target_rir_min'] is not None and out['target_rir_min'] > out['target_rir_max']: raise ValueError('目标余力下限不能大于上限')
    number = value.get('increment_kg')
    out['increment_kg'] = None if number in (None,'') else float(number)
    if out['increment_kg'] is not None and (isinstance(number,bool) or not math.isfinite(out['increment_kg']) or not 0 < out['increment_kg'] <= 25):
        raise ValueError('单次加重须大于 0 且不超过 25 kg')
    if out['progression_rule']=='increase' and out['increment_kg'] is None: raise ValueError('请填写你希望每次增加的重量')
    return out


class Handler(BaseHTTPRequestHandler):
    server_version = 'OpenVBT/1.0'
    @property
    def app(self): return self.server.application

    def _json(self, value, status=200, headers=None):
        self._bytes(json.dumps(value,ensure_ascii=False,allow_nan=False).encode(), 'application/json; charset=utf-8', status, headers=headers)

    def _bytes(self, body, content_type, status=200, filename=None, headers=None):
        self.send_response(status)
        self.send_header('Content-Type',content_type)
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        if filename: self.send_header('Content-Disposition',f'attachment; filename="{filename}"')
        if headers:
            for k,v in headers.items(): self.send_header(k,v)
        self.end_headers()
        if self.command!='HEAD':
            try: self.wfile.write(body)
            except (BrokenPipeError,ConnectionResetError): pass

    def _trust_proxy(self):
        return os.environ.get('OPENVBT_TRUST_PROXY') == '1'

    def _client_ip(self):
        peer=self.client_address[0] if self.client_address else '0.0.0.0'
        if self._trust_proxy():
            fwd=(self.headers.get('X-Real-IP') or self.headers.get('X-Forwarded-For','').split(',')[0]).strip()
            if fwd: return fwd
        return peer

    def _session_cookie_value(self):
        raw=self.headers.get('Cookie','')
        if not raw: return ''
        cookie=SimpleCookie()
        try: cookie.load(raw)
        except Exception: return ''
        morsel=cookie.get('openvbt_session')
        return morsel.value if morsel and morsel.value else ''

    def _is_authed(self):
        return self.app.verify_session(self._session_cookie_value())

    def _is_public_path(self, path):
        if path in ('/login','/manifest.webmanifest','/assets/icon.svg','/assets/icon-192.png','/assets/icon-512.png','/assets/apple-touch-icon.png'):
            return True
        return bool(re.fullmatch(r'/assets/(Rubik|LuckiestGuy)[^/]*\.ttf', path))

    def _send_login_page(self, status=200, error=''):
        en=not re.search(r'\bzh\b', self.headers.get('Accept-Language','zh'), re.I)
        ttl='OpenVBT · 登录' if not en else 'OpenVBT · Sign in'
        sub='输入访问口令以进入你的本机训练库' if not en else 'Enter your passphrase to unlock your training log'
        lbl='访问口令' if not en else 'Passphrase'
        ph='请输入口令' if not en else 'Enter passphrase'
        btn='解锁进入' if not en else 'Unlock'
        err_html=f'<p class="err" role="alert">{html.escape(error)}</p>' if error else ''
        doc=f'''<!doctype html><html lang="{'en' if en else 'zh-CN'}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><meta name="apple-mobile-web-app-capable" content="yes"><meta name="theme-color" content="#74A6FF"><title>{ttl}</title><link rel="icon" type="image/svg+xml" href="/assets/icon.svg"><link rel="apple-touch-icon" href="/assets/apple-touch-icon.png"><style>@font-face{{font-family:Rubik;src:url('/assets/Rubik-Medium.ttf');font-weight:500}}@font-face{{font-family:Rubik;src:url('/assets/Rubik-Bold.ttf');font-weight:700}}@font-face{{font-family:Luckiest;src:url('/assets/LuckiestGuy-Regular.ttf')}}*{{box-sizing:border-box}}body{{margin:0;min-height:100dvh;display:grid;place-items:center;padding:24px;background:#74a6ff;color:#141414;font:14px/1.5 Rubik,-apple-system,BlinkMacSystemFont,'PingFang SC',sans-serif}}.card{{width:100%;max-width:360px;background:#fffcf4;border:2px solid #141414;border-radius:14px;box-shadow:6px 6px 0 #141414;padding:26px 24px}}.logo{{font-family:Luckiest,sans-serif;font-size:38px;line-height:1;letter-spacing:-0.5px;margin:0 0 6px}}p.sub{{margin:0 0 18px;font-size:12px;color:#555a64}}label{{display:block;font-size:12px;font-weight:700;margin-bottom:14px}}input{{width:100%;margin-top:6px;padding:11px 12px;border:2px solid #141414;border-radius:8px;background:#fffef9;font-size:15px}}button{{width:100%;padding:12px 16px;background:#ff6c02;color:#141414;border:2px solid #141414;border-radius:8px;box-shadow:3px 3px 0 #141414;font-size:14px;font-weight:700;cursor:pointer}}button:active{{transform:translate(2px,2px);box-shadow:1px 1px 0 #141414}}.err{{margin:0 0 12px;padding:9px 11px;background:#ffddd4;border:1.5px solid #b04b39;border-radius:7px;font-size:12px;color:#7a2214}}</style></head><body><main class="card"><div class="logo">OPENVBT</div><p class="sub">{sub}</p>{err_html}<form method="POST" action="/login"><label>{lbl}<input name="password" type="password" autocomplete="current-password" placeholder="{ph}" autofocus required></label><button type="submit">{btn}</button></form></main></body></html>'''
        self._bytes(doc.encode('utf-8'), 'text/html; charset=utf-8', status, headers={'X-OpenVBT-Auth-Page':'1'})

    def _require_auth(self, path):
        if not self.app.access_password:
            return True
        if self._is_public_path(path) or self._is_authed():
            return True
        if path.startswith('/api/') or self.command not in ('GET','HEAD'):
            self._json(dict(ok=False,error='请先登录'),401)
            return False
        self._send_login_page(200)
        return False

    def _redirect(self, location, cookie=None):
        self.send_response(303)
        self.send_header('Location', location)
        self.send_header('Content-Length', '0')
        self.send_header('Cache-Control', 'no-store')
        if cookie:
            self.send_header('Set-Cookie', cookie)
        self.end_headers()

    def _session_cookie_flags(self):
        secure=(os.environ.get('OPENVBT_SECURE_COOKIE')=='1'
                or (self._trust_proxy() and self.headers.get('X-Forwarded-Proto','').lower()=='https'))
        return '; HttpOnly; SameSite=Lax; Path=/' + ('; Secure' if secure else '')

    def _handle_login_post(self):
        if not self._check_origin(): return
        ip=self._client_ip()
        is_json='application/json' in (self.headers.get('Content-Type') or '').lower()
        en=not re.search(r'\bzh\b', self.headers.get('Accept-Language','zh'), re.I)
        if self.app.is_rate_limited(ip):
            msg='尝试次数过多，请 5 分钟后再试' if not en else 'Too many failed attempts. Wait 5 minutes.'
            if is_json: self._json(dict(ok=False,error=msg),429)
            else: self._send_login_page(429, msg)
            return
        size=int(self.headers.get('Content-Length','0') or 0)
        if not 0<size<=8192:
            if is_json: self._json(dict(ok=False,error='请求大小无效'),400)
            else: self._send_login_page(400, '请求无效' if not en else 'Invalid request')
            return
        raw=self.rfile.read(size).decode('utf-8', errors='replace')
        if is_json:
            try: pw=str(json.loads(raw).get('password',''))
            except Exception: pw=''
        else:
            pw=dict(parse_qsl(raw, keep_blank_values=True)).get('password','')
        if hmac.compare_digest(pw.encode('utf-8'), self.app.access_password.encode('utf-8')):
            self.app.clear_failures(ip)
            token=self.app.issue_session()
            cookie=f'openvbt_session={token}; Max-Age={self.app._session_ttl}{self._session_cookie_flags()}'
            if is_json: self._json(dict(ok=True),200,headers={'Set-Cookie':cookie})
            else: self._redirect('/', cookie)
        else:
            self.app.record_failure(ip)
            msg='口令不正确，请重试' if not en else 'Incorrect passphrase.'
            if is_json: self._json(dict(ok=False,error=msg),401)
            else: self._send_login_page(401, msg)

    def _handle_logout_post(self):
        if not self._check_origin(): return
        self.app.revoke_session(self._session_cookie_value())
        cookie=f'openvbt_session=; Max-Age=0{self._session_cookie_flags()}'
        self._redirect('/login', cookie)

    def _file(self, path, video=False, filename=None):
        if not path or not Path(path).is_file():
            self._json(dict(ok=False,error='文件不存在或未保留视频'),404)
            return
        path = Path(path)
        size = path.stat().st_size
        start,end,status = 0,size-1,200
        requested = self.headers.get('Range') if video else None
        if requested:
            match = re.fullmatch(r'bytes=(\d*)-(\d*)',requested)
            try:
                if not match or not any(match.groups()): raise ValueError()
                a,b = match.groups()
                if a:
                    start = int(a)
                    end = min(size-1,int(b)) if b else size-1
                else:
                    if int(b)<=0: raise ValueError()
                    start = max(0,size-int(b))
                if start>end or start>=size: raise ValueError()
            except ValueError:
                self.send_response(416)
                self.send_header('Content-Range',f'bytes */{size}')
                self.send_header('Content-Length','0')
                self.end_headers()
                return
            status = 206
        ctype = mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
        ext = path.suffix.lower()
        if ext=='.js': ctype='text/javascript; charset=utf-8'
        elif ext=='.css': ctype='text/css; charset=utf-8'
        elif ext=='.svg': ctype='image/svg+xml'
        elif ext=='.webmanifest': ctype='application/manifest+json'
        elif ext=='.png': ctype='image/png'
        elif ext=='.ttf': ctype='font/ttf'
        self.send_response(status)
        if filename:self.send_header('Content-Disposition',f'attachment; filename="{filename}"')
        for k,v in [('Content-Type',ctype),('Content-Length',str(end-start+1)),('Accept-Ranges','bytes'),
                    ('X-Content-Type-Options','nosniff'),('Cache-Control','no-store' if video else 'no-cache')]:
            self.send_header(k,v)
        if status==206: self.send_header('Content-Range',f'bytes {start}-{end}/{size}')
        self.end_headers()
        if self.command!='HEAD':
            try:
                with path.open('rb') as stream:
                    stream.seek(start)
                    remaining=end-start+1
                    while remaining:
                        data=stream.read(min(remaining,1<<20))
                        if not data: break
                        self.wfile.write(data)
                        remaining-=len(data)
            except (BrokenPipeError,ConnectionResetError): pass

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        url=urlparse(self.path)
        path=unquote(url.path)
        if path=='/healthz':
            self._json(dict(ok=True))
            return
        if self.app.access_password and path=='/login':
            if self._is_authed(): self._redirect('/')
            else: self._send_login_page(200)
            return
        if not self._require_auth(path): return
        if path=='/api/health':
            model_exists = Path(MODEL).is_file()
            model_loaded = _DETECTOR is not None and _DETECTOR_MODE != 'manual'
            detector_mode = _DETECTOR_MODE if _DETECTOR is not None else ('unloaded' if model_exists else 'manual')
            pose_ready = (ROOT / 'model' / 'rtmpose_t_halpe26.onnx').is_file() or (ROOT / 'model' / MODEL_NAME).is_file()
            self._json(dict(ok=True,api_version=2,model=model_exists,model_loaded=model_loaded,
                detector_mode=detector_mode,
                pose_ready=pose_ready,
                model_error=_DETECTOR_FAILED,queued=self.app.jobs.qsize(),storage='sqlite',
                video_export=bool(find_ffmpeg()),
                instance=hashlib.sha256(str(self.app.store.directory.resolve()).encode()).hexdigest()[:12]))
            return
        if path=='/api/sets':
            revision, items = self.app.store.snapshot(parse_qs(url.query).get('revision', [None])[0])
            if items is None:
                self._json(dict(ok=True,revision=revision,unchanged=True))
            else:
                self._json(dict(ok=True,revision=revision,sets=[public_record(i) for i in items]))
            return
        if path=='/api/next-plan':
            self._json(dict(ok=True, draft=self.app.store.draft()))
            return
        if path=='/api/training-report':
            try:
                q=parse_qs(url.query)
                day, offset = q.get('day',[''])[0], int(q.get('offset',['0'])[0])
                start, end = report_day_window(day, offset)
                report = training_report(self.app.store.completed_between(start, end), day, offset)
                self._json(dict(ok=True, **report))
            except (ValueError,TypeError,OverflowError): self._json(dict(ok=False,error='日期或时区无效'),400)
            return
        if path=='/api/catalog':
            self._json(dict(ok=True,**self.app.store.catalog()))
            return
        match=re.fullmatch(r'/api/keyframe/([a-f0-9]{12})/(\d+)\.jpg',path)
        if match:
            item=self.app.store.get(match[1]);frame=int(match[2])
            try:
                if not item or item['status']!='done' or not item['video']:raise ValueError('本组未保留视频')
                if not 0<=frame<item['payload']['seed']['frames']:raise ValueError('帧号超出范围')
                import cv2
                cap=cv2.VideoCapture(item['video'])
                try:
                    cap.set(cv2.CAP_PROP_POS_FRAMES,frame);ok,image=cap.read()
                finally:cap.release()
                if not ok:raise ValueError('无法读取这一帧')
                ok,data=cv2.imencode('.jpg',image,[cv2.IMWRITE_JPEG_QUALITY,92])
                if not ok:raise ValueError('截图失败')
                self._bytes(data.tobytes(),'image/jpeg',filename=f'openvbt-{item["id"]}-f{frame}.jpg' if 'download' in parse_qs(url.query) else None)
            except ValueError as exc:self._json(dict(ok=False,error=str(exc)),400)
            return
        match=re.fullmatch(r'/api/video-export/([a-f0-9]{12})',path)
        if match:
            rid=match[1];scope=parse_qs(url.query).get('scope',['cycle'])[0]
            try:
                if not self.app.store.get(rid):self._json(dict(ok=False,error='没有这条记录'),404);return
                state=self.app.exports.status(rid,scope)
                if 'download' in parse_qs(url.query):
                    if state['status']!='done':self._json(dict(ok=False,error='视频导出尚未完成'),409)
                    else:self._file(self.app.exports.directory/(self.app.exports.key(rid,scope)+'.mp4'),True,filename=f'openvbt-{rid}-overlay.mp4')
                else:self._json(dict(ok=True,**state))
            except ValueError as exc:self._json(dict(ok=False,error=str(exc)),400)
            return
        pose_match=re.fullmatch(r'/api/pose/([a-f0-9]{12})',path)
        if pose_match:
            item=self.app.store.get(pose_match[1])
            if not item: self._json(dict(ok=False,error='没有这条记录'),404)
            else:
                state=self.app.poses.state(pose_match[1],True)
                if state.get('status')=='done' and state.get('result') and item.get('payload'):
                    try:
                        state['result']['mechanics']=pose_mechanics.analyze_mechanics(item,state['result'])
                    except Exception:
                        pass
                self._json(dict(ok=True,**state))
            return
        correction_match=re.fullmatch(r'/api/pose-correction/([a-f0-9]{12})/(\d+)',path)
        if correction_match:
            self._pose_correction(correction_match[1],int(correction_match[2]))
            return
        movement_match=re.fullmatch(r'/api/movement-review/([a-f0-9]{12})',path)
        if movement_match:
            item=self.app.store.get(movement_match[1])
            if not item or item['status']!='done':
                self._json(dict(ok=False,error='没有已完成的训练记录'),404);return
            try:
                q=parse_qs(url.query)
                starts=[int(q[k][0]) for k in ('a','b')] if 'a' in q or 'b' in q else None
                self._json(dict(ok=True,review=movement_record(item,self.app.store,starts)))
            except (ValueError,TypeError,KeyError) as exc:
                self._json(dict(ok=False,error=str(exc)),400)
            return
        if path=='/api/examples':
            items=[]
            if self.app.examples_dir:
                items=[dict(id=k,title=v[0]) for k,v in EXAMPLES.items() if (self.app.examples_dir/v[1]).is_file()]
            self._json(dict(ok=True,examples=items))
            return
        match=re.fullmatch(r'/api/(result|jobs|media|poster|export)/([a-f0-9]{12})',path)
        if match:
            kind,rid=match.groups()
            item=self.app.store.get(rid)
            if item is None: self._json(dict(ok=False,error='没有这条记录'),404)
            elif kind in ('result','jobs'): self._json(dict(ok=True,**public_record(item,kind=='result', self.app.store)))
            elif kind in ('media','poster'): self._file(item['video' if kind=='media' else 'poster'],kind=='media')
            elif item['status']!='done': self._json(dict(ok=False,error='分析尚未完成'),409)
            else: self._export(item,parse_qs(url.query).get('format',['json'])[0])
            return
        if path.startswith('/api/'):
            self._json(dict(ok=False,error='未知接口'),404)
            return
        if path in ('/','/index.html','/live.html'): path='/index.html'
        target=(UI/path.lstrip('/')).resolve()
        if UI.resolve() not in target.parents:
            self._json(dict(ok=False,error='越界路径'),403)
            return
        self._file(target)

    def _export(self,item,kind):
        rid=item['id']
        if kind=='json':
            self._bytes(json.dumps(public_record(item,True,self.app.store),ensure_ascii=False,indent=2).encode(),
                'application/json; charset=utf-8',filename=f'openvbt-{rid}.json')
        elif kind=='csv':
            stream=io.StringIO(newline='')
            writer=csv.writer(stream)
            analysis=item['payload']['analysis'];review=review_features(item['metadata'],analysis)
            writer.writerow(['rep','phase','start_frame','end_frame','duration_ms','rom_m','average_velocity_m_s','peak_velocity_m_s',
                             'peak_velocity_frame','peak_mean_ratio','pause_before_ms','estimated_1rm_kg'])
            previous_end=-1
            for rep in sorted(analysis['repetitions'],key=lambda p:p['start_frame']):
                pause=sum(p['duration_ms'] for p in review['pauses'] if previous_end<=p['start_frame'] and p['end_frame']<=rep['start_frame'])
                writer.writerow([rep[k] for k in ('rep_number','kind','start_frame','end_frame','duration_ms',
                    'range_of_motion','average_velocity','peak_velocity')]+[rep.get('peak_velocity_frame'),
                    rep.get('peak_velocity_height'),pause,review['estimate_1rm']['value_kg']])
                previous_end=rep['end_frame']
            self._bytes(stream.getvalue().encode('utf-8-sig'),'text/csv; charset=utf-8',filename=f'openvbt-{rid}.csv')
        else: self._json(dict(ok=False,error='导出格式无效'),400)

    def _check_origin(self):
        origin=self.headers.get('Origin')
        if origin and urlparse(origin).netloc!=self.headers.get('Host'):
            self._json(dict(ok=False,error='请从本机应用页面操作'),403)
            return False
        return True

    def _small_json(self):
        size=int(self.headers.get('Content-Length','0'))
        if not 0<size<=16384: raise ValueError('请求大小无效')
        value=json.loads(self.rfile.read(size))
        if not isinstance(value,dict): raise ValueError('请求格式无效')
        return value

    def _pose_correction(self,rid,frame,write=False):
        try:
            # The same locks protect deletion and reanalysis, so source checking
            # and annotation commit cannot cross an intervening source change.
            with self.app.confirm_lock, self.app.poses.lock:
                item=self.app.store.get(rid)
                if not item or item['status']!='done':
                    self._json(dict(ok=False,error='没有已完成的训练记录'),404);return
                source=self.app.poses.source(rid)
                if source is None:raise ValueError('请先完成人体分析')
                pose_corrections.check_frame(source,frame)
                has_video=bool(item['video'] and Path(item['video']).is_file())
                if write:
                    if not has_video:raise ValueError('原视频不可用，不能校正画面')
                    note=pose_corrections.validate(source,frame,self._small_json())
                    self.app.store.save_pose_correction(rid,note)
                notes=self.app.store.pose_corrections(rid)
                note=next((e['value'] for e in notes if e['frame']==frame
                           and e['value'].get('source_revision')==pose_corrections.revision(source)),None)
                base=pose_corrections.base_sample(source,frame)
                corrected=pose_corrections.apply(source,frame,note) if note else None
                self._json(dict(ok=True,frame=frame,source_revision=pose_corrections.revision(source),
                    width=source['width'],height=source['height'],side=source['side'],
                    view=source.get('options',{}).get('view','side'),connections=source.get('connections',[]),
                    base=base,correction=corrected,editable=has_video))
        except (ValueError,TypeError) as exc:
            self._json(dict(ok=False,error=str(exc)),400)

    def do_POST(self):
        url=urlparse(self.path)
        path=unquote(url.path)
        if self.app.access_password:
            if path=='/login':
                self._handle_login_post();return
            if path=='/logout':
                self._handle_logout_post();return
        if not self._require_auth(path): return
        if not self._check_origin(): return
        q=parse_qs(url.query)
        correction_match=re.fullmatch(r'/api/pose-correction/([a-f0-9]{12})/(\d+)',url.path)
        if correction_match:
            self._pose_correction(correction_match[1],int(correction_match[2]),write=True)
            return
        movement_match=re.fullmatch(r'/api/movement-review/([a-f0-9]{12})',url.path)
        if movement_match:
            try:
                with self.app.confirm_lock:
                    item=self.app.store.get(movement_match[1])
                    if not item or item['status']!='done':
                        self._json(dict(ok=False,error='没有已完成的训练记录'),404);return
                    if not item['video'] or not Path(item['video']).is_file():
                        raise ValueError('原视频不可用，不能新增画面确认')
                    note=validate_note(item,self._small_json())
                    self.app.store.save_movement_review(item['id'],note)
                    self._json(dict(ok=True,review=movement_record(item,self.app.store,note['starts'])))
            except (ValueError,TypeError) as exc:
                self._json(dict(ok=False,error=str(exc)),400)
            return
        pose_match=re.fullmatch(r'/api/pose/([a-f0-9]{12})',url.path)
        if pose_match:
            try:
                with self.app.confirm_lock:
                    state=self.app.poses.submit(pose_match[1],self._small_json())
                self._json(dict(ok=True,**state),202)
            except (ValueError,TypeError) as exc: self._json(dict(ok=False,error=str(exc)),409)
            return
        if url.path == '/api/sets/delete':
            try:
                value=self._small_json()
                result=self.app.delete_records(value.get('ids'),value.get('mode','record'))
                self._json(dict(ok=True,**result))
            except (ValueError,TypeError) as exc:self._json(dict(ok=False,error=str(exc)),409)
            return
        if url.path == '/api/next-plan/clear':
            try:
                self.app.store.clear_draft(self._small_json().get('source_id'))
                self._json(dict(ok=True))
            except (ValueError,TypeError) as exc:self._json(dict(ok=False,error=str(exc)),400)
            return
        next_match=re.fullmatch(r'/api/sets/([a-f0-9]{12})/next-plan',url.path)
        if next_match:
            with self.app.confirm_lock:
                item=self.app.store.get(next_match[1])
                if not item or item['status']!='done':self._json(dict(ok=False,error='没有已完成的训练记录'),404);return
                result=public_record(item,True,self.app.store)['review']['coach']['next_set']
                if result['status']!='ready' or result['action']=='review':
                    self._json(dict(ok=False,error='请先补齐计划、余力并核对本组数据'),409);return
                draft=dict(source_id=item['id'],metadata=result['metadata'])
                self.app.store.save_draft(draft)
                self._json(dict(ok=True,draft=draft))
            return
        match=re.fullmatch(r'/api/jobs/([a-f0-9]{12})/(confirm|preview)',url.path)
        if match:
            rid, action = match.groups()
            try:
                value = self._small_json()
                with self.app.confirm_lock:
                    item = self.app.store.get(rid)
                    if not item:
                        self._json(dict(ok=False,error='没有这条记录'),404); return
                    if item['status'] != 'awaiting_confirmation':
                        self._json(dict(ok=False,error='此任务不在选片确认阶段，请刷新页面。'),409); return
                    preview = item['payload']['seed_preview']
                    if action == 'preview':
                        frame = value.get('frame')
                        if not isinstance(frame,int) or isinstance(frame,bool): raise ValueError('帧号须为整数')
                        preview = prepare_plate(item['video'],item['options']['tracker'],Path(item['poster']),frame)
                        preview['diameter_m'] = item['options']['plate_diameter_m']
                        self.app.store.update(rid,payload=dict(seed_preview=preview))
                        self._json(dict(ok=True,**public_record(self.app.store.get(rid),True))); return
                    if value.get('target_confirmed') is not True or value.get('diameter_confirmed') is not True:
                        raise ValueError('请分别确认训练中的杠铃片和这块片的实际直径')
                    if value.get('revision') != preview['revision']:
                        self._json(dict(ok=False,error='预览已更新，请重新核对选片。'),409); return
                    diameter = float(value.get('diameter_m',0))
                    if not math.isfinite(diameter) or not .05 <= diameter <= 2: raise ValueError('杠铃片直径须在 5–200 cm 之间')
                    raw = value.get('box')
                    if not isinstance(raw,list) or len(raw)!=4 or any(isinstance(v,bool) for v in raw): raise ValueError('请框选杠铃片完整外缘')
                    box = [float(v) for v in raw]
                    if (not all(math.isfinite(v) for v in box) or min(box)<0 or box[2]>preview['width'] or box[3]>preview['height']
                            or min(box[2]-box[0],box[3]-box[1])<4): raise ValueError('杠铃片确认框超出画面或尺寸无效')
                    if self.app.jobs.full():
                        self._json(dict(ok=False,error='分析队列已满，请稍后重试'),429); return
                    confirmation = dict(box=box,frame=preview['frame'],diameter_m=diameter,
                        target_confirmed=True,diameter_confirmed=True)
                    options = {**item['options'], 'plate_diameter_m':diameter, 'plate_confirmation':confirmation,
                        'confirmed_seed':dict(box=box,frame=preview['frame'],time_s=preview['frame']/preview['fps'])}
                    self.app.store.update(rid,options=options,status='queued',stage='选片与片径已确认，等待分析',progress=0)
                    try: self.app.jobs.put_nowait(rid)
                    except queue.Full:
                        self.app.store.update(rid,options=item['options'],status='awaiting_confirmation',stage='请确认训练中的杠铃片和实际直径',progress=.2)
                        self._json(dict(ok=False,error='分析队列已满，请稍后重试'),429); return
                    self._json(dict(ok=True,**public_record(self.app.store.get(rid))),202)
            except (ValueError,TypeError) as exc: self._json(dict(ok=False,error=str(exc)),400)
            except Exception as exc: self._json(dict(ok=False,error=str(exc)),500)
            return
        if url.path=='/api/catalog':
            try:
                value=self._small_json();self._json(dict(ok=True,**self.app.store.save_catalog(value.get('kind'),value)),201)
            except (ValueError,TypeError) as exc:self._json(dict(ok=False,error=str(exc)),400)
            return
        match=re.fullmatch(r'/api/video-export/([a-f0-9]{12})',url.path)
        if match:
            try:self._json(dict(ok=True,**self.app.exports.submit(match[1],q.get('scope',['cycle'])[0])),202)
            except ValueError as exc:self._json(dict(ok=False,error=str(exc)),400)
            return
        example=url.path[len('/api/examples/'):] if url.path.startswith('/api/examples/') else None
        if url.path not in ('/api/jobs','/api/analyze','/api/prepare') and example not in EXAMPLES:
            self._json(dict(ok=False,error='未知接口'),404)
            return
        target=None
        try:
            diameter=float(q.get('diameter',['.45'])[0])
            order=q.get('order',['auto'])[0]
            # Automatic middle-frame seeding is our bidirectional extension.
            # Use the original controller only with an explicit first-frame box.
            tracker=q.get('tracker',['reference' if 'seed_box' in q else 'hybrid'])[0]
            if not math.isfinite(diameter) or not .05<=diameter<=2: raise ValueError('杠铃片直径须在 0.05–2 m 之间')
            if order not in ('auto','eccentric_first','concentric_first') or tracker not in ('reference','hybrid','plate'):
                raise ValueError('动作顺序或跟踪方式无效')
            metadata=validate_metadata({k:v[0] for k,v in q.items()})
            metadata['filename']=Path(q.get('name',['video.mp4'])[0]).name[:180]
            if self.app.jobs.full():
                self._json(dict(ok=False,error='分析队列已满，请稍后重试'),429)
                return
            rid=uuid.uuid4().hex[:12]
            if example:
                if not self.app.examples_dir or not (self.app.examples_dir/EXAMPLES[example][1]).is_file():
                    self._json(dict(ok=False,error='本机未配置示例视频'),404)
                    return
                title,filename,exercise,order=EXAMPLES[example]
                metadata.update(title=title,exercise=exercise,filename=Path(filename).name)
                target=self.app.store.media/(rid+'.mp4')
                shutil.copyfile(self.app.examples_dir/filename,target)
            else:
                length=int(self.headers.get('Content-Length') or 0)
                if length<=0: raise ValueError('请选择一个视频')
                if length>MAX_BODY:
                    self._json(dict(ok=False,error='视频超过 512 MB 上限'),413)
                    return
                suffix=Path(metadata['filename']).suffix.lower()
                if suffix not in ('.mp4','.mov','.m4v','.webm','.avi','.mkv'): suffix='.mp4'
                target=self.app.store.media/(rid+suffix)
                remaining=length
                with target.open('wb') as stream:
                    while remaining:
                        data=self.rfile.read(min(remaining,1<<20))
                        if not data: raise ValueError('视频上传未完成，请重试')
                        stream.write(data)
                        remaining-=len(data)
            options=dict(plate_diameter_m=diameter,phase_order=order,tracker=tracker,
                save_video=q.get('save_video',['true'])[0]!='false')
            if example:
                options['example_id'] = example
            if url.path=='/api/prepare' or example or 'seed_box' not in q:
                options['requires_confirmation'] = True
            if 'seed_box' in q:
                box = [float(v) for v in q['seed_box'][0].split(',')]
                stamp = float(q.get('seed_time',['0'])[0])
                if (len(box)!=4 or not all(math.isfinite(v) for v in (*box, stamp))
                        or stamp<0 or min(box)<0 or min(box[2]-box[0],box[3]-box[1])<4):
                    raise ValueError('杠铃片确认框无效')
                options['confirmed_seed'] = dict(box=box,time_s=stamp)
            if tracker == 'reference' and not options.get('requires_confirmation') and ('confirmed_seed' not in options or options['confirmed_seed']['time_s'] != 0):
                raise ValueError('首帧跟踪模式需要确认视频首帧的杠铃片框')
            item=self.app.submit(target,metadata,options,rid)
            target=None
            if url.path=='/api/analyze':
                while item['status'] in ('queued','running'):
                    time.sleep(.1)
                    item=self.app.store.get(rid)
                status = 202 if item['status']=='awaiting_confirmation' else (200 if item['status']=='done' else 500)
                self._json(dict(ok=item['status'] in ('done','awaiting_confirmation'),**public_record(item,True)),status)
            else: self._json(dict(ok=True,**public_record(item)),202)
        except (ValueError,TypeError) as exc: self._json(dict(ok=False,error=str(exc)),400)
        except Exception as exc: self._json(dict(ok=False,error=str(exc)),500)
        finally:
            if target: target.unlink(missing_ok=True)

    def do_PATCH(self):
        if not self._require_auth(unquote(urlparse(self.path).path)): return
        if not self._check_origin(): return
        catalog=re.fullmatch(r'/api/catalog/(exercise|tag)/([a-z0-9_]+)',urlparse(self.path).path)
        if catalog:
            try:self._json(dict(ok=True,**self.app.store.save_catalog(catalog[1],self._small_json(),catalog[2])))
            except (ValueError,TypeError) as exc:self._json(dict(ok=False,error=str(exc)),400)
            return
        match=re.fullmatch(r'/api/sets/([a-f0-9]{12})',urlparse(self.path).path)
        with self.app.confirm_lock:
            item=self.app.store.get(match[1]) if match else None
            if not item:
                self._json(dict(ok=False,error='没有这条记录'),404)
                return
            try:
                metadata=validate_metadata({**item['metadata'],**self._small_json()})
                self.app.store.edit(item['id'],metadata)
                self._json(dict(ok=True,**public_record(self.app.store.get(item['id']),True,self.app.store)))
            except (ValueError,TypeError) as exc: self._json(dict(ok=False,error=str(exc)),400)

    def do_DELETE(self):
        if not self._require_auth(unquote(urlparse(self.path).path)): return
        if not self._check_origin(): return
        catalog=re.fullmatch(r'/api/catalog/(exercise|tag)/([a-z0-9_]+)',urlparse(self.path).path)
        if catalog:
            try:self._json(dict(ok=True,**self.app.store.delete_catalog(catalog[1],catalog[2])))
            except ValueError as exc:self._json(dict(ok=False,error=str(exc)),409)
            return
        match=re.fullmatch(r'/api/sets/([a-f0-9]{12})(/video)?',urlparse(self.path).path)
        item=self.app.store.get(match[1]) if match else None
        if not item: self._json(dict(ok=False,error='没有这条记录'),404)
        else:
            try:
                result=self.app.delete_records([match[1]],'video' if match[2] else 'record')
                self._json(dict(ok=True,**result))
            except ValueError as exc:self._json(dict(ok=False,error=str(exc)),409)

    def log_message(self,fmt,*args): sys.stderr.write(f'[openvbt] {fmt % args}\n')


def create_server(host='127.0.0.1',port=8765,data_dir=None,examples_dir=None):
    server=ThreadingHTTPServer((host,port),Handler)
    server.daemon_threads=True
    try:
        server.application=Application(data_dir or ROOT/'data',examples_dir)
    except Exception:
        server.server_close()
        raise
    return server


def main():
    parser=argparse.ArgumentParser(description='OpenVBT: self-hosted monocular VBT & 2D pose mechanics server')
    parser.add_argument('--host',default='127.0.0.1')
    parser.add_argument('--port',type=int,default=8765)
    parser.add_argument('--data-dir',type=Path,default=Path(os.environ.get('OPENVBT_DATA_DIR') or (ROOT/'data')))
    parser.add_argument('--examples-dir',type=Path,default=os.environ.get('OPENVBT_GT_ROOT'))
    parser.add_argument('--warm',action='store_true')
    parser.add_argument('--open',action='store_true')
    args=parser.parse_args()
    if os.environ.get('OPENVBT_AUTO_DOWNLOAD_MODELS') == '1':
        sys.path.insert(0, str(ROOT / 'scripts'))
        import download_models
        keys = ['rtmpose'] if os.environ.get('OPENVBT_DETECTOR_MODEL') else ['detector', 'rtmpose']
        for key in keys:
            try:
                download_models.ensure_model(key, ROOT / 'model')
            except Exception as exc:
                print(f'[openvbt] auto-download skipped ({key}): {exc}', file=sys.stderr, flush=True)
    # Double-clicking the launcher reopens this app, rather than starting a
    # second writer and marking the first process's running jobs interrupted.
    import urllib.request
    instance=hashlib.sha256(str(args.data_dir.resolve()).encode()).hexdigest()[:12]
    for port in range(args.port,args.port+10):
        url=f'http://{args.host}:{port}'
        try:
            with urllib.request.urlopen(url+'/api/health',timeout=.15) as response:
                existing=json.load(response)
            if existing.get('instance')==instance:
                print(f'OpenVBT is already running: {url}',flush=True)
                if args.open:
                    import webbrowser
                    webbrowser.open(url)
                return
        except Exception:
            pass
    if args.warm: get_detector()
    for port in range(args.port,args.port+10):
        try:
            server=create_server(args.host,port,args.data_dir,args.examples_dir)
            break
        except OSError as exc:
            if exc.errno not in (48,98): raise
    else: raise SystemExit('Port is in use; specify another port with --port')
    url=f'http://{args.host}:{server.server_port}'
    print(f'OpenVBT running at: {url}\nData directory: {args.data_dir}\nPress Ctrl+C to stop.',flush=True)
    if args.open:
        import webbrowser
        webbrowser.open(url)
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: server.server_close()


if __name__=='__main__': main()
