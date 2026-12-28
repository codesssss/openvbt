"""Sequential video rendering and a bounded single-worker export queue."""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
import contextlib
from pathlib import Path
import shutil
import subprocess
import threading
import time

COLORS = {'concentric':(209,107,52), 'eccentric':(2,108,255)}  # BGR
HUD_BG = (20, 20, 20)
HUD_BORDER = (235, 245, 255)
HUD_ORANGE = (2, 108, 255)
HUD_GOLD = (133, 226, 255)
HUD_MUTED = (185, 192, 204)
HUD_PURPLE = (255, 61, 139)
EX_ASCII = {'squat': 'SQUAT', 'deadlift': 'DEADLIFT', 'bench': 'BENCH', 'other': 'LIFT'}


def _blend_rect(img, x1, y1, x2, y2, color, alpha=0.78):
    import cv2, numpy as np
    if hasattr(cv2, 'blend_rect'):
        cv2.blend_rect(img, x1, y1, x2, y2, color, alpha)
        return
    h, w = img.shape[:2]
    x1, y1 = max(0, int(x1)), max(0, int(y1))
    x2, y2 = min(w, int(x2)), min(h, int(y2))
    if x2 <= x1 or y2 <= y1:
        return
    roi = img[y1:y2, x1:x2]
    bg = np.array(color, dtype=np.float32)
    roi[:] = np.clip(roi.astype(np.float32) * (1.0 - alpha) + bg * alpha, 0, 255).astype(np.uint8)


def _put_text(img, text, org, scale, color, thickness=1):
    import cv2
    cv2.putText(img, text, (int(org[0]), int(org[1])), cv2.FONT_HERSHEY_SIMPLEX,
                float(scale), color, int(thickness), cv2.LINE_AA)


