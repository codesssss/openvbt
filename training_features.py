"""Transparent coaching rules and comparisons, separate from motion measurement."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import math

GOALS = ('strength', 'power', 'hypertrophy', 'general')
INTENTS = ('unknown', 'fast', 'controlled')


def positive(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0


def plan_for_next(metadata, insights):
    """Apply the user's selected progression rule, never a velocity prescription."""
    base = dict(status='need_context', action=None, weight_kg=None, reps=None,
                reasons=[], source='user_plan_and_reported_rir')
    if insights['status'] == 'limited':
        return dict(base, status='limited', reasons=['measurement_review'])
    weight, reps, rir = (metadata.get(k) for k in ('weight_kg', 'planned_reps', 'rir'))
    lower, upper = (metadata.get(k) for k in ('target_rir_min', 'target_rir_max'))
    missing = [k for k, v in [('weight', weight if positive(weight) else None),
                            ('planned_reps', reps), ('rir', rir),
                            ('target_rir', lower if upper is not None else None)] if v is None]
    if missing:
        return dict(base, reasons=missing)
    actual = insights['rep_count']
    action, target, next_weight = 'maintain', reps, weight
    reasons = ['within_target']
    if actual < reps:
        action, reasons = 'review', ['reps_below_plan']
    elif rir < lower:
        if reps > 1:
            action, target, reasons = 'reduce_reps', reps - 1, ['rir_below_target']
        else:
            action, reasons = 'review', ['single_rep_below_target']
    elif rir > upper:
        increment = metadata.get('increment_kg')
        if metadata.get('progression_rule') == 'increase' and positive(increment):
            if weight + increment <= 1500:
                action, next_weight, reasons = 'increase', round(weight + increment, 6), ['selected_progression_rule']
            else:
                action, reasons = 'review', ['weight_limit']
        else:
            reasons = ['rir_above_target_hold_rule']
    return dict(base, status='ready', action=action, weight_kg=next_weight, reps=target,
                reasons=reasons, actual_reps=actual, reported_rir=rir,
                target_rir_min=lower, target_rir_max=upper,
                rest_seconds=metadata.get('rest_seconds'),
                metadata={**{k: metadata.get(k) for k in
                    ('exercise', 'variation', 'goal', 'concentric_intent', 'target_rir_min',
                     'target_rir_max', 'progression_rule', 'increment_kg', 'rest_seconds')},
                    'weight_kg': next_weight, 'planned_reps': target})


def coach_features(metadata, analysis, insights):
    reps = sorted((p for p in analysis.get('repetitions', []) if p.get('kind') == 'concentric'),
                  key=lambda p: p['start_frame'])
    speed = insights.get('speed')
    ready = insights['status'] != 'limited' and bool(speed)
    highlights = []
    if ready:
        for kind, p in [('fastest', speed['fastest']), ('slowest', speed['slowest']),
                        ('first', speed['first']), ('last', speed['last'])]:
            phase = next(x for x in reps if x['start_frame'] == p['start_frame'])
            highlights.append(dict(kind=kind, **p, end_frame=phase['end_frame']))
    pattern = 'review' if not ready else 'single'
    if ready and len(reps) >= 2:
        values = [p['average_velocity'] for p in reps]
        # A display heuristic, not a physiological classification or fatigue score.
        changes = [round(v, 2) for v in values]
        if min(changes) == max(changes): pattern = 'even'
        elif values[-1] > values[0]: pattern = 'finishing_faster'
        elif values.index(min(values)) not in (0, len(values)-1): pattern = 'middle_dip'
        else: pattern = 'finishing_slower'
    return dict(version=1, status='ready' if ready else 'limited', pattern=pattern,
                goal=metadata.get('goal'), reported_rir=metadata.get('rir'),
                concentric_intent=metadata.get('concentric_intent', 'unknown'),
                highlights=highlights, next_set=plan_for_next(metadata, insights),
                plan_completed=(len(reps) >= metadata['planned_reps'])
                    if ready and metadata.get('planned_reps') else None)


