"""Conclusions must follow measured evidence and degrade on unreliable input."""
import copy
import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from app_features import set_insights, review_features
from serve import public_record


def sample(speeds=(.5, .3, .4), travel=(.7, .6, .72)):
    phases = [dict(kind='concentric', rep_number=i+1, start_frame=10+i*40,
                   end_frame=30+i*40, average_velocity=v, range_of_motion=travel[i])
              for i, v in enumerate(speeds)]
    a = dict(repetitions=phases, rep_count=len(phases), complete_rep_count=len(phases),
             fps=30, plate_diameter_m=.45, calibration_source='detected_reference_box',
             tracking_quality={'coverage':1., 'failed_frames':[]}, frame_gaps=[],
             velocity_loss=(speeds[0]-speeds[-1])/speeds[0]*100 if len(speeds)>=2 else None)
    context = dict(plate_confirmation=dict(target_confirmed=True, diameter_confirmed=True, diameter_m=.45))
    return {'exercise':'squat'}, a, context


def test_facts_follow_time_order_keep_slowest_separate_and_do_not_mutate():
    m,a,c = sample()
    a['repetitions'].reverse()
    before=copy.deepcopy((m,a,c))
    f=set_insights(m,a,c)
    assert (m,a,c)==before
    assert f['status']=='ready' and f['rep_count']==3
    assert f['speed']['loss_pct']==pytest.approx(20)
    assert f['speed']['last']['rep_number']==3
    assert f['speed']['slowest']['rep_number']==2
    assert f['speed']['slowest']['start_frame']==50
    assert f['travel']['shortest']['rep_number']==2
    assert f['travel']['span_m']==pytest.approx(.12)


@pytest.mark.parametrize('speeds,expected', [((.4,.5),-25), ((.4,.4),0), ((.5,.4),20)])
def test_improving_equal_and_declining_speed(speeds,expected):
    m,a,c=sample(speeds)
    f=set_insights(m,a,c)
    assert f['status']=='ready'
    assert f['speed']['loss_pct']==pytest.approx(expected)


def test_single_rep_has_no_group_change_or_velocity_loss():
    m,a,c=sample((.5,))
    f=review_features(m,a,c)['insights']
    assert f['status']=='single' and f['rep_count']==1
    assert f['speed']['loss_pct'] is None
    assert f['travel']['span_m']==0


@pytest.mark.parametrize('change,reason', [
    (lambda m,a,c: c.clear(),'unconfirmed_plate'),
    (lambda m,a,c: c['plate_confirmation'].update(target_confirmed=False),'unconfirmed_plate'),
    (lambda m,a,c: c['plate_confirmation'].update(diameter_confirmed='true'),'unconfirmed_plate'),
    (lambda m,a,c: c['plate_confirmation'].update(diameter_m=.25),'unconfirmed_plate'),
    (lambda m,a,c: a.update(tracking_quality={}), 'unknown_tracking_quality'),
    (lambda m,a,c: a['tracking_quality'].update(coverage=.97), 'low_coverage'),
    (lambda m,a,c: a['tracking_quality'].update(coverage=True), 'unknown_tracking_quality'),
    (lambda m,a,c: a['tracking_quality'].update(failed_frames=[35]), 'tracking_gaps'),
    (lambda m,a,c: a.update(frame_gaps=[(31,38)]), 'tracking_gaps'),
    (lambda m,a,c: a.update(calibration_source='estimated_clipped_seed_box'), 'estimated_calibration'),
    (lambda m,a,c: a.update(calibration_details={'image_source':'desktop_approximate_thumbnail'}), 'estimated_calibration'),
    (lambda m,a,c: a.update(complete_rep_count=2), 'incomplete_reps'),
    (lambda m,a,c: a.update(velocity_loss=None), 'comparison_unavailable'),
    (lambda m,a,c: a.update(velocity_loss=45), 'inconsistent_metrics'),
    (lambda m,a,c: a['repetitions'][0].update(average_velocity=0), 'invalid_metrics'),
    (lambda m,a,c: a['repetitions'][1].update(range_of_motion=math.nan), 'invalid_metrics'),
    (lambda m,a,c: m.update(exercise='bench'), 'unvalidated_exercise'),
])
def test_unreliable_records_never_produce_adjustment_comparisons(change,reason):
    m,a,c=sample();change(m,a,c)
    f=set_insights(m,a,c)
    assert f['status']=='limited' and reason in f['limitations']
    assert f['speed'] is None or f['speed']['loss_pct'] is None


def test_no_reps_does_not_turn_into_successful_zero_loss():
    m,a,c=sample();a.update(repetitions=[],rep_count=0,complete_rep_count=0,velocity_loss=None)
    f=set_insights(m,a,c)
    assert f['status']=='limited' and 'no_reps' in f['limitations']
    assert f['speed'] is None and f['travel'] is None


def test_result_api_supplies_confirmation_and_exports_structured_evidence():
    m,a,c=sample()
    item=dict(id='a'*12,created_at='',updated_at='',status='done',progress=1,stage='',
              metadata=m,error=None,video=None,poster=None,payload=dict(c,analysis=a))
    result=public_record(item,True)
    assert result['review']['insights']['status']=='ready'
    assert result['analysis']==a
    assert 'review' not in public_record(item)
    # Weight and RPE are optional context, not prerequisites for measured facts.
    assert 'weight_kg' not in m and 'rpe' not in m