class OverlayRenderer:
    """Retro VBT HUD & bar-path overlay shared by desktop and Android exporters."""

    def __init__(self, item, scope):
        import numpy as np
        self.np = np
        self._ts_cache = {}
        payload = item['payload']
        a = payload['analysis']
        seed = payload['seed']
        meta = item.get('metadata') or {}
        self.scope = scope
        self.w = int(seed['width'])
        self.h = int(seed['height'])
        self.fps = float(a['fps'])
        self.start, self.stop = export_window(item, scope)
        self.frames = a['frame_indices']
        self.velocities = a['velocities']
        self.lookup = {f: i for i, f in enumerate(self.frames)}
        self.pixels = {
            f: (round(a['bar_path'][i][0] / a['meters_per_pixel_h']),
                round(self.h - a['bar_path'][i][1] / a['meters_per_pixel_v']))
            for f, i in self.lookup.items()
        }
        self.phases = export_phases(item, scope)
        self.conc_reps = [p for p in self.phases if p['kind'] == 'concentric']
        self.total_reps = len(self.conc_reps)
        self.compact = min(self.w, self.h) < 320

        ex_name = EX_ASCII.get(str(meta.get('exercise') or 'other'), 'LIFT')
        weight = meta.get('weight_kg')
        weight_txt = f' {round(float(weight), 1):g}KG' if isinstance(weight, (int, float)) and not isinstance(weight, bool) and weight > 0 else ''
        self.header_tag = f'OPENVBT  {ex_name}{weight_txt}'

        self.phase_at = {}
        for p in self.phases:
            for f in range(int(p['start_frame']), int(p['end_frame']) + 1):
                self.phase_at[f] = p

        if self.compact:
            return

        u = min(self.w, self.h)
        self.u = u
        self.pad = max(12, int(u * 0.028))
        self.border_w = max(2, int(u * 0.0038))
        self.trail_w = max(3, int(u * 0.0068))
        self.dot_r = max(6, int(u * 0.015))
        self.s_xs = max(0.36, u / 1650.0)
        self.s_sm = max(0.45, u / 1320.0)
        self.s_lg = max(1.00, u / 540.0)
        self.t_bold = max(2, int(round(u / 320.0)))
        self.t_reg = max(1, int(round(u / 580.0)))

        chart_h = max(72, int(u * 0.195))
        self.chart_box = (self.pad, self.h - self.pad - chart_h, self.w - self.pad, self.h - self.pad)
        cx1, cy1, cx2, cy2 = self.chart_box
        self.plot = (cx1 + int(u * 0.025), cy1 + int(chart_h * 0.28),
                     cx2 - int(u * 0.025), cy2 - int(chart_h * 0.14))
        px1, py1, px2, py2 = self.plot
        span_f = max(1, self.stop - self.start - 1)
        win_vs = [self.velocities[self.lookup[f]] for f in self.frames
                  if self.start <= f < self.stop and self.velocities[self.lookup[f]] is not None]
        lo = min(win_vs) if win_vs else -0.5
        hi = max(win_vs) if win_vs else 1.0
        self.y_min = min(-0.15, lo * 1.15)
        self.y_max = max(0.25, hi * 1.18)
        self.y_zero = int(round(py1 + (self.y_max - 0.0) / max(0.1, self.y_max - self.y_min) * (py2 - py1)))

        def to_xy(f, v):
            x = px1 + (f - self.start) / span_f * (px2 - px1)
            y = py1 + (self.y_max - v) / max(0.1, self.y_max - self.y_min) * (py2 - py1)
            return (int(round(x)), int(round(max(py1, min(py2, y)))))

        self.curve_pts = {}
        self.ghost_runs = []
        run = []
        last_f = None
        for f in self.frames:
            if not (self.start <= f < self.stop):
                continue
            v = self.velocities[self.lookup[f]]
            if v is None:
                if len(run) > 1:
                    self.ghost_runs.append(np.array(run, np.int32))
                run = []
                last_f = None
                continue
            pt = to_xy(f, v)
            self.curve_pts[f] = pt
            if last_f is not None and f != last_f + 1:
                if len(run) > 1:
                    self.ghost_runs.append(np.array(run, np.int32))
                run = []
            run.append(pt)
            last_f = f
        if len(run) > 1:
            self.ghost_runs.append(np.array(run, np.int32))

        self.rep_peaks = []
        for rep in self.conc_reps:
            pf = int(rep.get('peak_velocity_frame') or (rep['start_frame'] + rep['end_frame']) // 2)
            if pf in self.curve_pts:
                self.rep_peaks.append((int(rep['end_frame']), rep['rep_number'], self.curve_pts[pf]))

    def _text_size(self, text, scale, thickness):
        key = (text, round(float(scale), 4), int(thickness))
        res = self._ts_cache.get(key)
        if res is None:
            import cv2
            if len(self._ts_cache) > 512:
                self._ts_cache.clear()
            res = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, float(scale), int(thickness))
            self._ts_cache[key] = res
        return res

    def _draw_compact(self, image, n):
        import cv2
        np = self.np
        with (cv2.batch(image) if hasattr(cv2, 'batch') else contextlib.nullcontext()):
            idx = self.lookup.get(n)
            if idx is not None:
                for phase in selected_phases(self.phases, n, self.scope):
                    run = []
                    last = None
                    for f in self.frames:
                        if not phase['start_frame'] <= f <= min(n, phase['end_frame']):
                            continue
                        if last is not None and f != last + 1:
                            if len(run) > 1:
                                cv2.polylines(image, [np.array(run, np.int32)], False, COLORS[phase['kind']], max(2, self.w // 180), cv2.LINE_AA)
                            run = []
                        run.append(self.pixels[f])
                        last = f
                    if len(run) > 1:
                        cv2.polylines(image, [np.array(run, np.int32)], False, COLORS[phase['kind']], max(2, self.w // 180), cv2.LINE_AA)
                cv2.circle(image, self.pixels[n], max(5, self.w // 65), (193, 234, 245), -1, cv2.LINE_AA)
            phase = self.phase_at.get(n)
            v = self.velocities[idx] if idx is not None else None
            phase_text = ('UP' if phase['kind'] == 'concentric' else 'DOWN') + f"  REP {phase['rep_number']}" if phase else 'PAUSE / SETUP'
            speed = f'{v:+.2f} m/s' if v is not None else '-- m/s'
            scale = max(.45, self.w / 1100)
            y = max(30, int(self.h * .04))
            text = f'OPENVBT   {phase_text}   {speed}   F{n}'
            (tw, th), baseline = self._text_size(text, scale, 1)
            cv2.rectangle(image, (8, max(0, y - th - 8)), (min(self.w - 1, tw + 22), y + baseline + 6), (20, 20, 20), -1)
            cv2.putText(image, text, (14, y), cv2.FONT_HERSHEY_SIMPLEX, scale, (255, 255, 255), 1, cv2.LINE_AA)

    def draw(self, image, n):
        if self.compact:
            self._draw_compact(image, n)
            return
        import cv2
        np = self.np
        with (cv2.batch(image) if hasattr(cv2, 'batch') else contextlib.nullcontext()):
            idx = self.lookup.get(n)

            # 1. Barbell trajectory overlay (dark backing + direction color)
            if idx is not None:
                for phase in selected_phases(self.phases, n, self.scope):
                    run = []
                    last = None
                    for f in self.frames:
                        if not phase['start_frame'] <= f <= min(n, phase['end_frame']):
                            continue
                        if last is not None and f != last + 1:
                            if len(run) > 1:
                                pts = np.array(run, np.int32)
                                cv2.polylines(image, [pts], False, HUD_BG, self.trail_w + 2, cv2.LINE_AA)
                                cv2.polylines(image, [pts], False, COLORS[phase['kind']], self.trail_w, cv2.LINE_AA)
                            run = []
                        run.append(self.pixels[f])
                        last = f
                    if len(run) > 1:
                        pts = np.array(run, np.int32)
                        cv2.polylines(image, [pts], False, HUD_BG, self.trail_w + 2, cv2.LINE_AA)
                        cv2.polylines(image, [pts], False, COLORS[phase['kind']], self.trail_w, cv2.LINE_AA)
                cv2.circle(image, self.pixels[n], self.dot_r + 2, HUD_BG, -1, cv2.LINE_AA)
                cv2.circle(image, self.pixels[n], self.dot_r, HUD_GOLD, -1, cv2.LINE_AA)

            # 2. Top-left live velocity HUD card
            p = self.phase_at.get(n)
            v = self.velocities[idx] if idx is not None else None
            accent = COLORS[p['kind']] if p else (140, 145, 155)
            phase_str = f"REP {p['rep_number']}/{max(1, self.total_reps)}  {'UP' if p['kind'] == 'concentric' else 'DOWN'}" if p else 'READY / PAUSE'
            vel_str = f'{abs(v):.2f}' if v is not None else '--'

            x1, y1 = self.pad, self.pad
            card_w = min(self.w - self.pad * 2, max(195, int(self.u * 0.43)))
            card_h = max(78, int(self.u * 0.165))
            x2, y2 = x1 + card_w, y1 + card_h
            _blend_rect(image, x1, y1, x2, y2, HUD_BG, 0.80)
            cv2.rectangle(image, (x1, y1), (x2, y2), HUD_BORDER, self.border_w, cv2.LINE_AA)
            bar_w = max(5, int(card_w * 0.028))
            cv2.rectangle(image, (x1, y1), (x1 + bar_w, y2), accent, -1)

            tx = x1 + bar_w + max(10, int(card_w * 0.045))
            _put_text(image, self.header_tag, (tx, y1 + int(card_h * 0.25)), self.s_xs, HUD_GOLD, self.t_reg)
            vel_y = y1 + int(card_h * 0.67)
            _put_text(image, vel_str, (tx, vel_y), self.s_lg, (255, 255, 255), self.t_bold)
            (vw, _), _ = self._text_size(vel_str, self.s_lg, self.t_bold)
            _put_text(image, 'm/s', (tx + vw + 6, vel_y - 2), self.s_sm, HUD_MUTED, self.t_reg)
            _put_text(image, phase_str, (tx, y1 + int(card_h * 0.90)), self.s_xs, accent if p else HUD_MUTED, self.t_reg)

            # 3. Top-right live set summary card (key left, value right)
            done_reps = [r for r in self.conc_reps if int(r['end_frame']) <= n]
            rw = max(142, int(self.u * 0.275))
            rx2 = self.w - self.pad
            rx1 = max(x2 + self.pad // 2, rx2 - rw)
            if rx2 - rx1 >= 120:
                _blend_rect(image, rx1, y1, rx2, y2, HUD_BG, 0.80)
                cv2.rectangle(image, (rx1, y1), (rx2, y2), HUD_BORDER, self.border_w, cv2.LINE_AA)
                cv2.rectangle(image, (rx1, y1), (rx2, y1 + max(4, bar_w // 2)), HUD_ORANGE, -1)
                l_pad = max(10, int(rw * 0.075))
                rtx = rx1 + l_pad
                rrx = rx2 - l_pad

                def put_kv(key, val, ry, k_col, v_col, v_scale, v_thick):
                    _put_text(image, key, (rtx, ry), self.s_xs, k_col, self.t_reg)
                    (kw, _), _ = self._text_size(val, v_scale, v_thick)
                    _put_text(image, val, (rrx - kw, ry), v_scale, v_col, v_thick)

                if done_reps:
                    mean_v = sum(r['average_velocity'] for r in done_reps) / len(done_reps)
                    peak_v = max(r['peak_velocity'] for r in done_reps)
                    first_v, last_v = done_reps[0]['average_velocity'], done_reps[-1]['average_velocity']
                    loss = ((first_v - last_v) / first_v * 100.0) if len(done_reps) >= 2 and first_v > 0 else None
                    put_kv('MEAN', f'{mean_v:.2f}', y1 + int(card_h * 0.36), HUD_MUTED, (255, 255, 255), self.s_sm, self.t_bold)
                    put_kv('PEAK', f'{peak_v:.2f}', y1 + int(card_h * 0.63), HUD_MUTED, (255, 255, 255), self.s_xs, self.t_reg)
                    if loss is not None:
                        lcol = HUD_ORANGE if loss >= 20 else HUD_GOLD
                        put_kv('LOSS', f'{loss:.1f}%', y1 + int(card_h * 0.89), HUD_MUTED, lcol, self.s_xs, self.t_bold)
                    else:
                        put_kv('REPS', f'{len(done_reps)}/{self.total_reps}', y1 + int(card_h * 0.89), HUD_MUTED, HUD_GOLD, self.s_xs, self.t_bold)
                else:
                    put_kv('REPS', f'0/{self.total_reps}', y1 + int(card_h * 0.44), HUD_MUTED, (255, 255, 255), self.s_sm, self.t_bold)
                    _put_text(image, 'TRACKING...', (rtx, y1 + int(card_h * 0.78)), self.s_xs, HUD_MUTED, self.t_reg)

            # 4. Bottom live velocity curve strip
            cx1, cy1, cx2, cy2 = self.chart_box
            px1, py1, px2, py2 = self.plot
            _blend_rect(image, cx1, cy1, cx2, cy2, HUD_BG, 0.78)
            cv2.rectangle(image, (cx1, cy1), (cx2, cy2), HUD_BORDER, self.border_w, cv2.LINE_AA)
            _put_text(image, 'VELOCITY (m/s)', (px1, cy1 + max(13, int((py1 - cy1) * 0.78))), self.s_xs * 0.9, HUD_MUTED, self.t_reg)
            t_cur = max(0.0, (n - self.start) / max(1.0, self.fps))
            t_tot = max(0.0, (self.stop - self.start) / max(1.0, self.fps))
            t_lbl = f'{t_cur:.1f}s / {t_tot:.1f}s'
            (tw, _), _ = self._text_size(t_lbl, self.s_xs * 0.9, self.t_reg)
            _put_text(image, t_lbl, (px2 - tw, cy1 + max(13, int((py1 - cy1) * 0.78))), self.s_xs * 0.9, HUD_MUTED, self.t_reg)

            cv2.polylines(image, [np.array([[px1, self.y_zero], [px2, self.y_zero]], np.int32)], False, (95, 100, 110), 1, cv2.LINE_AA)
            for g in self.ghost_runs:
                cv2.polylines(image, [g], False, (105, 110, 120), max(1, self.border_w - 1), cv2.LINE_AA)
            for phase in self.phases:
                if phase['start_frame'] > n:
                    continue
                end_f = min(n, int(phase['end_frame']))
                pts = [self.curve_pts[f] for f in range(int(phase['start_frame']), end_f + 1) if f in self.curve_pts]
                if len(pts) > 1:
                    cv2.polylines(image, [np.array(pts, np.int32)], False, COLORS[phase['kind']], max(2, self.border_w + 1), cv2.LINE_AA)
            for end_f, rep_no, (kx, ky) in self.rep_peaks:
                if n >= end_f:
                    _put_text(image, f'#{rep_no}', (kx - 8, max(py1 + 10, ky - 4)), self.s_xs * 0.85, HUD_GOLD, self.t_reg)
            cur_x = int(round(px1 + (n - self.start) / max(1, self.stop - self.start - 1) * (px2 - px1)))
            cv2.polylines(image, [np.array([[cur_x, py1], [cur_x, py2]], np.int32)], False, HUD_PURPLE, max(1, self.border_w), cv2.LINE_AA)
            if n in self.curve_pts:
                cv2.circle(image, self.curve_pts[n], max(4, self.border_w + 2), HUD_GOLD, -1, cv2.LINE_AA)


def find_ffmpeg():
    return shutil.which('ffmpeg') or next((p for p in ('/opt/homebrew/bin/ffmpeg','/usr/local/bin/ffmpeg') if Path(p).is_file()),None)


def selected_phases(phases, frame, scope='cycle'):
    if scope=='all': return phases
    ups=[p for p in phases if p['kind']=='concentric']
    previous=[p for p in ups if p['start_frame']<=frame]
    if not previous:
        return [p for p in phases if p['kind']=='eccentric' and (not ups or p['start_frame']<ups[0]['start_frame'])][:1]
    up=previous[-1]
    following=next((p['start_frame'] for p in ups if p['start_frame']>up['start_frame']),float('inf'))
    down=next((p for p in phases if p['kind']=='eccentric' and up['end_frame']<p['start_frame']<following),None)
    return [up,down] if down else [up]


def export_phases(item, scope):
    phases=sorted(item['payload']['analysis']['repetitions'],key=lambda p:p['start_frame'])
    if scope=='highlight':
        chosen=max((p for p in phases if p['kind']=='concentric'),key=lambda p:p['average_velocity'])
        phases=[p for p in phases if p['rep_number']==chosen['rep_number']]
    return phases


def render_video(item, output, scope, progress=lambda n:None):
    import cv2
    ffmpeg=find_ffmpeg()
    if not ffmpeg: raise ValueError('视频导出需要 ffmpeg，请先安装后重试。')
    renderer = OverlayRenderer(item, scope)
    w, h, fps = renderer.w, renderer.h, renderer.fps
    start, stop = renderer.start, renderer.stop
    # OpenCV applies the same orientation used by analysis. Original input only
    # supplies optional audio; its video and rotation metadata are never mapped.
    part=output.with_suffix('.part.mp4')
    cmd=[ffmpeg,'-hide_banner','-loglevel','error','-y','-f','rawvideo','-pixel_format','bgr24',
         '-video_size',f'{w}x{h}','-framerate',str(fps),'-i','pipe:0','-ss',str(start/fps),'-i',item['video'],
         '-map','0:v:0','-map','1:a:0?','-vf','pad=ceil(iw/2)*2:ceil(ih/2)*2',
         '-c:v','libx264','-preset','veryfast','-crf','20','-pix_fmt','yuv420p',
         '-c:a','aac','-af','asetpts=PTS-STARTPTS','-t',str((stop-start)/fps),
         '-metadata:s:v:0','rotate=0','-movflags','+faststart',str(part)]
    cap=cv2.VideoCapture(item['video']); process=None
    # stderr is a temp file to avoid either unbounded memory or a pipe deadlock.
    import tempfile
    try:
        with tempfile.TemporaryFile() as errors:
            process=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=errors)
            n=0
            while True:
                if n >= stop: break
                ok,image=cap.read()
                if not ok: break
                if n < start: n+=1; continue
                if image.shape[:2]!=(h,w): raise ValueError('视频画面方向或尺寸与分析结果不一致，请重新分析。')
                renderer.draw(image, n)
                process.stdin.write(image.tobytes());n+=1
                if n%15==0: progress(min(.98,(n-start)/max(1,stop-start)))
            process.stdin.close()
            code=process.wait(timeout=120)
            if code or n <= start:
                errors.seek(0)
                raise ValueError('视频编码失败：'+errors.read(1500).decode(errors='replace'))
            if n!=stop:
                raise ValueError('视频帧数与分析结果不一致，请重新分析后导出。')
        part.replace(output)
    finally:
        cap.release()
        if process is not None and process.poll() is None:
            process.kill();process.wait()
        part.unlink(missing_ok=True)


def export_window(item, scope):
    if scope == 'highlight':
        from training_features import highlight_window
        return highlight_window(item)
    if scope not in ('cycle', 'all'): raise ValueError('轨迹范围无效')
    return 0, int(item['payload']['seed']['frames'])


class Exports:
    def __init__(self, store):
        self.store=store;self.directory=store.directory/'exports';self.directory.mkdir(exist_ok=True)
        self.lock=threading.RLock();self.tasks={};self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='openvbt-export')
        for partial in self.directory.glob('*.part.mp4'): partial.unlink(missing_ok=True)

    def key(self,rid,scope):
        if scope not in ('cycle','all','highlight'): raise ValueError('轨迹范围无效')
        return rid+'-'+scope

    def status(self,rid,scope):
        key=self.key(rid,scope)
        with self.lock:
            if key in self.tasks:return dict(self.tasks[key])
            if (self.directory/(key+'.mp4')).is_file():return dict(status='done',progress=1)
            return dict(status='idle',progress=0)

    def busy(self,rid):
        return any(k.startswith(rid+'-') and v['status'] in ('queued','running') for k,v in self.tasks.items())

    def submit(self,rid,scope):
        with self.lock:
            key=self.key(rid,scope)
            item=self.store.get(rid)
            if not item or item['status']!='done' or not item['video'] or not Path(item['video']).is_file():
                raise ValueError('本组没有可导出的视频')
            if scope=='highlight': export_window(item,scope)
            if self.status(rid,scope)['status'] in ('queued','running','done'): return self.status(rid,scope)
            if sum(t['status'] in ('queued','running') for t in self.tasks.values())>=4: raise ValueError('导出队列已满，请稍后重试')
            self.tasks[key]=dict(status='queued',progress=0)
            self.pool.submit(self._render,key,item,scope)
            return dict(self.tasks[key])

    def _render(self,key,item,scope):
        def set_status(**kwargs):
            with self.lock:self.tasks[key].update(kwargs)
        try:
            set_status(status='running')
            render_video(item,self.directory/(key+'.mp4'),scope,lambda n:set_status(progress=n))
            set_status(status='done',progress=1)
        except Exception as exc:set_status(status='error',error=str(exc))

    def remove(self,rid):
        for scope in ('cycle','all','highlight'):
            key=self.key(rid,scope);self.tasks.pop(key,None)
            (self.directory/(key+'.mp4')).unlink(missing_ok=True)

    def close(self):self.pool.shutdown(wait=True)