def history_comparison(item, prior_items, current_insights):
    from app_features import set_insights
    result = dict(status='unavailable', previous=None, delta_m_s=None, delta_pct=None,
                  is_record=False, compared_count=0, mean_velocity_m_s=None,
                  reason='measurement_review', conditions='same_exercise_variant_load_reps_intent')
    if current_insights['status'] == 'limited': return result
    meta, analysis = item['metadata'], item['payload']['analysis']
    if not positive(meta.get('weight_kg')): return dict(result, reason='weight_required')
    current_mean = analysis.get('mean_velocity')
    if not positive(current_mean): return dict(result, reason='invalid_mean')
    candidates = []
    for old in prior_items:
        om = old['metadata']
        if (om.get('exercise') != meta.get('exercise')
                or (om.get('variation') or '') != (meta.get('variation') or '')
                or not positive(om.get('weight_kg'))
                or not math.isclose(om['weight_kg'], meta['weight_kg'], abs_tol=1e-6, rel_tol=0)
                or om.get('concentric_intent', 'unknown') != meta.get('concentric_intent', 'unknown')):
            continue
        oa = (old.get('payload') or {}).get('analysis', {})
        if not positive(oa.get('mean_velocity')): continue
        facts = set_insights(om, oa, old['payload'])
        if facts['status'] == 'limited' or facts['rep_count'] != current_insights['rep_count']: continue
        candidates.append(old)
    result['mean_velocity_m_s'] = current_mean
    if not candidates: return dict(result, reason='no_comparable_history', status='first')
    candidates.sort(key=lambda x: (x['created_at'], x['id']), reverse=True)
    previous = candidates[0]
    previous_mean = previous['payload']['analysis']['mean_velocity']
    previous_travel = sum(p['range_of_motion'] for p in previous['payload']['analysis']['repetitions']
                          if p['kind'] == 'concentric') / current_insights['rep_count']
    current_travel = sum(p['range_of_motion'] for p in analysis['repetitions']
                         if p['kind'] == 'concentric') / current_insights['rep_count']
    return dict(result, status='ready', reason=None, compared_count=len(candidates),
                previous=dict(id=previous['id'], created_at=previous['created_at'],
                              mean_velocity_m_s=previous_mean, mean_travel_m=previous_travel),
                delta_m_s=current_mean-previous_mean, delta_pct=(current_mean/previous_mean-1)*100,
                mean_travel_m=current_travel,
                is_record=round(current_mean, 2) > max(round(x['payload']['analysis']['mean_velocity'], 2) for x in candidates))


def report_day_window(day, offset_minutes=0):
    chosen = date.fromisoformat(day)
    if not isinstance(offset_minutes, int) or not -840 <= offset_minutes <= 840:
        raise ValueError('时区无效')
    zone = timezone(timedelta(minutes=offset_minutes))
    start = datetime(chosen.year, chosen.month, chosen.day, tzinfo=zone)
    return start, start + timedelta(days=1)


def training_report(items, day, offset_minutes=0):
    """A local calendar-day report. It is not an inferred workout session."""
    from app_features import set_insights
    start, end = report_day_window(day, offset_minutes)
    done = []
    for item in items:
        if item['status'] != 'done': continue
        created = datetime.fromisoformat(item['created_at'])
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        if start <= created < end: done.append(item)
    done.sort(key=lambda x: (x['created_at'], x['id']))
    rows, best, total_reps, tonnage, missing_weight = [], None, 0, 0., 0
    for item in done:
        a, m = item['payload']['analysis'], item['metadata']
        facts = set_insights(m, a, item['payload'])
        valid = facts['status'] != 'limited'
        count = facts['rep_count']
        if valid:
            total_reps += count
            if positive(m.get('weight_kg')): tonnage += m['weight_kg'] * count
            else: missing_weight += 1
        speed = facts.get('speed')
        fastest = speed['fastest'] if speed and valid else None
        if fastest and (best is None or fastest['speed_m_s'] > best['speed_m_s']):
            best = dict(record_id=item['id'], exercise=m.get('exercise'), **fastest)
        rows.append(dict(id=item['id'], title=m.get('title'), exercise=m.get('exercise'),
                         weight_kg=m.get('weight_kg'), rep_count=count,
                         mean_velocity_m_s=a.get('mean_velocity') if valid else None,
                         quality='ready' if valid else 'review',
                         goal=m.get('goal'), rir=m.get('rir')))
    return dict(day=day, offset_minutes=offset_minutes, set_count=len(rows), rep_count=total_reps,
                verified_sets=sum(x['quality']=='ready' for x in rows),
                review_sets=sum(x['quality']=='review' for x in rows),
                recorded_volume_kg=tonnage, missing_weight_sets=missing_weight,
                fastest=best, records=rows,
                scope='local_calendar_day', rules_version=2)


def highlight_window(item):
    """One fastest complete rep, including its matched descent and short handles."""
    from app_features import set_insights
    a = item['payload']['analysis']
    facts = set_insights(item['metadata'], a, item['payload'])
    if facts['status'] == 'limited' or not facts.get('speed'):
        raise ValueError('请先核对本组数据，再生成精彩片段')
    fastest = facts['speed']['fastest']
    phases = [p for p in a['repetitions'] if p['rep_number'] == fastest['rep_number']]
    pad = max(1, round(float(a['fps']) * .35))
    return (max(0, min(p['start_frame'] for p in phases)-pad),
            min(item['payload']['seed']['frames'], max(p['end_frame'] for p in phases)+pad+1))
