"""Derived review tools; these do not change the validated motion algorithm."""
from __future__ import annotations
import math

RM_SOURCE = 'https://doi.org/10.1080/07303084.1993.10606684'


def estimate_1rm(metadata, analysis):
    """Brzycki's published rounded coefficients, for 1–10 reps to fatigue.

    We deliberately require explicit confirmation, rather than interpreting RPE
    or a bar velocity as proof that a set was performed to fatigue.
    """
    result = dict(method='Brzycki 1993', source=RM_SOURCE, value_kg=None,
                  formula='100 × weight_kg / (102.78 − 2.78 × reps)')
    weight = metadata.get('weight_kg')
    reps = metadata.get('rm_reps') or analysis.get('rep_count', 0)
    if not metadata.get('to_failure'):
        return dict(result, reason='confirm_failure')
    if not isinstance(weight, (int, float)) or not math.isfinite(weight) or weight <= 0:
        return dict(result, reason='weight_required')
    if not isinstance(reps, (int, float)) or not math.isfinite(reps) or reps != int(reps) or not 1 <= reps <= 10:
        return dict(result, reason='reps_1_to_10')
    return dict(result, reason=None, reps=int(reps), value_kg=100*weight/(102.78-2.78*reps))


def set_insights(metadata, analysis, context=None):
    """Measured set facts, with conservative gates for customer-facing advice.

    No physiology, technique score, or load prescription is inferred. The UI
    compares these facts with the user's local reminder preference. A missing
    quality/confirmation record is not evidence of a reliable measurement.
    """
    context = context or {}
    finite = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
    phases = sorted((p for p in analysis.get('repetitions', [])
                     if p.get('kind') == 'concentric'), key=lambda p: p['start_frame'])
    limitations = []
    quality = analysis.get('tracking_quality') or {}
    coverage = quality.get('coverage')
    confirmation = context.get('plate_confirmation') or {}
    diameter = confirmation.get('diameter_m')
    measured_diameter = analysis.get('plate_diameter_m')
    if not (confirmation.get('target_confirmed') is True
            and confirmation.get('diameter_confirmed') is True
            and finite(diameter) and diameter > 0
            and finite(measured_diameter)
            and math.isclose(diameter, measured_diameter, rel_tol=1e-9)):
        limitations.append('unconfirmed_plate')
    if not finite(coverage) or not 0 <= coverage <= 1:
        limitations.append('unknown_tracking_quality')
    elif coverage < .98:
        limitations.append('low_coverage')
    if (quality.get('failed_frames') or analysis.get('frame_gaps')
            or quality.get('velocity_loss_unavailable_reason') == 'tracking_gaps'):
        limitations.append('tracking_gaps')
    if (analysis.get('calibration_source') == 'estimated_clipped_seed_box'
            or str((analysis.get('calibration_details') or {}).get('image_source', '')).startswith('desktop_approximate')):
        limitations.append('estimated_calibration')
    if metadata.get('exercise') not in ('squat', 'deadlift'):
        limitations.append('unvalidated_exercise')
    if analysis.get('incomplete_rep_numbers') or analysis.get('complete_rep_count', len(phases)) < len(phases):
        limitations.append('incomplete_reps')
    if not phases:
        limitations.append('no_reps')
    valid = bool(phases) and all(
        finite(p.get('average_velocity')) and p['average_velocity'] > 0
        and finite(p.get('range_of_motion')) and p['range_of_motion'] > 0
        for p in phases)
    if phases and not valid:
        limitations.append('invalid_metrics')
    if len(phases) >= 2 and not finite(analysis.get('velocity_loss')):
        limitations.append('comparison_unavailable')

    speed = travel = None
    if valid:
        def rep(p):
            return dict(rep_number=p['rep_number'], start_frame=p['start_frame'],
                        speed_m_s=p['average_velocity'], rom_m=p['range_of_motion'])
        speed = dict(first=rep(phases[0]), last=rep(phases[-1]),
                     fastest=rep(max(phases, key=lambda p:p['average_velocity'])),
                     slowest=rep(min(phases, key=lambda p:p['average_velocity'])),
                     loss_pct=None, fastest_last_loss_pct=None)
        shortest = min(phases, key=lambda p:p['range_of_motion'])
        longest = max(phases, key=lambda p:p['range_of_motion'])
        travel = dict(shortest=rep(shortest), longest=rep(longest),
                      span_m=longest['range_of_motion']-shortest['range_of_motion'])
        if len(phases) >= 2:
            computed = (phases[0]['average_velocity']-phases[-1]['average_velocity']) / phases[0]['average_velocity']*100
            if finite(analysis.get('velocity_loss')) and not math.isclose(
                    computed, analysis['velocity_loss'], rel_tol=1e-9, abs_tol=1e-7):
                limitations.append('inconsistent_metrics')
            if not limitations:
                speed['loss_pct'] = analysis['velocity_loss']
                speed['fastest_last_loss_pct'] = (1 - speed['last']['speed_m_s'] / speed['fastest']['speed_m_s']) * 100
    return dict(version=1, status='limited' if limitations else ('single' if len(phases)==1 else 'ready'),
                rep_count=len(phases), limitations=limitations, speed=speed, travel=travel)


def review_features(metadata, analysis, context=None):
    frames = analysis.get('frame_indices', [])
    speeds = analysis.get('velocities', [])
    path = analysis.get('bar_path', [])
    phases = sorted(analysis.get('repetitions', []), key=lambda p:p['start_frame'])
    fps = analysis.get('fps') or 30
    # Only pauses between two recognised phases. No setup, missing tracks,
    # partial-clip rests, or deliberately slow motion inside a phase.
    pauses = []
    for left, right in zip(phases, phases[1:]):
        run = []
        def commit():
            if not run or (run[-1][0]-run[0][0])/fps < .2: return
            ys = [p[1] for p in run]
            if max(ys)-min(ys) > .015: return
            pauses.append(dict(start_frame=run[0][0], end_frame=run[-1][0],
                duration_ms=int((run[-1][0]-run[0][0])/fps*1000),
                position='bottom' if left['kind']=='eccentric' and right['kind']=='concentric' else 'top',
                rep_number=right['rep_number']))
        for i, f in enumerate(frames):
            if not left['end_frame'] <= f <= right['start_frame']: continue
            v = speeds[i] if i<len(speeds) else None
            y = path[i][1] if i<len(path) else None
            valid = v is not None and y is not None and math.isfinite(v) and math.isfinite(y) and abs(v)<=.05
            if run and (not valid or f!=run[-1][0]+1):
                commit(); run=[]
            if valid: run.append((f,y))
        commit()
    keys = []
    for phase in phases:
        if phase['kind']!='concentric': continue
        for kind, f in [('bottom',phase['start_frame']), ('peak',phase.get('peak_velocity_frame',phase['start_frame'])), ('top',phase['end_frame'])]:
            keys.append(dict(kind=kind, frame=f, rep_number=phase['rep_number']))
    return dict(estimate_1rm=estimate_1rm(metadata,analysis), pauses=pauses,
        insights=set_insights(metadata,analysis,context),
        pause_total_ms=sum(p['duration_ms'] for p in pauses), keyframes=keys,
        pause_definition=dict(max_speed_m_s=.05,min_duration_ms=200,max_vertical_travel_m=.015,
                              scope='between_recognised_phases'))
