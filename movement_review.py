"""Source-linked rep review. Observations never alter VBT or diagnose technique.

References start at the detected concentric boundary, not a verified squat bottom.
Manual frame choices and intentions are stored separately from analysis results.
"""
from __future__ import annotations

import hashlib
import json
import math

from app_features import set_insights

VERSION = 1
INTENTS = ('unknown', 'same', 'changed')
STAGES = ('ascent_start', 'bottom', 'manual')


def finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _frame(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def review_model(item, starts=None, saved=None):
    payload = item.get('payload') or {}
    analysis = payload.get('analysis') or {}
    seed = payload.get('seed') or {}
    fps, count = analysis.get('fps'), seed.get('frames')
    phases = sorted((p for p in analysis.get('repetitions', []) if p.get('kind') == 'concentric'),
                    key=lambda p: p.get('start_frame', -1))
    valid_timeline = (finite(fps) and fps > 0 and _frame(count) and count > 1
                      and all(_frame(p.get('start_frame')) and _frame(p.get('end_frame'))
                              and p['start_frame'] < p['end_frame'] < count for p in phases)
                      and all(a['end_frame'] < b['start_frame'] for a, b in zip(phases, phases[1:])))
    fingerprint = hashlib.sha256(json.dumps(dict(seed=seed, fps=fps, phases=phases),
                                             sort_keys=True, allow_nan=False).encode()).hexdigest()[:24]
    facts = set_insights(item.get('metadata') or {}, analysis, payload)
    model = dict(version=VERSION, source_revision=fingerprint, status='ready', repetitions=[],
                 pair=[], frames=[], confirmed=[False, False], stage='ascent_start', intent='unknown',
                 saved=False, metric_quality=facts['status'], limitations=facts['limitations'],
                 automatic_technique_judgment=False, deltas=None)
    if not valid_timeline or len(phases) < 2:
        return dict(model, status='need_reps' if valid_timeline else 'invalid_timeline')
    for i, p in enumerate(phases):
        previous = phases[i-1]['end_frame'] + 1 if i else 0
        # Include the immediately preceding descent, if any; avoid setup footage.
        descents = [e for e in analysis.get('repetitions', []) if e.get('kind') == 'eccentric'
                    and _frame(e.get('start_frame')) and _frame(e.get('end_frame'))
                    and previous <= e['start_frame'] <= e['end_frame'] <= p['start_frame']]
        lower = max(previous, p['start_frame'] - round(fps * .75))
        if descents:
            lower = max(previous, max(descents, key=lambda e: e['end_frame'])['start_frame'])
        model['repetitions'].append(dict(rep_number=p.get('rep_number', i+1),
            start_frame=p['start_frame'], end_frame=p['end_frame'], min_frame=lower,
            max_frame=p['end_frame'], average_velocity=p.get('average_velocity'),
            range_of_motion=p.get('range_of_motion'), duration_ms=p.get('duration_ms')))
    by_start = {p['start_frame']: p for p in model['repetitions']}
    selected = starts if starts is not None else [phases[0]['start_frame'], phases[-1]['start_frame']]
    if (not isinstance(selected, list) or len(selected) != 2 or any(not _frame(f) for f in selected)
            or selected[0] == selected[1] or any(f not in by_start for f in selected)):
        raise ValueError('请选择同组内两次不同的向心动作')
    model['pair'] = [by_start[f] for f in selected]
    model['frames'] = selected[:]
    if saved and saved.get('source_revision') == fingerprint:
        try:
            _validate_choices(model, saved)
        except ValueError:
            pass  # Old or incompatible choices do not become new evidence.
        else:
            for key in ('frames', 'confirmed', 'stage', 'intent'):
                model[key] = saved[key]
            model['saved'] = True
    left, right = model['pair']
    if all(finite(p.get(k)) and p[k] > 0 for p in model['pair']
           for k in ('average_velocity', 'range_of_motion')):
        model['deltas'] = dict(speed_m_s=right['average_velocity']-left['average_velocity'],
                              speed_pct=(right['average_velocity']/left['average_velocity']-1)*100,
                              rom_m=right['range_of_motion']-left['range_of_motion'])
    return model


def _validate_choices(model, value):
    frames = value.get('frames')
    if (not isinstance(frames, list) or len(frames) != 2
            or any(not _frame(f) or not p['min_frame'] <= f <= p['max_frame']
                   for f, p in zip(frames, model['pair']))):
        raise ValueError('参考帧须位于各自动作的回看范围内')
    if (not isinstance(value.get('confirmed'), list) or len(value['confirmed']) != 2
            or any(type(c) is not bool for c in value['confirmed'])):
        raise ValueError('请分别确认两侧参考位置')
    if value.get('stage') not in STAGES or value.get('intent') not in INTENTS:
        raise ValueError('回看阶段或动作意图无效')


def validate_note(item, value):
    if not isinstance(value, dict):
        raise ValueError('对比记录格式无效')
    if not isinstance(value.get('starts'), list) or len(value['starts']) != 2:
        raise ValueError('请选择同组内两次不同的向心动作')
    model = review_model(item, value['starts'])
    if model['status'] != 'ready':
        raise ValueError('本组需要至少两次有效向心动作')
    if value.get('source_revision') != model['source_revision']:
        raise ValueError('分析结果已改变，请重新打开并确认位置')
    _validate_choices(model, value)
    return {key: value[key] for key in ('source_revision', 'starts', 'frames', 'confirmed', 'stage', 'intent')}
