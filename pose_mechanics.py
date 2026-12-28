"""Joint + barbell coupled 2D mechanics analysis.

Pure computation on top of saved pose landmarks and barbell tracking payload.
Never modifies immutable poses.result rows or VBT metrics, and strictly avoids
3D/coronal claims (spinal flexion, knee valgus, bilateral asymmetry).
"""
from __future__ import annotations

import math
from statistics import median

SUPPORTED_EXERCISES = ('squat', 'deadlift', 'bench', 'row')
SIDE_JOINTS = {
    'left': {'sh': 11, 'el': 13, 'wr': 15, 'hip': 23, 'kn': 25, 'an': 27, 'he': 29, 'to': 31},
    'right': {'sh': 12, 'el': 14, 'wr': 16, 'hip': 24, 'kn': 26, 'an': 28, 'he': 30, 'to': 32},
}
IGNORE_REASONS = {'multiple_people', 'identity_jump', 'temporal_unstable'}


def _finite(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _r1(v: float | None) -> float | None:
    return None if v is None or not _finite(v) else round(float(v), 1)


def _front_view(points, width: float, height: float) -> bool:
    if any(points[i] is None for i in (11, 12, 23, 24)):
        return False
    p = {i: (points[i][0] * width, points[i][1] * height) for i in (11, 12, 23, 24)}
    torso = (math.hypot(p[11][0] - p[23][0], p[11][1] - p[23][1])
             + math.hypot(p[12][0] - p[24][0], p[12][1] - p[24][1])) / 2.0
    sh_span = math.hypot(p[11][0] - p[12][0], p[11][1] - p[12][1])
    return torso > 0 and sh_span / torso > 0.85


def _interior(a, b, c) -> float | None:
    ux, uy = a[0] - b[0], a[1] - b[1]
    vx, vy = c[0] - b[0], c[1] - b[1]
    d = math.hypot(ux, uy) * math.hypot(vx, vy)
    if d < 1e-6:
        return None
    cos_v = max(-1.0, min(1.0, (ux * vx + uy * vy) / d))
    return math.degrees(math.acos(cos_v))


def _torso_angle(sh, hip, height: float) -> float | None:
    """Angle in degrees from vertical upward (0=upright, 90=horizontal)."""
    dx = sh[0] - hip[0]
    dy = sh[1] - hip[1]
    length = math.hypot(dx, dy)
    if length < max(6.0, 0.025 * height):
        return None
    # Shoulder far below hip (>120 deg) is invalid for squat/deadlift/row.
    cos_up = -dy / length
    if cos_up < -0.5:
        return None
    return math.degrees(math.acos(max(-1.0, min(1.0, cos_up))))


def _forearm_tilt(el, wr) -> float | None:
    """Angle in degrees of wrist-elbow segment relative to vertical."""
    dx = wr[0] - el[0]
    dy = wr[1] - el[1]
    if math.hypot(dx, dy) < 6.0:
        return None
    return math.degrees(math.atan2(abs(dx), max(1e-6, abs(dy))))


def _valid_bench_arm(sh, el, wr) -> bool:
    """Reject occluded bench arm geometries (collapsed wrist, wrist at/below elbow, impossible acute elbow angle)."""
    upper = math.hypot(sh[0] - el[0], sh[1] - el[1])
    forearm = math.hypot(wr[0] - el[0], wr[1] - el[1])
    if upper < 6.0 or forearm < max(10.0, 0.35 * upper):
        return False
    # In image coordinates (y downward), the gripped wrist at chest touch must sit clearly above the elbow.
    if el[1] - wr[1] < max(6.0, 0.25 * forearm):
        return False
    ang = _interior(sh, el, wr)
    return ang is not None and ang >= 35.0


def _is_truncated_start(ctx: _Ctx, rep: dict, rep_idx: int) -> bool:
    """True when the first concentric rep starts already mid-ascent at video frame 0 without a preceding eccentric phase."""
    if rep_idx != 0:
        return False
    sf = int(rep['start_frame'])
    if any(r.get('kind') == 'eccentric' and r['start_frame'] < sf for r in ctx.all_reps):
        return False
    first_f = min(ctx.bar) if ctx.bar else 0
    if sf > first_f + 3:
        return False
    start_vels = [ctx.vel[f] for f in range(first_f, sf + 1) if f in ctx.vel]
    return bool(start_vels) and min(start_vels) >= 0.15


def _choose_side(exercise: str, pose_result: dict, usable_frames: list[dict]) -> str:
    opt_side = (pose_result.get('options') or {}).get('side', 'auto')
    if opt_side in SIDE_JOINTS:
        return opt_side
    if exercise == 'bench':
        def upper_score(s: str):
            j = SIDE_JOINTS[s]
            ids = (j['sh'], j['el'], j['wr'])
            vis = [min(f['points'][i][2] if len(f['points'][i]) > 2 else 1.0 for i in ids)
                   for f in usable_frames if all(f['points'][i] is not None for i in ids)]
            return (len(vis), sum(vis))
        return max(SIDE_JOINTS, key=upper_score)
    pref = pose_result.get('side')
    if pref in SIDE_JOINTS:
        j = SIDE_JOINTS[pref]
        if any(f['points'][j['sh']] is not None and f['points'][j['hip']] is not None for f in usable_frames):
            return pref
    def lower_score(s: str):
        j = SIDE_JOINTS[s]
        ids = (j['sh'], j['hip'], j['kn'])
        return sum(1 for f in usable_frames if all(f['points'][i] is not None for i in ids))
    return max(SIDE_JOINTS, key=lower_score)


class _Ctx:
    """Pre-indexed coordinate lookup for one exercise analysis."""

    def __init__(self, exercise: str, payload: dict, pose_result: dict, usable: list[dict]):
        self.exercise = exercise
        analysis = payload.get('analysis') or {}
        seed = payload.get('seed') or {}
        self.fps = float(analysis.get('fps') or pose_result.get('fps') or 30.0)
        self.w = float(seed.get('width') or pose_result.get('width') or 0)
        self.h = float(seed.get('height') or pose_result.get('height') or 0)
        self.mpp_h = float(analysis.get('meters_per_pixel_h') or 0)
        self.mpp_v = float(analysis.get('meters_per_pixel_v') or 0)
        self.side = _choose_side(exercise, pose_result, usable)
        self.j = SIDE_JOINTS[self.side]

        self.bar: dict[int, tuple[float, float]] = {}
        self.vel: dict[int, float] = {}
        indices = analysis.get('frame_indices') or []
        path = analysis.get('bar_path') or []
        vels = analysis.get('velocities') or []
        for i, f in enumerate(indices):
            if i < len(path) and path[i] is not None and self.mpp_h > 0 and self.mpp_v > 0:
                xm, ym = path[i]
                if _finite(xm) and _finite(ym):
                    self.bar[int(f)] = (xm / self.mpp_h, self.h - ym / self.mpp_v)
            if i < len(vels) and _finite(vels[i]):
                self.vel[int(f)] = float(vels[i])

        self.poses: dict[int, dict] = {}
        for f in usable:
            idx = int(f['frame'])
            pts = f['points']
            px = {
                role: (pts[pid][0] * self.w, pts[pid][1] * self.h) if pts[pid] is not None else None
                for role, pid in self.j.items()
            }
            self.poses[idx] = {**px, 'raw': f}
        self.frames = sorted(self.poses)
        self.all_reps = sorted(analysis.get('repetitions') or [], key=lambda r: r['start_frame'])
        self.concs = [r for r in self.all_reps if r.get('kind') == 'concentric']
        self.facing = self._detect_facing()
        self.midfoot_x, self.midfoot_source = self._detect_midfoot()

    def bar_at(self, frame: int) -> tuple[float, float] | None:
        if frame in self.bar:
            return self.bar[frame]
        for d in (1, -1, 2, -2):
            if (frame + d) in self.bar:
                return self.bar[frame + d]
        return None

    def window(self, lo: int, hi: int, need: tuple[str, ...] = ()) -> list[int]:
        out = []
        for f in self.frames:
            if lo <= f <= hi:
                p = self.poses[f]
                if all(p[k] is not None for k in need):
                    out.append(f)
        return out

    def nearest(self, target: int, lo: int, hi: int, need: tuple[str, ...] = ()) -> int | None:
        cands = self.window(lo, hi, need)
        return min(cands, key=lambda f: abs(f - target)) if cands else None

    def _detect_facing(self) -> int | None:
        if self.exercise == 'bench':
            diffs = []
            for f in self.frames:
                p = self.poses[f]
                if p['sh'] and p['hip']:
                    diffs.append(p['sh'][0] - p['hip'][0])
            if len(diffs) >= 2:
                m = median(diffs)
                if abs(m) >= max(8.0, 0.05 * self.w):
                    return 1 if m > 0 else -1
            return None

        foot_dx = []
        knee_dx = []
        torso_dx = []
        for f in self.frames:
            p = self.poses[f]
            if p['he'] and p['to']:
                d = p['to'][0] - p['he'][0]
                if abs(d) <= 0.35 * self.h:
                    foot_dx.append(d)
            if p['kn'] and p['hip']:
                knee_dx.append(p['kn'][0] - p['hip'][0])
            if p['sh'] and p['hip']:
                torso_dx.append(p['sh'][0] - p['hip'][0])

        for arr, min_thr in ((foot_dx, max(4.0, 0.015 * self.h)),
                             (knee_dx, max(6.0, 0.025 * self.h)),
                             (torso_dx, max(6.0, 0.025 * self.h))):
            if len(arr) >= 3:
                m = median(arr)
                if abs(m) >= min_thr:
                    return 1 if m > 0 else -1
        return None

    def _detect_midfoot(self) -> tuple[float | None, str | None]:
        if self.exercise == 'bench':
            return None, None
        foot_xs, ankle_xs = [], []
        for f in self.frames:
            p = self.poses[f]
            if p['he'] and p['to'] and abs(p['to'][0] - p['he'][0]) <= 0.35 * self.h:
                foot_xs.append((p['he'][0] + p['to'][0]) * 0.5)
            if p['an']:
                ankle_xs.append(p['an'][0])
        if len(foot_xs) >= 3:
            return float(median(foot_xs)), 'foot'
        if len(ankle_xs) >= 3:
            return float(median(ankle_xs)), 'ankle'
        return None, None

    def bar_midfoot_cm(self, bar_pt: tuple[float, float] | None) -> tuple[float | None, bool]:
        if bar_pt is None or self.midfoot_x is None or self.mpp_h <= 0:
            return None, False
        raw = (bar_pt[0] - self.midfoot_x) * self.mpp_h * 100.0
        if self.facing is not None:
            return raw * self.facing, True
        return abs(raw), False


COMP_FLAGS = {'high_depth', 'good_morning', 'hip_shoot', 'soft_lockout', 'hyperextend', 'forearm_skew', 'torso_swing'}


def _bar_bottom_point(ctx: _Ctx, rep: dict, prev_end: int, pre_sec: float, post_sec: float):
    lo = max(prev_end + 1, int(round(rep['start_frame'] - pre_sec * ctx.fps)))
    hi = min(int(rep['end_frame']), int(round(rep['start_frame'] + post_sec * ctx.fps)))
    bar_cands = [(f, ctx.bar[f]) for f in range(lo, hi + 1) if f in ctx.bar]
    if not bar_cands:
        return None, None
    return max(bar_cands, key=lambda item: (item[1][1], -abs(item[0] - rep['start_frame'])))


def _bottom_frame(ctx: _Ctx, rep: dict, prev_end: int, pre_sec: float, post_sec: float,
                  need: tuple[str, ...]) -> int | None:
    lo = max(prev_end + 1, int(round(rep['start_frame'] - pre_sec * ctx.fps)))
    hi = min(int(rep['end_frame']), int(round(rep['start_frame'] + post_sec * ctx.fps)))
    cands = ctx.window(lo, hi, need)
    if not cands:
        return None
    bar_pts = [(f, ctx.bar_at(f)[1]) for f in cands if ctx.bar_at(f) is not None]
    if bar_pts:
        return max(bar_pts, key=lambda item: (item[1], -abs(item[0] - rep['start_frame'])))[0]
    return min(cands, key=lambda f: abs(f - rep['start_frame']))


def _is_late_comp(rows: list[dict], reasons: list[str], degrade_reasons: tuple[str, ...]) -> bool:
    if any(r in reasons for r in degrade_reasons):
        return True
    if len(rows) < 2:
        return False
    late_start = len(rows) // 2
    return any(set(r.get('flags') or ()) & COMP_FLAGS for r in rows[late_start:])


def _midfoot_signal(valid_m: list[dict], key: str, ctx: _Ctx, *,
                    label_cn: str, label_en: str,
                    ok_zh: str, ok_en: str, warn_zh: str, warn_en: str) -> dict:
    worst_m = max(valid_m, key=lambda r: abs(r['metrics'][key]))
    worst_v = worst_m['metrics'][key]
    vals = [r['metrics'][key] for r in valid_m]
    avg_m = sum(vals) / len(vals)
    signed = any(r['midfoot_signed'] for r in valid_m)

    if ctx.midfoot_source == 'ankle':
        val_zh = (f'踝前/后 {avg_m:+.1f} cm' if signed else f'距踝 {abs(avg_m):.1f} cm')
        val_en = (f'{avg_m:+.1f} cm vs ankle' if signed else f'{abs(avg_m):.1f} cm vs ankle')
        return {
            'key': 'midfoot', 'tone': 'cool',
            'label_zh': '参考踝线', 'label_en': 'Ankle ref',
            'value_zh': val_zh, 'value_en': val_en,
            'detail_zh': '未检出完整脚部，以踝关节垂直线作相对偏移参考（不套用足中标准）',
            'detail_en': 'Full foot not detected; shown relative to ankle line only',
            'frame': worst_m['ref_frame'], 'rep_number': worst_m['rep_number'],
        }

    max_abs = max(abs(v) for v in vals)
    off_ok = max_abs <= 4.5
    swing = signed and any(v > 2.5 for v in vals) and any(v < -2.5 for v in vals)
    if swing:
        val_zh = f'前后摆动 ±{max_abs:.1f} cm'
        val_en = f'Swing ±{max_abs:.1f} cm'
        detail_zh, detail_en = warn_zh, warn_en
    elif not off_ok and abs(avg_m) <= 4.5:
        val_zh = _dir_label_cn(worst_v, signed) + f'（第 {worst_m["rep_number"]} 次）'
        val_en = _dir_label_en(worst_v, signed) + f' (rep {worst_m["rep_number"]})'
        detail_zh, detail_en = warn_zh, warn_en
    else:
        val_zh = _dir_label_cn(avg_m, signed)
        val_en = _dir_label_en(avg_m, signed)
        detail_zh = ok_zh if off_ok else warn_zh
        detail_en = ok_en if off_ok else warn_en
    return {
        'key': 'midfoot', 'tone': 'good' if off_ok else 'warm',
        'label_zh': label_cn, 'label_en': label_en,
        'value_zh': val_zh, 'value_en': val_en,
        'detail_zh': detail_zh, 'detail_en': detail_en,
        'frame': worst_m['ref_frame'], 'rep_number': worst_m['rep_number'],
    }


def _dir_label_cn(offset_cm: float | None, signed: bool) -> str:
    if offset_cm is None:
        return '—'
    if not signed:
        return f'{abs(offset_cm):.1f} cm'
    if abs(offset_cm) < 1.5:
        return f'足中 ({offset_cm:+.1f} cm)'
    return f'前 {abs(offset_cm):.1f} cm' if offset_cm > 0 else f'后 {abs(offset_cm):.1f} cm'


def _dir_label_en(offset_cm: float | None, signed: bool) -> str:
    if offset_cm is None:
        return '—'
    if not signed:
        return f'{abs(offset_cm):.1f} cm'
    if abs(offset_cm) < 1.5:
        return f'Mid ({offset_cm:+.1f} cm)'
    return f'+{abs(offset_cm):.1f} cm fwd' if offset_cm > 0 else f'{abs(offset_cm):.1f} cm back'


def _analyze_squat(ctx: _Ctx) -> dict:
    columns = [
        {'key': 'depth_cm', 'zh': '蹲深(髋-膝)', 'en': 'Depth', 'unit': 'cm', 'signed': True},
        {'key': 'ascent_lean_delta_deg', 'zh': '起身前倾Δ', 'en': 'Lean Δ', 'unit': '°', 'signed': True},
        {'key': 'midfoot_offset_cm', 'zh': '距足中', 'en': 'Midfoot', 'unit': 'cm', 'signed': True},
    ]
    rows = []
    prev_end = -1
    for rep_idx, rep in enumerate(ctx.concs):
        if _is_truncated_start(ctx, rep, rep_idx):
            rows.append({
                'rep_number': rep['rep_number'],
                'ref_frame': rep['start_frame'],
                'metrics': {'depth_cm': None, 'ascent_lean_delta_deg': None, 'midfoot_offset_cm': None},
                'depth_state': None,
                'bottom_torso_deg': None,
                'lean_peak_frame': None,
                'midfoot_signed': False,
                'flags': [],
            })
            prev_end = rep['end_frame']
            continue
        bar_min_f, bar_bottom_pt = _bar_bottom_point(ctx, rep, prev_end, 0.25, 0.15)

        # Depth only needs hip+knee so plate occlusion over shoulder does not hide depth.
        depth_f = _bottom_frame(ctx, rep, prev_end, 0.30, 0.18, ('hip', 'kn'))
        if depth_f is not None and bar_bottom_pt is not None:
            df_bar = ctx.bar_at(depth_f)
            if df_bar is not None and (bar_bottom_pt[1] - df_bar[1]) * ctx.mpp_v * 100.0 > 4.5:
                # Reject mid-ascent/mid-descent frames when true bottom is occluded.
                depth_f = None

        depth_cm = None
        depth_state = None
        bottom_torso = None
        ascent_delta = None
        lean_peak_f = None
        mid_cm, mid_signed = ctx.bar_midfoot_cm(bar_bottom_pt if bar_bottom_pt is not None else ctx.bar_at(rep['start_frame']))
        flags = []

        if depth_f is not None:
            p = ctx.poses[depth_f]
            depth_cm = (p['hip'][1] - p['kn'][1]) * ctx.mpp_v * 100.0
            depth_state = 'below' if depth_cm >= 1.0 else ('parallel' if depth_cm >= -2.0 else 'high')
            if depth_state == 'high':
                flags.append('high_depth')
        if ctx.midfoot_source == 'foot' and mid_cm is not None and abs(mid_cm) > 5.5:
            flags.append('midfoot_drift')

        # Robust bottom torso baseline near bottom (within 16 cm of bar min);
        # prefer descent-side median of last 3 frames to bridge 45cm plate occlusion at bottom.
        pre_lo = max(prev_end + 1, int(round(rep['start_frame'] - 0.45 * ctx.fps)))
        def torso_series(lo_f, hi_f):
            vals = []
            for f in ctx.window(lo_f, hi_f, ('sh', 'hip')):
                if bar_bottom_pt is not None:
                    fb = ctx.bar_at(f)
                    if fb is not None and (bar_bottom_pt[1] - fb[1]) * ctx.mpp_v * 100.0 > 16.0:
                        continue
                ang = _torso_angle(ctx.poses[f]['sh'], ctx.poses[f]['hip'], ctx.h)
                if ang is not None:
                    vals.append(ang)
            return vals

        pre_vals = torso_series(pre_lo, int(rep['start_frame']))
        if pre_vals:
            bottom_torso = float(median(pre_vals[-3:]))
        else:
            post_hi = min(int(rep['end_frame']), int(round(rep['start_frame'] + 0.25 * ctx.fps)))
            post_vals = torso_series(int(rep['start_frame']), post_hi)
            if post_vals:
                bottom_torso = float(median(post_vals[:3]))

        ascent_end = int(round(rep['start_frame'] + 0.55 * (rep['end_frame'] - rep['start_frame'])))
        ascent_frames = ctx.window(rep['start_frame'], ascent_end, ('sh', 'hip'))
        if bottom_torso is not None and len(ascent_frames) >= 2:
            series = []
            for f in ascent_frames:
                ang = _torso_angle(ctx.poses[f]['sh'], ctx.poses[f]['hip'], ctx.h)
                if ang is not None:
                    series.append((f, ang))
            if len(series) >= 2:
                if len(series) >= 3:
                    smoothed = [
                        (series[i][0], float(median(series[j][1] for j in range(max(0, i - 1), min(len(series), i + 2)))))
                        for i in range(len(series))
                    ]
                else:
                    smoothed = series
                peak_f, peak_ang = max(smoothed, key=lambda item: item[1])
                ascent_delta = max(0.0, peak_ang - bottom_torso)
                lean_peak_f = peak_f
                if ascent_delta >= 10.0:
                    flags.append('good_morning')

        ref_f = depth_f if depth_f is not None else (bar_min_f if bar_min_f is not None else rep['start_frame'])
        rows.append({
            'rep_number': rep['rep_number'],
            'ref_frame': ref_f,
            'metrics': {
                'depth_cm': _r1(depth_cm),
                'ascent_lean_delta_deg': _r1(ascent_delta),
                'midfoot_offset_cm': _r1(mid_cm),
            },
            'depth_state': depth_state,
            'bottom_torso_deg': _r1(bottom_torso),
            'lean_peak_frame': lean_peak_f,
            'midfoot_signed': mid_signed,
            'flags': flags,
        })
        prev_end = rep['end_frame']

    valid_d = [r for r in rows if r['metrics']['depth_cm'] is not None]
    valid_l = [r for r in rows if r['metrics']['ascent_lean_delta_deg'] is not None]
    valid_m = [r for r in rows if r['metrics']['midfoot_offset_cm'] is not None]
    if not valid_d and not valid_l:
        return {'status': 'limited', 'columns': columns, 'signals': [], 'repetitions': rows, 'takeaway': None}

    signals = []
    comp_reasons = []
    jump_f = None
    jump_r = None

    if valid_d:
        below_or_par = [r for r in valid_d if r['depth_state'] in ('below', 'parallel')]
        high_reps = [r for r in valid_d if r['depth_state'] == 'high']
        avg_d = sum(r['metrics']['depth_cm'] for r in valid_d) / len(valid_d)
        worst_d = min(valid_d, key=lambda r: r['metrics']['depth_cm'])
        if not high_reps:
            signals.append({
                'key': 'depth', 'tone': 'good',
                'label_zh': '蹲深达标', 'label_en': 'Depth',
                'value_zh': f'{len(below_or_par)}/{len(valid_d)} 过平行',
                'value_en': f'{len(below_or_par)}/{len(valid_d)} hit depth',
                'detail_zh': f'均髋低于膝 {avg_d:+.1f} cm',
                'detail_en': f'Avg hip vs knee {avg_d:+.1f} cm',
                'frame': worst_d['ref_frame'], 'rep_number': worst_d['rep_number'],
            })
        else:
            comp_reasons.append('high_depth')
            jump_f = jump_f or worst_d['ref_frame']
            jump_r = jump_r or worst_d['rep_number']
            rep_nums = '、'.join(str(r['rep_number']) for r in high_reps)
            signals.append({
                'key': 'depth', 'tone': 'warm',
                'label_zh': '部分偏浅', 'label_en': 'High depth',
                'value_zh': f'第 {rep_nums} 次未过平行',
                'value_en': f'Rep {", ".join(str(r["rep_number"]) for r in high_reps)} high',
                'detail_zh': f'最浅髋高于膝 {abs(worst_d["metrics"]["depth_cm"]):.1f} cm',
                'detail_en': f'Shallowest {worst_d["metrics"]["depth_cm"]:+.1f} cm',
                'frame': worst_d['ref_frame'], 'rep_number': worst_d['rep_number'],
            })

    if valid_l:
        worst_l = max(valid_l, key=lambda r: r['metrics']['ascent_lean_delta_deg'])
        peak_d = worst_l['metrics']['ascent_lean_delta_deg']
        if peak_d >= 10.0:
            comp_reasons.append('good_morning')
            jump_f = worst_l['lean_peak_frame'] or worst_l['ref_frame']
            jump_r = worst_l['rep_number']
            signals.append({
                'key': 'lean', 'tone': 'warn',
                'label_zh': '防早安蹲', 'label_en': 'Hip rise / lean',
                'value_zh': f'起身前倾 +{peak_d:.0f}°',
                'value_en': f'+{peak_d:.0f}° lean on ascent',
                'detail_zh': f'第 {worst_l["rep_number"]} 次起身初期屁股先抬，躯干明显前压',
                'detail_en': f'Rep {worst_l["rep_number"]} torso pitched forward early in ascent',
                'frame': jump_f, 'rep_number': worst_l['rep_number'],
            })
        else:
            signals.append({
                'key': 'lean', 'tone': 'good' if peak_d < 6.0 else 'cool',
                'label_zh': '起身躯干', 'label_en': 'Ascent torso',
                'value_zh': f'最大 +{peak_d:.0f}°（稳）' if peak_d < 6.0 else f'微倾 +{peak_d:.0f}°',
                'value_en': f'Max +{peak_d:.0f}° (solid)' if peak_d < 6.0 else f'+{peak_d:.0f}° mild lean',
                'detail_zh': '起身瞬间躯干夹角稳住，核心支撑有效',
                'detail_en': 'Torso angle held steady coming out of the hole',
                'frame': worst_l['lean_peak_frame'] or worst_l['ref_frame'], 'rep_number': worst_l['rep_number'],
            })

    if valid_m:
        signals.append(_midfoot_signal(
            valid_m, 'midfoot_offset_cm', ctx,
            label_cn='足中重心', label_en='Midfoot',
            ok_zh='底部杠铃贴近足中垂线', ok_en='Bar stayed close to midfoot',
            warn_zh='杠铃偏离足中垂线，注意重心落稳足心', warn_en='Bar drifted from midfoot; keep pressure over mid-foot',
        ))

    # Intra-set progressive breakdown check
    if len(valid_d) >= 2:
        depth_drop = valid_d[0]['metrics']['depth_cm'] - valid_d[-1]['metrics']['depth_cm']
        if depth_drop >= 5.0 and 'depth_drop' not in comp_reasons:
            comp_reasons.append('depth_drop')
            jump_f = jump_f or valid_d[-1]['ref_frame']
            jump_r = jump_r or valid_d[-1]['rep_number']
    valid_t = [r for r in rows if r['bottom_torso_deg'] is not None]
    if len(valid_t) >= 2:
        if valid_t[-1]['bottom_torso_deg'] - valid_t[0]['bottom_torso_deg'] >= 8.0 and 'torso_drift' not in comp_reasons:
            comp_reasons.append('torso_drift')
            jump_f = jump_f or valid_t[-1]['ref_frame']
            jump_r = jump_r or valid_t[-1]['rep_number']

    takeaway = _build_squat_takeaway(rows, valid_d, valid_l, comp_reasons, jump_f, jump_r)
    return {'columns': columns, 'signals': signals, 'repetitions': rows, 'takeaway': takeaway}


def _build_squat_takeaway(rows, valid_d, valid_l, reasons, jump_f, jump_r):
    late_comp = _is_late_comp(rows, reasons, ('depth_drop', 'torso_drift'))
    if 'good_morning' in reasons and ('high_depth' in reasons or 'depth_drop' in reasons):
        r = max(valid_l, key=lambda x: x['metrics']['ascent_lean_delta_deg'])
        return {
            'tone': 'warn', 'compensation': True, 'late_compensation': late_comp,
            'compensation_reasons': reasons, 'jump_frame': jump_f, 'jump_rep': jump_r,
            'title_zh': '蹲深变浅且起身早安蹲，出现明显技术代偿',
            'title_en': 'Shallower depth with forward torso pitch on ascent',
            'detail_zh': f'第 {r["rep_number"]} 次起身多前倾 +{r["metrics"]["ascent_lean_delta_deg"]:.0f}°，并出现未过平行或后程缩浅',
            'detail_en': f'Rep {r["rep_number"]} pitched +{r["metrics"]["ascent_lean_delta_deg"]:.0f}° while depth shortened',
        }
    if 'good_morning' in reasons:
        r = max(valid_l, key=lambda x: x['metrics']['ascent_lean_delta_deg'])
        return {
            'tone': 'warm', 'compensation': True, 'late_compensation': late_comp,
            'compensation_reasons': reasons, 'jump_frame': jump_f, 'jump_rep': jump_r,
            'title_zh': f'第 {r["rep_number"]} 次起身前倾 +{r["metrics"]["ascent_lean_delta_deg"]:.0f}°，有臀部先翘趋势',
            'title_en': f'Torso pitched +{r["metrics"]["ascent_lean_delta_deg"]:.0f}° out of the hole on rep {r["rep_number"]}',
            'detail_zh': '蹲深达标但出底瞬间屁股先起，下组注意挺胸顶杠、脚跟压实',
            'detail_en': 'Hit depth, but hips rose faster than shoulders; drive chest up out of bottom',
        }
    if 'high_depth' in reasons or 'depth_drop' in reasons:
        return {
            'tone': 'warm', 'compensation': True, 'late_compensation': late_comp,
            'compensation_reasons': reasons, 'jump_frame': jump_f, 'jump_rep': jump_r,
            'title_zh': '后程或部分次数未过平行，存在偷深度情况',
            'title_en': 'Depth drifted high on late or flagged reps',
            'detail_zh': '疲劳下蹲幅略有收缩，核对动作下放最低点再发力起身',
            'detail_en': 'Hip crease stayed above knee or rose late in the set; hold full depth',
        }
    if 'torso_drift' in reasons:
        valid_t = [r for r in rows if r['bottom_torso_deg'] is not None]
        t0, t1 = valid_t[0]['bottom_torso_deg'], valid_t[-1]['bottom_torso_deg']
        d_t = round(t1 - t0)
        return {
            'tone': 'warm', 'compensation': True, 'late_compensation': True,
            'compensation_reasons': reasons, 'jump_frame': jump_f, 'jump_rep': jump_r,
            'title_zh': f'后程底部躯干前倾增大 (+{d_t}°)，疲劳下折叠明显',
            'title_en': f'Bottom torso lean increased (+{d_t}°) late in the set',
            'detail_zh': f'底部躯干从 {t0:.0f}° 增至 {t1:.0f}°，注意保持上背张力',
            'detail_en': f'Bottom lean widened from {t0:.0f}° to {t1:.0f}°',
        }
    if reasons:
        return {
            'tone': 'warm', 'compensation': True, 'late_compensation': late_comp,
            'compensation_reasons': reasons,
            'jump_frame': jump_f or (rows[-1]['ref_frame'] if rows else None),
            'jump_rep': jump_r or (rows[-1]['rep_number'] if rows else None),
            'title_zh': '深蹲动作细节存在偏差，可跳转关键帧核对',
            'title_en': 'Squat form showed minor drift; tap frame to review',
            'detail_zh': '部分技术指标超出稳态阈值',
            'detail_en': 'Some mechanics metrics shifted beyond steady thresholds',
        }
    d_avg = sum(r['metrics']['depth_cm'] for r in valid_d) / len(valid_d) if valid_d else None
    l_max = max(r['metrics']['ascent_lean_delta_deg'] for r in valid_l) if valid_l else None
    parts_zh = ([f'均低于平行 {d_avg:.1f} cm' if d_avg >= 0 else f'贴近平行 {d_avg:+.1f} cm'] if d_avg is not None else []) + ([f'起身最大前倾仅 +{l_max:.0f}°'] if l_max is not None else [])
    parts_en = ([f'avg {d_avg:+.1f} cm below knee'] if d_avg is not None else []) + ([f'max +{l_max:.0f}° ascent lean'] if l_max is not None else [])
    single_rep = len(rows) == 1
    if valid_d and valid_l:
        title_zh = '单次深蹲达标且起身姿态稳，无早安代偿' if single_rep else '深蹲全部达标且起身姿态极稳，无早安代偿'
        title_en = 'Clean depth and steady torso on this rep' if single_rep else 'Consistent depth with rock-solid torso out of the hole'
    elif valid_d:
        title_zh = '深蹲深度达标'
        title_en = 'Consistent squat depth'
    else:
        title_zh = '起身躯干姿态稳，无早安代偿'
        title_en = 'Steady torso angle out of the hole'
    return {
        'tone': 'good', 'compensation': False, 'late_compensation': False, 'compensation_reasons': [],
        'jump_frame': jump_f or (rows[-1]['ref_frame'] if rows else None),
        'jump_rep': jump_r or (rows[-1]['rep_number'] if rows else None),
        'title_zh': title_zh,
        'title_en': title_en,
        'detail_zh': ' · '.join(parts_zh) or '下肢与躯干控制稳定',
        'detail_en': ' · '.join(parts_en) or 'Clean lower-body and torso mechanics',
    }


def _analyze_deadlift(ctx: _Ctx) -> dict:
    columns = [
        {'key': 'hip_shoot_deg', 'zh': '起拉抬臀Δ', 'en': 'Hip shoot', 'unit': '°', 'signed': True},
        {'key': 'setup_midfoot_cm', 'zh': '离地距足中', 'en': 'Start bar', 'unit': 'cm', 'signed': True},
        {'key': 'lockout_hip_deg', 'zh': '顶峰髋角', 'en': 'Lock hip', 'unit': '°', 'signed': False},
    ]
    rows = []
    prev_end = -1
    for rep in ctx.concs:
        setup_lo = max(prev_end + 1, int(round(rep['start_frame'] - 0.45 * ctx.fps)))
        setup_hi = int(rep['start_frame'])
        start_bar = ctx.bar_at(rep['start_frame'])
        setup_cands = []
        for f in ctx.window(setup_lo, setup_hi, ('sh', 'hip', 'kn')):
            b = ctx.bar_at(f)
            if start_bar is not None and b is not None and abs(b[1] - start_bar[1]) * ctx.mpp_v * 100.0 > 2.5:
                continue
            # Lowest / settled hip position while bar rests on floor prior to pull initiation.
            setup_cands.append((ctx.poses[f]['hip'][1], -abs(f - rep['start_frame']), f))
        setup_f = (
            max(setup_cands)[2]
            if setup_cands
            else ctx.nearest(rep['start_frame'], setup_lo, min(int(rep['end_frame']), int(round(rep['start_frame'] + 0.08 * ctx.fps))), ('sh', 'hip', 'kn'))
        )

        early_lo = setup_f if setup_f is not None else rep['start_frame']
        early_end = min(int(rep['end_frame']), int(round(rep['start_frame'] + max(0.35 * (rep['end_frame'] - rep['start_frame']), 0.25 * ctx.fps))))
        early_frames = ctx.window(early_lo, early_end, ('sh', 'hip'))

        lock_lo = max(rep['start_frame'], int(round(rep['end_frame'] - 0.18 * ctx.fps)))
        lock_hi = int(round(rep['end_frame'] + 0.15 * ctx.fps))
        lock_f = ctx.nearest(rep['end_frame'], lock_lo, lock_hi, ('sh', 'hip', 'kn'))

        hip_shoot_deg = None
        hip_rise_cm = None
        hip_lead_cm = None
        hip_shoot_f = None
        hip_shoot = False
        setup_mid_cm = None
        mid_signed = False
        lock_hip = None
        lock_torso = None
        lock_state = None
        flags = []

        setup_mid_cm, mid_signed = ctx.bar_midfoot_cm(start_bar)

        if setup_f is not None:
            sp = ctx.poses[setup_f]
            setup_torso = _torso_angle(sp['sh'], sp['hip'], ctx.h)
            rom_m = abs(float(rep.get('range_of_motion') or 0.45))
            bar_limit_cm = max(6.0, 0.20 * rom_m * 100.0)
            best_shoot = None
            for f in early_frames:
                ep = ctx.poses[f]
                t_ang = _torso_angle(ep['sh'], ep['hip'], ctx.h)
                if setup_torso is None or t_ang is None:
                    continue
                b = ctx.bar_at(f)
                bar_rise_cm = (start_bar[1] - b[1]) * ctx.mpp_v * 100.0 if (start_bar and b) else 0.0
                if start_bar and b and bar_rise_cm > bar_limit_cm and f > rep['start_frame'] + 2:
                    continue
                h_rise = (sp['hip'][1] - ep['hip'][1]) * ctx.mpp_v * 100.0
                h_lead = h_rise - max(0.0, bar_rise_cm)
                t_inc = t_ang - setup_torso
                score = (t_inc, h_lead)
                if best_shoot is None or score > best_shoot[0]:
                    best_shoot = (score, f, t_inc, h_rise, h_lead)
            if best_shoot is not None:
                _, hip_shoot_f, hip_shoot_deg, hip_rise_cm, hip_lead_cm = best_shoot
                if hip_shoot_deg >= 6.0 or (hip_rise_cm >= 5.0 and hip_lead_cm >= 4.0):
                    hip_shoot = True
                    flags.append('hip_shoot')

        if lock_f is not None:
            lp = ctx.poses[lock_f]
            lock_hip = _interior(lp['sh'], lp['hip'], lp['kn'])
            lock_torso = _torso_angle(lp['sh'], lp['hip'], ctx.h)
            torso_len = math.hypot(lp['sh'][0] - lp['hip'][0], lp['sh'][1] - lp['hip'][1])
            if lock_torso is not None and ctx.facing is not None and torso_len > 0:
                if (lp['sh'][0] - lp['hip'][0]) * ctx.facing < -0.22 * torso_len and lock_torso >= 18.0:
                    lock_state = 'hyperextend'
                    flags.append('hyperextend')
            if lock_state is None and lock_hip is not None:
                if lock_hip >= 165.0:
                    lock_state = 'locked'
                else:
                    lock_state = 'soft'
                    flags.append('soft_lockout')

        ref_f = hip_shoot_f if hip_shoot else (setup_f if setup_f is not None else rep['start_frame'])
        rows.append({
            'rep_number': rep['rep_number'],
            'ref_frame': ref_f,
            'metrics': {
                'hip_shoot_deg': _r1(hip_shoot_deg),
                'setup_midfoot_cm': _r1(setup_mid_cm),
                'lockout_hip_deg': _r1(lock_hip),
            },
            'hip_shoot': hip_shoot,
            'hip_rise_cm': _r1(hip_rise_cm),
            'hip_lead_cm': _r1(hip_lead_cm),
            'midfoot_signed': mid_signed,
            'lock_state': lock_state,
            'lock_torso_deg': _r1(lock_torso),
            'lock_frame': lock_f,
            'flags': flags,
        })
        prev_end = rep['end_frame']

    valid_hs = [r for r in rows if r['metrics']['hip_shoot_deg'] is not None]
    valid_mid = [r for r in rows if r['metrics']['setup_midfoot_cm'] is not None]
    valid_lock = [r for r in rows if r['metrics']['lockout_hip_deg'] is not None]
    if not valid_hs and not valid_lock:
        return {'status': 'limited', 'columns': columns, 'signals': [], 'repetitions': rows, 'takeaway': None}
    shoot_bad = [r for r in rows if r['hip_shoot']]
    soft_bad = [r for r in rows if r['lock_state'] == 'soft']
    hyp_bad = [r for r in rows if r['lock_state'] == 'hyperextend']

    signals = []
    reasons = []
    jump_f = None
    jump_r = None

    if valid_hs:
        worst_hs = max(valid_hs, key=lambda r: r['metrics']['hip_shoot_deg'])
        if shoot_bad:
            reasons.append('hip_shoot')
            wb = max(shoot_bad, key=lambda r: r['metrics']['hip_shoot_deg'] or 0)
            jump_f = wb['ref_frame']
            jump_r = wb['rep_number']
            deg = wb['metrics']['hip_shoot_deg']
            lead = wb['hip_lead_cm'] or 0
            signals.append({
                'key': 'hip_shoot', 'tone': 'warn' if deg >= 9.0 else 'warm',
                'label_zh': '启动顺序', 'label_en': 'Pull start',
                'value_zh': f'离地前屁股先抬 (+{deg:.0f}°)' if deg >= 5 else f'臀先升 +{lead:.1f} cm',
                'value_en': f'Hips rose early (+{deg:.0f}°)',
                'detail_zh': f'第 {wb["rep_number"]} 次杠铃离地前髋部超前抬升 {lead:.1f} cm，易变直腿硬拉',
                'detail_en': f'Rep {wb["rep_number"]} hips shot up {lead:.1f} cm before bar left floor',
                'frame': wb['ref_frame'], 'rep_number': wb['rep_number'],
            })
        else:
            signals.append({
                'key': 'hip_shoot', 'tone': 'good',
                'label_zh': '启动顺序', 'label_en': 'Pull start',
                'value_zh': '髋与杠铃同步离地',
                'value_en': 'Hips & bar rose together',
                'detail_zh': f'启动背角稳定（变化 ≤ {abs(worst_hs["metrics"]["hip_shoot_deg"]):.0f}°），蹬地传导干净',
                'detail_en': 'Back angle held off the floor without hip shoot',
                'frame': worst_hs['ref_frame'], 'rep_number': worst_hs['rep_number'],
            })

    if valid_mid:
        signals.append(_midfoot_signal(
            valid_mid, 'setup_midfoot_cm', ctx,
            label_cn='起拉位置', label_en='Bar over foot',
            ok_zh='杠铃紧贴胫骨/足中垂直起拉', ok_en='Bar started right over midfoot',
            warn_zh='起拉杠铃偏离足中垂线，注意拉紧后背把杠贴近小腿', warn_en='Bar started away from midfoot; wedge tighter before pull',
        ))

    if valid_lock:
        worst_lk = min(valid_lock, key=lambda r: r['metrics']['lockout_hip_deg'])
        if hyp_bad:
            reasons.append('hyperextend')
            hb = hyp_bad[0]
            jump_f = jump_f or hb['lock_frame']
            jump_r = jump_r or hb['rep_number']
            signals.append({
                'key': 'lockout', 'tone': 'warm',
                'label_zh': '顶峰锁定', 'label_en': 'Lockout',
                'value_zh': f'第 {hb["rep_number"]} 次略后仰顶腰',
                'value_en': f'Rep {hb["rep_number"]} lean back',
                'detail_zh': '锁定顶胯即可，无需刻意大幅后仰',
                'detail_en': 'Stand tall with glutes; avoid leaning back past vertical',
                'frame': hb['lock_frame'] or hb['ref_frame'], 'rep_number': hb['rep_number'],
            })
        elif soft_bad:
            reasons.append('soft_lockout')
            sb = min(soft_bad, key=lambda r: r['metrics']['lockout_hip_deg'])
            jump_f = jump_f or sb['lock_frame']
            jump_r = jump_r or sb['rep_number']
            signals.append({
                'key': 'lockout', 'tone': 'warm',
                'label_zh': '顶峰锁定', 'label_en': 'Lockout',
                'value_zh': f'第 {sb["rep_number"]} 次略欠伸髋 ({sb["metrics"]["lockout_hip_deg"]:.0f}°)',
                'value_en': f'Rep {sb["rep_number"]} soft hip ({sb["metrics"]["lockout_hip_deg"]:.0f}°)',
                'detail_zh': '顶峰髋部未完全展开至 165°+，注意夹臀站直',
                'detail_en': 'Hips finished slightly shy of full extension (<165°)',
                'frame': sb['lock_frame'] or sb['ref_frame'], 'rep_number': sb['rep_number'],
            })
        else:
            signals.append({
                'key': 'lockout', 'tone': 'good',
                'label_zh': '顶峰锁定', 'label_en': 'Lockout',
                'value_zh': f'锁定完整（髋 {worst_lk["metrics"]["lockout_hip_deg"]:.0f}°）',
                'value_en': f'Clean lockout (hip {worst_lk["metrics"]["lockout_hip_deg"]:.0f}°)',
                'detail_zh': '顶峰伸髋充分且未过度后仰',
                'detail_en': 'Full hip extension with neutral finish',
                'frame': worst_lk['lock_frame'] or worst_lk['ref_frame'], 'rep_number': worst_lk['rep_number'],
            })

    late_comp = _is_late_comp(rows, reasons, ())
    if 'hip_shoot' in reasons:
        takeaway = {
            'tone': 'warn', 'compensation': True, 'late_compensation': late_comp,
            'compensation_reasons': reasons, 'jump_frame': jump_f, 'jump_rep': jump_r,
            'title_zh': '硬拉启动出现“臀部先起”，离地前先伸膝折腰',
            'title_en': 'Hips shot up before the bar broke the floor',
            'detail_zh': '起拉瞬间先预紧背阔与股四头蹬地，让髋和杠铃同速上升',
            'detail_en': 'Pull slack and push the floor with legs so hips and bar rise together',
        }
    elif 'soft_lockout' in reasons or 'hyperextend' in reasons:
        takeaway = {
            'tone': 'warm', 'compensation': True, 'late_compensation': late_comp,
            'compensation_reasons': reasons, 'jump_frame': jump_f, 'jump_rep': jump_r,
            'title_zh': '硬拉启动平稳，顶峰锁定细节可微调',
            'title_en': 'Clean floor break; check top lockout',
            'detail_zh': '已标记顶峰欠伸髋或后仰顶腰帧，点按可直跳核对',
            'detail_en': 'Flagged lockout posture on top frame; tap signal to review',
        }
    else:
        single_rep = len(rows) == 1
        takeaway = {
            'tone': 'good', 'compensation': False, 'late_compensation': False, 'compensation_reasons': [],
            'jump_frame': rows[-1]['lock_frame'] or rows[-1]['ref_frame'] if rows else None,
            'jump_rep': rows[-1]['rep_number'] if rows else None,
            'title_zh': '单次硬拉髋杠同步，锁定扎实' if single_rep else '硬拉启动髋杠同步，顶峰锁定扎实',
            'title_en': 'Clean floor break and solid lockout' if single_rep else 'Synchronized pull off floor and solid lockout',
            'detail_zh': '离地背角稳定，无明显臀部先起或未锁死',
            'detail_en': 'Maintained back angle off the floor with clean hip extension',
        }
    return {'columns': columns, 'signals': signals, 'repetitions': rows, 'takeaway': takeaway}


def _analyze_bench(ctx: _Ctx) -> dict:
    columns = [
        {'key': 'forearm_tilt_deg', 'zh': '小臂偏垂', 'en': 'Forearm tilt', 'unit': '°', 'signed': False},
        {'key': 'bottom_elbow_deg', 'zh': '底部肘角', 'en': 'Bottom elbow', 'unit': '°', 'signed': False},
        {'key': 'touch_to_shoulder_cm', 'zh': '落点距肩', 'en': 'Touch offset', 'unit': 'cm', 'signed': True},
    ]
    rows = []
    sh_xs: list[float] = []
    bar_bottom_ys: dict[int, float] = {}
    bf_by_rep: dict[int, int] = {}
    prev_end = -1
    for rep_idx, rep in enumerate(ctx.concs):
        if _is_truncated_start(ctx, rep, rep_idx):
            rows.append({
                'rep_number': rep['rep_number'],
                'ref_frame': rep['start_frame'],
                'metrics': {
                    'forearm_tilt_deg': None,
                    'bottom_elbow_deg': None,
                    'touch_to_shoulder_cm': None,
                },
                'touch_signed': False,
                'flags': [],
            })
            prev_end = rep['end_frame']
            continue

        bar_min_f, bar_bottom_pt = _bar_bottom_point(ctx, rep, prev_end, 0.25, 0.15)
        lo = max(prev_end + 1, int(round(rep['start_frame'] - 0.25 * ctx.fps)))
        hi = min(int(rep['end_frame']), int(round(rep['start_frame'] + 0.15 * ctx.fps)))
        valid_cands = []
        for f in ctx.window(lo, hi, ('sh', 'el', 'wr')):
            p = ctx.poses[f]
            if not _valid_bench_arm(p['sh'], p['el'], p['wr']):
                continue
            if bar_bottom_pt is not None:
                fb = ctx.bar_at(f)
                if fb is not None and (bar_bottom_pt[1] - fb[1]) * ctx.mpp_v * 100.0 > 5.0:
                    continue
            valid_cands.append(f)

        bf = None
        if valid_cands:
            bar_pts = [(f, ctx.bar_at(f)[1]) for f in valid_cands if ctx.bar_at(f) is not None]
            if bar_pts:
                bf = max(bar_pts, key=lambda item: (item[1], -abs(item[0] - rep['start_frame'])))[0]
            else:
                bf = min(valid_cands, key=lambda f: abs(f - rep['start_frame']))

        tilt_deg = None
        elbow_deg = None
        flags = []

        if bf is not None:
            p = ctx.poses[bf]
            tilt_deg = _forearm_tilt(p['el'], p['wr'])
            elbow_deg = _interior(p['sh'], p['el'], p['wr'])
            if tilt_deg is not None and tilt_deg >= 12.0:
                flags.append('forearm_skew')
            sh_xs.append(p['sh'][0])
            bf_by_rep[rep['rep_number']] = bf
            b = ctx.bar_at(bf)
            by = bar_bottom_pt[1] if bar_bottom_pt is not None else (b[1] if b is not None else None)
            if by is not None:
                bar_bottom_ys[rep['rep_number']] = by

        rows.append({
            'rep_number': rep['rep_number'],
            'ref_frame': bf if bf is not None else (bar_min_f if bar_min_f is not None else rep['start_frame']),
            'metrics': {
                'forearm_tilt_deg': _r1(tilt_deg),
                'bottom_elbow_deg': _r1(elbow_deg),
                'touch_to_shoulder_cm': None,
            },
            'touch_signed': False,
            'flags': flags,
        })
        prev_end = rep['end_frame']

    bench_sh_x = float(median(sh_xs)) if len(sh_xs) >= 2 else None
    raw_touch_dx = {}
    for row in rows:
        bf = bf_by_rep.get(row['rep_number'])
        if bf is None or ctx.mpp_h <= 0:
            continue
        b = ctx.bar_at(bf)
        if b is None:
            continue
        ref_sh_x = bench_sh_x if bench_sh_x is not None else ctx.poses[bf]['sh'][0]
        dx_cm = (b[0] - ref_sh_x) * ctx.mpp_h * 100.0
        raw_touch_dx[row['rep_number']] = dx_cm
        if ctx.facing is not None:
            # facing holds head direction (+1 = head on right), so footward is -facing.
            row['metrics']['touch_to_shoulder_cm'] = _r1(dx_cm * (-ctx.facing))
            row['touch_signed'] = True
        else:
            row['metrics']['touch_to_shoulder_cm'] = _r1(abs(dx_cm))
            row['touch_signed'] = False

    valid_t = [r for r in rows if r['metrics']['forearm_tilt_deg'] is not None]
    valid_e = [r for r in rows if r['metrics']['bottom_elbow_deg'] is not None]
    valid_o = [r for r in rows if r['metrics']['touch_to_shoulder_cm'] is not None]
    if not valid_t and not valid_e:
        return {'status': 'limited', 'columns': columns, 'signals': [], 'repetitions': rows, 'takeaway': None}

    signals = []
    reasons = []
    jump_f = None
    jump_r = None

    if valid_t:
        worst_t = max(valid_t, key=lambda r: r['metrics']['forearm_tilt_deg'])
        avg_t = sum(r['metrics']['forearm_tilt_deg'] for r in valid_t) / len(valid_t)
        if worst_t['metrics']['forearm_tilt_deg'] >= 12.0:
            reasons.append('forearm_skew')
            jump_f = worst_t['ref_frame']
            jump_r = worst_t['rep_number']
            signals.append({
                'key': 'forearm', 'tone': 'warm',
                'label_zh': '触胸小臂', 'label_en': 'Forearm stack',
                'value_zh': f'偏垂 {worst_t["metrics"]["forearm_tilt_deg"]:.0f}°（偏斜）',
                'value_en': f'{worst_t["metrics"]["forearm_tilt_deg"]:.0f}° off plumb',
                'detail_zh': '小臂略脱离地面垂线，可微调握距或触胸点让肘落在杠铃正下方',
                'detail_en': 'Forearms tilted out of plumb at chest; align elbows directly under bar',
                'frame': worst_t['ref_frame'], 'rep_number': worst_t['rep_number'],
            })
        else:
            signals.append({
                'key': 'forearm', 'tone': 'good',
                'label_zh': '触胸小臂', 'label_en': 'Forearm stack',
                'value_zh': f'偏垂仅 {avg_t:.0f}°（垂直）',
                'value_en': f'{avg_t:.0f}° (vertical)',
                'detail_zh': '小臂垂直支撑，推起力矩传递高效',
                'detail_en': 'Stacked vertical forearms at the chest for clean force transfer',
                'frame': worst_t['ref_frame'], 'rep_number': worst_t['rep_number'],
            })

    if valid_e:
        avg_e = sum(r['metrics']['bottom_elbow_deg'] for r in valid_e) / len(valid_e)
        shallow_hit = False
        base_e = valid_e[0]['metrics']['bottom_elbow_deg']
        last_e = valid_e[-1]['metrics']['bottom_elbow_deg']
        if len(valid_e) >= 2:
            base_rows = valid_e[:max(3, len(valid_e) // 2)] if len(valid_e) >= 4 else [valid_e[0]]
            base_e = float(median(r['metrics']['bottom_elbow_deg'] for r in base_rows))
            base_bys = [bar_bottom_ys[r['rep_number']] for r in base_rows if r['rep_number'] in bar_bottom_ys]
            last_by = bar_bottom_ys.get(valid_e[-1]['rep_number'])
            if base_bys and last_by is not None and ctx.mpp_v > 0:
                bar_confirm = (float(median(base_bys)) - last_by) * ctx.mpp_v * 100.0 >= 2.0
            else:
                bar_confirm = False
            shallow_hit = (last_e - base_e >= 10.0) and bar_confirm

        if shallow_hit:
            reasons.append('shallow_touch')
            jump_f = jump_f or valid_e[-1]['ref_frame']
            jump_r = jump_r or valid_e[-1]['rep_number']
            signals.append({
                'key': 'elbow', 'tone': 'warm',
                'label_zh': '触胸深度', 'label_en': 'Touch depth',
                'value_zh': f'末次肘角 +{last_e - base_e:.0f}°（略浅）',
                'value_en': f'Last elbow +{last_e - base_e:.0f}° (higher)',
                'detail_zh': f'底部肘角由 {base_e:.0f}° 变为 {last_e:.0f}°，末次落杠稍浅',
                'detail_en': f'Bottom elbow angle widened {base_e:.0f}° to {last_e:.0f}° on last rep',
                'frame': valid_e[-1]['ref_frame'], 'rep_number': valid_e[-1]['rep_number'],
            })
        elif len(valid_e) == 1:
            signals.append({
                'key': 'elbow', 'tone': 'cool',
                'label_zh': '底部肘角', 'label_en': 'Bottom elbow',
                'value_zh': f'{avg_e:.0f}°',
                'value_en': f'{avg_e:.0f}°',
                'detail_zh': '仅 1 次有效观测，录满 2 次及以上可评估触胸深度稳定性',
                'detail_en': 'Single valid rep; record 2+ reps to track touch depth consistency',
                'frame': valid_e[0]['ref_frame'], 'rep_number': valid_e[0]['rep_number'],
            })
        else:
            signals.append({
                'key': 'elbow', 'tone': 'good',
                'label_zh': '底部肘角', 'label_en': 'Bottom elbow',
                'value_zh': f'均 {avg_e:.0f}°',
                'value_en': f'Avg {avg_e:.0f}°',
                'detail_zh': '全程触胸深度稳定一致',
                'detail_en': 'Consistent touch depth across reps',
                'frame': valid_e[-1]['ref_frame'], 'rep_number': valid_e[-1]['rep_number'],
            })

    if len(valid_o) >= 2:
        vals = [raw_touch_dx[r['rep_number']] for r in valid_o]
        spread = max(vals) - min(vals)
        ok_sp = spread <= 4.0
        if not ok_sp:
            reasons.append('touch_spread')
        signals.append({
            'key': 'touch', 'tone': 'good' if ok_sp else 'warm',
            'label_zh': '落点一致', 'label_en': 'Touch spot',
            'value_zh': f'落点波动 {spread:.1f} cm',
            'value_en': f'{spread:.1f} cm spread',
            'detail_zh': '每次触胸落点集中' if ok_sp else '不同次数触胸高低点相差偏大，注意固定落杠位置',
            'detail_en': 'Consistent chest touch point' if ok_sp else 'Touch point drifted across reps; lock in a consistent spot',
            'frame': valid_o[-1]['ref_frame'], 'rep_number': valid_o[-1]['rep_number'],
        })
    elif len(valid_o) == 1:
        v = valid_o[0]['metrics']['touch_to_shoulder_cm']
        signals.append({
            'key': 'touch', 'tone': 'cool',
            'label_zh': '落点参考', 'label_en': 'Touch offset',
            'value_zh': f'肩脚侧 {v:+.1f} cm' if valid_o[0]['touch_signed'] else f'距肩 {v:.1f} cm',
            'value_en': f'{v:+.1f} cm vs shoulder' if valid_o[0]['touch_signed'] else f'{v:.1f} cm from shoulder',
            'detail_zh': '录满 2 次及以上可评估落点集中度',
            'detail_en': 'Record 2+ reps to track touch consistency',
            'frame': valid_o[0]['ref_frame'], 'rep_number': valid_o[0]['rep_number'],
        })

    late_comp = _is_late_comp(rows, reasons, ('shallow_touch', 'touch_spread'))
    if reasons:
        takeaway = {
            'tone': 'warm', 'compensation': True, 'late_compensation': late_comp,
            'compensation_reasons': reasons,
            'jump_frame': jump_f or (rows[-1]['ref_frame'] if rows else None),
            'jump_rep': jump_r or (rows[-1]['rep_number'] if rows else None),
            'title_zh': '卧推小臂略斜或末次落点有变化',
            'title_en': 'Forearm alignment or touch consistency shifted',
            'detail_zh': '注意触胸瞬间保持肘在腕正下方，且每下固定同一个胸口落点',
            'detail_en': 'Keep forearms stacked vertically under the bar at a repeatable chest spot',
        }
    else:
        has_touch_multi = len(valid_o) >= 2
        if valid_t and has_touch_multi:
            title_zh, title_en = '小臂垂直支撑稳，触胸落点一致', 'Stacked forearms and consistent chest touch'
            detail_zh, detail_en = '底部小臂近垂直且全组落点集中，发力传导扎实', 'Vertical forearms at the chest with repeatable touch spot'
        elif valid_t:
            title_zh, title_en = '卧推小臂垂直，支撑扎实', 'Stacked vertical forearm at chest'
            detail_zh, detail_en = '底部小臂近垂直支撑，发力传导扎实', 'Vertical forearm under the bar at touch'
        elif len(valid_e) >= 2:
            title_zh, title_en = '触胸深度控制稳定', 'Consistent touch depth across reps'
            detail_zh, detail_en = '各次底部肘角接近，落杠深度一致', 'Bottom elbow angle stayed steady across reps'
        else:
            title_zh, title_en = '已完成底部肘角参考', 'Bottom elbow reference recorded'
            detail_zh, detail_en = '仅获取单次有效观测，录满多次后可评估一致性', 'Single valid observation; record multiple reps to assess consistency'
        takeaway = {
            'tone': 'good' if (valid_t or len(valid_e) >= 2) else 'cool',
            'compensation': False, 'late_compensation': False, 'compensation_reasons': [],
            'jump_frame': rows[-1]['ref_frame'] if rows else None,
            'jump_rep': rows[-1]['rep_number'] if rows else None,
            'title_zh': title_zh, 'title_en': title_en,
            'detail_zh': detail_zh, 'detail_en': detail_en,
        }
    return {'columns': columns, 'signals': signals, 'repetitions': rows, 'takeaway': takeaway}


def _elbow_past_back(sh, hip, el) -> bool:
    """True when elbow crosses to the dorsal (upper/back) side of the shoulder-hip line."""
    ux, uy = sh[0] - hip[0], sh[1] - hip[1]
    nx, ny = -uy, ux
    if ny > 0:  # Choose the upward-facing normal of the torso axis.
        nx, ny = -nx, -ny
    return ((el[0] - hip[0]) * nx + (el[1] - hip[1]) * ny) > 0


def _analyze_row(ctx: _Ctx) -> dict:
    columns = [
        {'key': 'torso_swing_deg', 'zh': '起身甩背', 'en': 'Torso swing', 'unit': '°', 'signed': False},
        {'key': 'start_torso_deg', 'zh': '起手俯身', 'en': 'Torso angle', 'unit': '°', 'signed': False},
        {'key': 'rom_cm', 'zh': '拉起行程', 'en': 'Pull ROM', 'unit': 'cm', 'signed': False},
    ]
    rows = []
    prev_end = -1
    for rep in ctx.concs:
        start_f = ctx.nearest(
            rep['start_frame'],
            max(prev_end + 1, int(round(rep['start_frame'] - 0.18 * ctx.fps))),
            min(int(rep['end_frame']), int(round(rep['start_frame'] + 0.12 * ctx.fps))),
            ('sh', 'hip'),
        )
        peak_f = ctx.nearest(
            rep['end_frame'],
            max(rep['start_frame'], int(round(rep['end_frame'] - 0.12 * ctx.fps))),
            int(round(rep['end_frame'] + 0.15 * ctx.fps)),
            ('sh', 'hip', 'el'),
        )
        conc_frames = ctx.window(rep['start_frame'], rep['end_frame'], ('sh', 'hip'))

        start_torso = _torso_angle(ctx.poses[start_f]['sh'], ctx.poses[start_f]['hip'], ctx.h) if start_f is not None else None
        swing_deg = None
        swing_f = None
        if len(conc_frames) >= 2:
            seq = []
            for f in conc_frames:
                ang = _torso_angle(ctx.poses[f]['sh'], ctx.poses[f]['hip'], ctx.h)
                if ang is not None:
                    seq.append((f, ang))
            if len(seq) >= 2:
                # Peak upward torso rise (drawdown from bent-over peak to upright min) within pull.
                max_bent = seq[0][1]
                best_drop = (0.0, seq[0][0])
                for f, ang in seq[1:]:
                    if ang > max_bent:
                        max_bent = ang
                    drop = max_bent - ang
                    if drop > best_drop[0]:
                        best_drop = (drop, f)
                swing_deg, swing_f = best_drop

        elbow_past = None
        if peak_f is not None:
            pp = ctx.poses[peak_f]
            elbow_past = _elbow_past_back(pp['sh'], pp['hip'], pp['el'])

        rom_cm = abs(float(rep['range_of_motion'])) * 100.0 if _finite(rep.get('range_of_motion')) else None
        flags = []
        if swing_deg is not None and swing_deg >= 15.0:
            flags.append('torso_swing')

        ref_f = swing_f if (swing_deg is not None and swing_deg >= 15.0 and swing_f is not None) else (peak_f or start_f or rep['start_frame'])
        rows.append({
            'rep_number': rep['rep_number'],
            'ref_frame': ref_f,
            'metrics': {
                'torso_swing_deg': _r1(swing_deg),
                'start_torso_deg': _r1(start_torso),
                'rom_cm': _r1(rom_cm),
            },
            'elbow_past_torso': elbow_past,
            'peak_frame': peak_f,
            'flags': flags,
        })
        prev_end = rep['end_frame']

    valid_sw = [r for r in rows if r['metrics']['torso_swing_deg'] is not None]
    valid_st = [r for r in rows if r['metrics']['start_torso_deg'] is not None]
    valid_rom = [r for r in rows if r['metrics']['rom_cm'] is not None]
    if not valid_sw and not valid_st:
        return {'status': 'limited', 'columns': columns, 'signals': [], 'repetitions': rows, 'takeaway': None}

    signals = []
    reasons = []
    jump_f = None
    jump_r = None

    if valid_sw:
        worst_sw = max(valid_sw, key=lambda r: r['metrics']['torso_swing_deg'])
        sw = worst_sw['metrics']['torso_swing_deg']
        if sw >= 15.0:
            reasons.append('torso_swing')
            jump_f = worst_sw['ref_frame']
            jump_r = worst_sw['rep_number']
            signals.append({
                'key': 'swing', 'tone': 'warn',
                'label_zh': '躯干锁定', 'label_en': 'Torso lock',
                'value_zh': f'第 {worst_sw["rep_number"]} 次甩背 +{sw:.0f}°',
                'value_en': f'Rep {worst_sw["rep_number"]} swung +{sw:.0f}°',
                'detail_zh': '拉起过程中仰起躯干借力，减少了上背孤立刺激',
                'detail_en': 'Torso rose sharply mid-pull using hip momentum',
                'frame': worst_sw['ref_frame'], 'rep_number': worst_sw['rep_number'],
            })
        elif sw >= 8.0:
            signals.append({
                'key': 'swing', 'tone': 'cool',
                'label_zh': '躯干锁定', 'label_en': 'Torso lock',
                'value_zh': f'微仰 {sw:.0f}°（可控）',
                'value_en': f'{sw:.0f}° mild rise',
                'detail_zh': '大重量下允许轻微带动，仍处于可控范围',
                'detail_en': 'Slight torso rise on pull; still controlled',
                'frame': worst_sw['ref_frame'], 'rep_number': worst_sw['rep_number'],
            })
        else:
            signals.append({
                'key': 'swing', 'tone': 'good',
                'label_zh': '躯干锁定', 'label_en': 'Torso lock',
                'value_zh': f'波动 ≤ {sw:.0f}°（极稳）',
                'value_en': f'≤ {sw:.0f}° (locked)',
                'detail_zh': '俯身角几乎纹丝不动，纯背阔发力拉起',
                'detail_en': 'Back angle stayed locked with zero body English',
                'frame': worst_sw['ref_frame'], 'rep_number': worst_sw['rep_number'],
            })

    if valid_st:
        avg_st = sum(r['metrics']['start_torso_deg'] for r in valid_st) / len(valid_st)
        if len(valid_st) >= 2 and valid_st[0]['metrics']['start_torso_deg'] - valid_st[-1]['metrics']['start_torso_deg'] >= 10.0:
            reasons.append('posture_drift')
            jump_f = jump_f or valid_st[-1]['ref_frame']
            jump_r = jump_r or valid_st[-1]['rep_number']
            s0, s1 = valid_st[0]['metrics']['start_torso_deg'], valid_st[-1]['metrics']['start_torso_deg']
            signals.append({
                'key': 'posture', 'tone': 'warm',
                'label_zh': '越划越直', 'label_en': 'Torso drift',
                'value_zh': f'俯身 {s0:.0f}° → {s1:.0f}°',
                'value_en': f'Lean {s0:.0f}° → {s1:.0f}°',
                'detail_zh': '组内后程躯干越抬越高，角度变直削弱了水平拉张力',
                'detail_en': 'Torso stood progressively more upright across the set',
                'frame': valid_st[-1]['ref_frame'], 'rep_number': valid_st[-1]['rep_number'],
            })
        else:
            signals.append({
                'key': 'posture', 'tone': 'good',
                'label_zh': '俯身角度', 'label_en': 'Torso lean',
                'value_zh': f'均俯身 {avg_st:.0f}°',
                'value_en': f'Avg {avg_st:.0f}° lean',
                'detail_zh': '全组起手俯身角度保持一致',
                'detail_en': 'Consistent hip hinge posture from first to last rep',
                'frame': valid_st[0]['ref_frame'], 'rep_number': valid_st[0]['rep_number'],
            })

    if valid_rom:
        past_list = [r for r in rows if r['elbow_past_torso'] is not None]
        past_cnt = sum(1 for r in past_list if r['elbow_past_torso'])
        short_rom = (len(valid_rom) >= 2 and valid_rom[0]['metrics']['rom_cm'] - valid_rom[-1]['metrics']['rom_cm'] >= 6.0)
        if short_rom:
            reasons.append('short_rom')
            jump_f = jump_f or valid_rom[-1]['ref_frame']
            jump_r = jump_r or valid_rom[-1]['rep_number']
        top_ok = (not short_rom) and (not past_list or past_cnt * 2 >= len(past_list))
        signals.append({
            'key': 'rom', 'tone': 'good' if top_ok else 'warm',
            'label_zh': '顶峰收缩', 'label_en': 'Top finish',
            'value_zh': (f'{past_cnt}/{len(past_list)} 肘过背线' if past_list else f'均拉 {sum(r["metrics"]["rom_cm"] for r in valid_rom)/len(valid_rom):.0f} cm') + (' · 末次略短' if short_rom else ''),
            'value_en': (f'{past_cnt}/{len(past_list)} past torso' if past_list else f'Avg {sum(r["metrics"]["rom_cm"] for r in valid_rom)/len(valid_rom):.0f} cm') + (' · shorter late' if short_rom else ''),
            'detail_zh': '顶峰大臂拉过躯干面，上背挤压充分' if top_ok else ('后程拉幅或肘后伸略收缩，注意防代偿缩短行程' if short_rom else '部分次数大臂未拉过躯干背线，注意顶峰加紧肩胛'),
            'detail_en': 'Elbows drove cleanly past torso plane' if top_ok else ('Pull travel shortened late in the set' if short_rom else 'Elbows finished shy of the torso line; squeeze shoulder blades at top'),
            'frame': rows[-1]['peak_frame'] or rows[-1]['ref_frame'], 'rep_number': rows[-1]['rep_number'],
        })

    late_comp = _is_late_comp(rows, reasons, ('posture_drift', 'short_rom'))
    if reasons:
        takeaway = {
            'tone': 'warn' if 'torso_swing' in reasons else 'warm',
            'compensation': True, 'late_compensation': late_comp, 'compensation_reasons': reasons,
            'jump_frame': jump_f, 'jump_rep': jump_r,
            'title_zh': '划船出现仰背借力或越划站得越直' if ('torso_swing' in reasons or 'posture_drift' in reasons) else '划船后程拉起行程缩短',
            'title_en': 'Torso swung or stood upright across reps' if ('torso_swing' in reasons or 'posture_drift' in reasons) else 'Pull range shortened late in set',
            'detail_zh': '保持臀后推的俯身位不动，避免靠竖脊肌惯性甩起杠铃',
            'detail_en': 'Keep hips hinged and torso fixed rather than heaving the bar up',
        }
    else:
        single_rep = len(rows) == 1
        takeaway = {
            'tone': 'good', 'compensation': False, 'late_compensation': False, 'compensation_reasons': [],
            'jump_frame': rows[-1]['ref_frame'] if rows else None,
            'jump_rep': rows[-1]['rep_number'] if rows else None,
            'title_zh': '单次划船俯身锁得稳，拉起到位' if single_rep else '划船俯身锁得稳，顶峰行程一致',
            'title_en': 'Locked torso and full pull travel' if single_rep else 'Torso stayed locked with full pull travel',
            'detail_zh': '未见明显甩背借力，背部主导发力',
            'detail_en': 'Minimal torso swing; clean upper-back drive',
        }
    return {'columns': columns, 'signals': signals, 'repetitions': rows, 'takeaway': takeaway}


def analyze_mechanics(item_or_exercise, payload_or_pose, pose_result: dict | None = None) -> dict:
    """Compute exercise-specific barbell + pose mechanics without mutating pose_result."""
    if pose_result is None:
        item = item_or_exercise or {}
        pose = payload_or_pose or {}
        payload = item.get('payload') or {}
        exercise = item.get('exercise_icon') or (item.get('metadata') or {}).get('exercise') or 'other'
    else:
        pose = pose_result or {}
        if isinstance(item_or_exercise, dict):
            exercise = (item_or_exercise.get('exercise_icon')
                        or (item_or_exercise.get('metadata') or {}).get('exercise')
                        or 'other')
            payload = item_or_exercise.get('payload') or payload_or_pose or {}
        else:
            exercise = str(item_or_exercise or 'other')
            payload = payload_or_pose or {}

    base = {
        'version': 1,
        'exercise': exercise,
        'status': 'fallback',
        'side': pose.get('side'),
        'facing': None,
        'midfoot_x_norm': None,
        'midfoot_source': None,
        'columns': [],
        'signals': [],
        'repetitions': [],
        'takeaway': None,
    }
    if exercise not in SUPPORTED_EXERCISES:
        return base
    if (pose.get('options') or {}).get('view') == 'other':
        return {**base, 'status': 'view_unsuitable'}

    seed = payload.get('seed') or {}
    analysis = payload.get('analysis') or {}
    w = float(seed.get('width') or pose.get('width') or 0)
    h = float(seed.get('height') or pose.get('height') or 0)
    mpp_h = float(analysis.get('meters_per_pixel_h') or 0)
    mpp_v = float(analysis.get('meters_per_pixel_v') or 0)
    if w <= 0 or h <= 0 or mpp_h <= 0 or mpp_v <= 0:
        return {**base, 'status': 'limited'}

    raw_frames = pose.get('frames') or []
    non_error = [f for f in raw_frames if f.get('reason') not in IGNORE_REASONS and any(f.get('points') or ())]
    front_cnt = sum(1 for f in non_error if _front_view(f['points'], w, h))
    if non_error and front_cnt / len(non_error) > 0.7:
        return {**base, 'status': 'view_unsuitable'}
    usable = [f for f in non_error if not _front_view(f['points'], w, h)]
    concs = [r for r in (analysis.get('repetitions') or []) if r.get('kind') == 'concentric']
    if len(usable) < 2 or not concs:
        return {**base, 'status': 'limited'}

    ctx = _Ctx(exercise, payload, pose, usable)
    dispatch = {
        'squat': _analyze_squat,
        'deadlift': _analyze_deadlift,
        'bench': _analyze_bench,
        'row': _analyze_row,
    }
    body = dispatch[exercise](ctx)
    return {
        **base,
        'side': ctx.side,
        'facing': ctx.facing,
        'midfoot_x_norm': round(ctx.midfoot_x / w, 6) if ctx.midfoot_x is not None else None,
        'midfoot_source': ctx.midfoot_source,
        'status': 'ready',
        **body,
    }
