"""Explicit, frame-local human annotations. Never overwrite model or VBT output."""
from __future__ import annotations
import copy
import hashlib
import json
import math

EDITABLE = (11, 12, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32)
SIDES = ('left', 'right')


def revision(result):
    return hashlib.sha256(json.dumps(result, sort_keys=True, allow_nan=False,
                                    separators=(',', ':')).encode()).hexdigest()[:32]


def check_frame(result, frame):
    if (type(frame) is not int or not 0 <= frame < result.get('video_frames', 0)):
        raise ValueError('校正帧超出视频范围')


def base_sample(result, frame):
    check_frame(result, frame)
    sample = min(result.get('frames', []), key=lambda f: abs(f['frame']-frame), default=None)
    if sample and abs(sample['frame']-frame) <= max(0, result.get('step', 1)/2):
        return sample
    return dict(frame=None, points=[None]*33, angles=None, reason='no_sample')


def validate(result, frame, value):
    check_frame(result, frame)
    if not isinstance(value, dict) or value.get('source_revision') != revision(result):
        raise ValueError('人体分析已改变，请重新打开校正页面')
    action = value.get('action')
    if action not in ('save', 'reject', 'reset'):
        raise ValueError('校正操作无效')
    clean = dict(source_revision=value['source_revision'], frame=frame, action=action)
    if action != 'save':
        return clean
    edits = value.get('edits')
    if not isinstance(edits, dict) or len(edits) > len(EDITABLE):
        raise ValueError('关键点校正格式无效')
    for key, point in edits.items():
        if key not in {str(i) for i in EDITABLE}:
            raise ValueError('不支持校正这个关键点')
        if point is not None and (not isinstance(point, list) or len(point) != 2
                or any(type(x) not in (int, float) or not math.isfinite(x) or not 0 <= x <= 1 for x in point)):
            raise ValueError('关键点必须位于原图内')
    confirmed = value.get('confirmed_sides')
    if (not isinstance(confirmed, list) or len(confirmed) > 2
            or any(s not in SIDES for s in confirmed) or len(set(confirmed)) != len(confirmed)):
        raise ValueError('请明确核对的身体侧')
    if not edits and not confirmed:
        raise ValueError('请调整关键点、核对本侧，或将本帧标为不可用')
    # No model confidence is invented for points supplied by the user.
    return dict(clean, edits=copy.deepcopy(edits), confirmed_sides=confirmed[:])


def apply(result, frame, note):
    from pose_analysis import angles, front_view, SIDES as CHAINS
    base = base_sample(result, frame)
    points = copy.deepcopy(base['points'])
    if note['action'] == 'reject':
        return dict(frame=frame, base_frame=base['frame'], points=[None]*33,
                    angles=None, angles_by_side={}, reason='manual_rejected',
                    source='manual', edits={}, confirmed_sides=[])
    for key, point in note['edits'].items():
        points[int(key)] = copy.deepcopy(point)
    by_side = {}
    # Confirmation is an annotation, not accuracy validation. Unchecked chains
    # cannot generate a new angle, including when editing a non-sampled frame.
    for side in note['confirmed_sides']:
        if all(points[i] is not None for i in CHAINS[side]):
            if result.get('options', {}).get('view', 'side') == 'side' and not front_view(points, result['width'], result['height']):
                by_side[side] = angles(points, result['width'], result['height'], side)
    a = by_side.get(result['side'])
    return dict(frame=frame, base_frame=base['frame'], points=points, angles=a,
                angles_by_side=by_side, reason='manual_confirmed' if a else 'manual_unconfirmed',
                source='manual', edits=copy.deepcopy(note['edits']),
                confirmed_sides=note['confirmed_sides'][:])


def attach(result, saved):
    out = dict(result, source_revision=revision(result), manual_corrections={})
    for entry in saved:
        frame, value = entry['frame'], entry['value']
        try:
            note = validate(result, frame, value)
            if note['action'] == 'reset':
                continue
            out['manual_corrections'][str(frame)] = apply(result, frame, note)
        except (ValueError, TypeError):
            continue  # Reanalysis makes previous annotations stale, never new evidence.
    return out


def editor(result, frame, saved=None):
    base = base_sample(result, frame)
    out = dict(source_revision=revision(result), frame=frame, base_frame=base['frame'],
               width=result['width'], height=result['height'], side=result['side'],
               view=result.get('options', {}).get('view', 'side'), connections=result['connections'],
               automatic_points=base['points'], automatic_angles=base.get('angles'),
               edits={}, confirmed_sides=[], rejected=False, saved=False)
    if saved:
        try:
            note = validate(result, frame, saved)
        except ValueError:
            pass
        else:
            out.update(edits=note.get('edits', {}), confirmed_sides=note.get('confirmed_sides', []),
                       rejected=note['action']=='reject', saved=True)
    out['effective'] = apply(result, frame, dict(action='reject' if out['rejected'] else 'save',
                                               edits=out['edits'], confirmed_sides=out['confirmed_sides']))
    return out
