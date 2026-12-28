"""Rep references must remain source-bound, explicit and separate from VBT."""
import copy
import json
from pathlib import Path
import sys
import threading
import urllib.error
import urllib.request

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from movement_review import review_model, validate_note
from app_store import Store


def item():
    phases=[]
    for i, start in enumerate((20, 80, 140)):
        phases.extend([dict(kind='eccentric',rep_number=i+1,start_frame=start-15,end_frame=start-2),
                       dict(kind='concentric',rep_number=i+1,start_frame=start,end_frame=start+20,
                            average_velocity=.5-i*.05,range_of_motion=.7-i*.01,
                            duration_ms=666,peak_velocity=.8,peak_velocity_frame=start+10)])
    analysis=dict(fps=30,repetitions=phases,frame_indices=[],velocities=[],bar_path=[],
                  rep_count=3,complete_rep_count=3,velocity_loss=20,plate_diameter_m=.45,
                  tracking_quality=dict(coverage=1,failed_frames=[]))
    return dict(id='a'*12,status='done',metadata=dict(exercise='squat'),payload=dict(
        seed=dict(frames=200,width=100,height=200,frame=0),analysis=analysis,
        plate_confirmation=dict(target_confirmed=True,diameter_confirmed=True,diameter_m=.45)))


def note(source, starts=None):
    m=review_model(source, starts)
    return dict(source_revision=m['source_revision'],starts=[p['start_frame'] for p in m['pair']],
                frames=[p['start_frame']-1 for p in m['pair']],confirmed=[True,True],
                stage='bottom',intent='changed')


def test_first_last_use_time_order_and_do_not_assert_depth_or_fatigue():
    r=item();before=copy.deepcopy(r);r['payload']['analysis']['repetitions'].reverse()
    m=review_model(r)
    assert [p['rep_number'] for p in m['pair']]==[1,3]
    assert m['frames']==[20,140] and m['confirmed']==[False,False]
    assert m['stage']=='ascent_start' and not m['automatic_technique_judgment']
    assert m['deltas']['speed_m_s']==pytest.approx(-.1)
    assert m['deltas']['rom_m']==pytest.approx(-.02)
    assert m['metric_quality']=='ready'
    assert r['payload']['analysis']['velocity_loss']==before['payload']['analysis']['velocity_loss']


def test_single_rep_and_invalid_timeline_do_not_invent_a_pair():
    r=item();r['payload']['analysis']['repetitions']=r['payload']['analysis']['repetitions'][:2]
    assert review_model(r)['status']=='need_reps'
    r['payload']['analysis']['fps']=0
    assert review_model(r)['status']=='invalid_timeline'


def test_unknown_quality_stays_limited_even_with_good_metrics():
    r=item();r['payload'].pop('plate_confirmation')
    m=review_model(r)
    assert m['metric_quality']=='limited' and 'unconfirmed_plate' in m['limitations']
    assert m['deltas']  # raw numbers remain reviewable, not a technique conclusion


@pytest.mark.parametrize('starts',[[20,20],[20,999],[True,140],[],[140],['20',140]])
def test_bad_or_same_rep_selection_rejected(starts):
    with pytest.raises(ValueError):review_model(item(),starts)


@pytest.mark.parametrize('patch',[
    dict(frames=[True,139]),dict(frames=[80,139]),dict(confirmed=[1,True]),
    dict(confirmed=[True]),dict(stage='pelvis_diagnosis'),dict(intent='fatigue'),
    dict(source_revision='stale')])
def test_marks_cannot_cross_reps_or_change_meaning(patch):
    r=item();value=note(r);value.update(patch)
    with pytest.raises(ValueError):validate_note(r,value)


@pytest.mark.parametrize('starts', [None, '20,140', [], [20]])
def test_save_requires_explicit_pair(starts):
    r=item();value=note(r)
    if starts is None:value.pop('starts')
    else:value['starts']=starts
    with pytest.raises(ValueError):validate_note(r,value)


def test_manual_marks_persist_without_mutating_results_and_stale_marks_expire(tmp_path):
    r=item();store=Store(tmp_path);video=store.media/'x.mp4';video.write_bytes(b'video')
    store.create(r['id'],r['metadata'],{},video);store.update(r['id'],status='done',payload=r['payload'])
    before=store.get(r['id'])['payload'];value=validate_note(r,note(r))
    store.save_movement_review(r['id'],value)
    store=Store(tmp_path)
    saved=store.movement_review(r['id'],[20,140]);m=review_model(store.get(r['id']),[20,140],saved)
    assert m['saved'] and m['frames']==[19,139] and m['intent']=='changed'
    assert store.get(r['id'])['payload']==before
    changed=copy.deepcopy(r);changed['payload']['analysis']['fps']=60
    assert not review_model(changed,[20,140],saved)['saved']
    store.remove_video(r['id']);assert store.movement_review(r['id'],[20,140])
    store.delete(r['id']);assert store.movement_review(r['id'],[20,140]) is None


def test_http_reference_contract_and_missing_video(tmp_path):
    import serve
    srv=serve.create_server(port=0,data_dir=tmp_path/'data')
    worker=threading.Thread(target=srv.serve_forever,daemon=True);worker.start()
    r=item();store=srv.application.store;video=store.media/'x.mp4';video.write_bytes(b'video')
    store.create(r['id'],r['metadata'],{},video);store.update(r['id'],status='done',payload=r['payload'])
    base=f'http://127.0.0.1:{srv.server_port}/api/movement-review/{r["id"]}'
    def request(url,data=None):
        req=urllib.request.Request(url,data=None if data is None else json.dumps(data).encode(),
                                   headers={'Content-Type':'application/json'})
        try:
            with urllib.request.urlopen(req) as response:return response.status,json.load(response)
        except urllib.error.HTTPError as response:return response.code,json.load(response)
    try:
        assert request(base)[1]['review']['frames']==[20,140]
        assert request(base+'?a=20')[0]==400
        assert request(base+'?a=20&b=20')[0]==400
        malformed=note(r);malformed.pop('starts')
        assert request(base,malformed)[0]==400
        assert request(base,note(r))[0]==200
        assert request(base)[1]['review']['saved']
        assert request(base+'?a=140&b=20')[1]['review']['frames']==[140,20]
        store.remove_video(r['id'])
        assert request(base)[1]['review']['saved']
        assert request(base,note(r))[0]==400
        store.delete(r['id']);assert request(base)[0]==404
    finally:
        srv.shutdown();srv.server_close();srv.application.close();worker.join(5)
