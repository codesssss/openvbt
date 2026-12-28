"""Coaching and deletion preserve measurement records; clips keep timing/audio."""
import copy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from app_features import set_insights
from training_features import coach_features,history_comparison,training_report,highlight_window
from media_export import export_phases,render_video
from serve import validate_metadata,create_server,public_record
from test_app import request


def item(rid='a'*12,speeds=(.5,.4),created='2026-11-16T08:00:00+00:00'):
    m=validate_metadata(dict(exercise='squat',title='工作组',weight_kg=80,goal='strength',rir=2,
        planned_reps=len(speeds),target_rir_min=1,target_rir_max=3,concentric_intent='fast',
        progression_rule='increase',increment_kg=2.5,rest_seconds=180))
    phases=[]
    for i,v in enumerate(speeds):
        start=20+i*40
        for kind,begin,end,velocity,rom in [('eccentric',start-15,start-2,-.4,-.6),('concentric',start,start+18,v,.6)]:
            phases.append(dict(kind=kind,start_frame=begin,end_frame=end,rep_number=i+1,
                               average_velocity=velocity,range_of_motion=rom,
                               peak_velocity=velocity*1.5,peak_velocity_frame=begin+3,duration_ms=int((end-begin)/30*1000)))
    frames=len(speeds)*40+20
    a=dict(fps=30,frame_indices=list(range(frames)),bar_path=[[.4,.5]]*frames,velocities=[.4]*frames,
           meters_per_pixel_h=.005,meters_per_pixel_v=.005,repetitions=phases,rep_count=len(speeds),
           complete_rep_count=len(speeds),mean_velocity=sum(speeds)/len(speeds),peak_velocity=max(speeds)*1.5,
           velocity_loss=(speeds[0]-speeds[-1])/speeds[0]*100 if len(speeds)>1 else None,
           plate_diameter_m=.45,calibration_source='detected_reference_box',
           tracking_quality={'coverage':1,'failed_frames':[]},frame_gaps=[])
    p=dict(analysis=a,seed=dict(width=160,height=160,frames=frames,frame=0,box=[10,10,100,100]),
           plate_confirmation=dict(target_confirmed=True,diameter_confirmed=True,diameter_m=.45))
    return dict(id=rid,status='done',created_at=created,updated_at=created,metadata=m,payload=p,
                options={},video=None,poster=None,error=None,progress=1,stage='done')


def features(r):return coach_features(r['metadata'],r['payload']['analysis'],set_insights(r['metadata'],r['payload']['analysis'],r['payload']))


def test_rir_is_independent_of_rpe_and_plan_is_optional():
    m=validate_metadata(dict(rpe=10))
    assert m['rir'] is None and m['goal'] is None
    r=item();r['metadata']=m
    assert features(r)['next_set']['status']=='limited'
    r=item();r['metadata']['rir']=None
    assert features(r)['next_set']['reasons']==['rir']
    r['metadata']['rir']=0
    assert features(r)['next_set']['action']=='reduce_reps'
    r['metadata']['rir']=4
    assert features(r)['next_set']['weight_kg']==82.5


@pytest.mark.parametrize('change',[
    {'rir':True},{'rir':-1},{'rir':5},{'rir':2.5},{'planned_reps':0},
    {'planned_reps':'NaN'},{'rest_seconds':29},{'rest_seconds':901},
    {'goal':'random'},{'concentric_intent':'random'},{'target_rir_min':3,'target_rir_max':1},
    {'target_rir_min':1},{'increment_kg':0},{'increment_kg':float('inf')},
    {'increment_kg':True},{'progression_rule':'increase'},
])
def test_bad_plan_metadata_rejected(change):
    with pytest.raises((ValueError,TypeError)):validate_metadata(change)


def test_next_plan_uses_user_rule_not_speed_and_handles_single_rep_boundary():
    r=item();before=copy.deepcopy(r)
    f=features(r)
    assert f['next_set']['action']=='maintain' and f['next_set']['reps']==2
    assert r==before
    r['metadata'].update(rir=4,progression_rule='hold')
    assert features(r)['next_set']['weight_kg']==80
    r['metadata']['progression_rule']='increase'
    assert features(r)['next_set']['weight_kg']==82.5
    slow=item(speeds=(.8,.1));slow['metadata'].update(rir=2)
    assert features(slow)['next_set']['action']=='maintain'
    slow['metadata']['planned_reps']=3
    assert features(slow)['next_set']['action']=='review'
    single=item(speeds=(.5,));single['metadata']['rir']=0
    assert features(single)['next_set']['action']=='review'
    r['payload']['analysis']['tracking_quality']['failed_frames']=[35]
    f=features(r)
    assert f['status']=='limited' and f['next_set']['status']=='limited' and f['highlights']==[]


def test_speed_bases_are_separate_and_highlights_follow_time():
    r=item(speeds=(.4,.6,.3));r['payload']['analysis']['repetitions'].reverse()
    f=public_record(r,True)['review']
    assert f['insights']['speed']['loss_pct']==pytest.approx(25)
    assert f['insights']['speed']['fastest_last_loss_pct']==pytest.approx(50)
    assert {h['kind']:h['rep_number'] for h in f['coach']['highlights']}==dict(fastest=2,slowest=3,first=1,last=3)
    assert f['coach']['pattern']=='finishing_slower'
    assert highlight_window(r)==(35,89)
    assert {p['rep_number'] for p in export_phases(r,'highlight')}=={2}


def test_comparable_history_filters_conditions_and_survives_missing_prior():
    current=item('f'*12,speeds=(.6,.5));older=item('a'*12,speeds=(.5,.4),created='2026-11-15T08:00:00+00:00')
    facts=set_insights(current['metadata'],current['payload']['analysis'],current['payload'])
    result=history_comparison(current,[older],facts)
    assert result['status']=='ready' and result['is_record']
    assert result['delta_m_s']==pytest.approx(.1)
    assert result['mean_travel_m']==pytest.approx(.6)
    for key,value in [('weight_kg',81),('exercise','deadlift'),('variation','paused'),('concentric_intent','controlled')]:
        other=copy.deepcopy(older);other['metadata'][key]=value
        assert history_comparison(current,[other],facts)['status']=='first'
    one=item(speeds=(.5,))
    assert history_comparison(current,[one],facts)['status']=='first'
    invalid=copy.deepcopy(older);invalid['payload']['plate_confirmation'].clear()
    assert history_comparison(current,[invalid],facts)['status']=='first'
    assert history_comparison(current,[],facts)['status']=='first'


def test_daily_report_local_date_missing_load_and_quality_gate():
    r=item(created='2026-11-15T23:30:00+00:00')
    second=item('b'*12);second['metadata']['weight_kg']=100
    second['payload']['analysis']['tracking_quality']['failed_frames']=[1]
    third=item('c'*12);third['metadata']['weight_kg']=None
    result=training_report([r,second,third],'2026-11-16',480)
    assert (result['set_count'],result['rep_count'],result['verified_sets'],result['review_sets'])==(3,4,2,1)
    assert result['recorded_volume_kg']==160 and result['missing_weight_sets']==1
    assert result['fastest']['record_id']==r['id']
    assert training_report([r],'2026-11-16',0)['set_count']==0
    with pytest.raises(ValueError):training_report([r],'bad',0)
    with pytest.raises(ValueError):training_report([r],'2026-11-16',1000)


@pytest.fixture
def service(tmp_path):
    server=create_server(port=0,data_dir=tmp_path/'db');thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    yield server,f'http://127.0.0.1:{server.server_port}'
    server.shutdown();server.server_close();thread.join(3);server.application.close()


def add(store,r):
    video=store.media/(r['id']+'.mp4');video.write_bytes(b'video')
    poster=store.media/(r['id']+'.jpg');poster.write_bytes(b'poster')
    store.create(r['id'],r['metadata'],{},video)
    store.update(r['id'],status='done',payload=r['payload'],poster=str(poster))
    with store.connect() as db:db.execute('UPDATE records SET created_at=? WHERE id=?',(r['created_at'],r['id']))


def call(base,path,value,method='POST'):return request(base,path,method,json.dumps(value).encode(),{'Content-Type':'application/json'})

def test_report_api_queries_local_date_boundaries(service):
    srv,base=service;store=srv.application.store
    for rid,stamp in [('a','2026-11-15T15:59:59.999999+00:00'),
                      ('b','2026-11-15T16:00:00+00:00'),
                      ('c','2026-11-16T15:59:59.999999+00:00'),
                      ('d','2026-11-16T16:00:00+00:00')]:
        add(store,item(rid*12,created=stamp))
    code,_,body=request(base,'/api/training-report?day=2026-11-16&offset=480')
    assert code==200
    report=json.loads(body)
    assert [row['id'] for row in report['records']]==['b'*12,'c'*12]
    assert report['rep_count']==4

def test_records_revision_tracks_updates_and_quality_reclassification(service):
    srv,base=service;store=srv.application.store;r=item()
    def snapshot(suffix=''):
        return json.loads(request(base,'/api/sets'+suffix)[2])
    empty=snapshot()
    add(store,r)
    first=snapshot('?revision='+str(empty['revision']))
    assert first['revision']>empty['revision']
    assert first['sets'][0]['summary']['fastest_rep_speed_m_s']==.5
    assert first['sets'][0]['summary']['quality']=='ready'
    assert snapshot('?revision='+str(first['revision']))==dict(ok=True,revision=first['revision'],unchanged=True)
    store.edit(r['id'],{**r['metadata'],'exercise':'other'})
    changed=snapshot('?revision='+str(first['revision']))
    assert changed['sets'][0]['summary']['quality']=='review'
    assert changed['sets'][0]['summary']['fastest_rep_speed_m_s'] is None
    store.delete(r['id'])
    assert snapshot('?revision='+str(changed['revision']))['sets']==[]

def test_adopt_plan_persists_and_deleted_source_clears_draft(service):
    srv,base=service;store=srv.application.store;r=item();r['metadata']['rir']=4;add(store,r)
    code,_,body=call(base,'/api/sets/'+r['id']+'/next-plan',{})
    assert code==200
    draft=json.loads(body)['draft']
    assert draft['metadata']['weight_kg']==82.5 and 'rir' not in draft['metadata']
    assert json.loads(request(base,'/api/next-plan')[2])['draft']==draft
    call(base,'/api/next-plan/clear',dict(source_id='b'*12))
    assert store.draft() is not None
    assert request(base,'/api/sets/'+r['id'],'DELETE')[0]==200
    assert json.loads(request(base,'/api/next-plan')[2])['draft'] is None


def test_bulk_preflights_busy_and_missing_before_deleting_anything(service):
    srv,base=service;store=srv.application.store
    a,b=item(),item('b'*12);add(store,a);add(store,b)
    srv.application.exports.tasks[b['id']+'-highlight']=dict(status='running',progress=.5)
    assert call(base,'/api/sets/delete',dict(ids=[a['id'],b['id']],mode='record'))[0]==409
    assert store.get(a['id']) and Path(store.get(a['id'])['video']).exists()
    srv.application.exports.tasks.clear()
    assert call(base,'/api/sets/delete',dict(ids=[a['id'],'c'*12],mode='record'))[0]==409
    assert store.get(a['id'])
    assert call(base,'/api/sets/delete',dict(ids=[a['id'],b['id'],a['id']],mode='record'))[0]==200
    assert store.get(a['id']) is None and store.get(b['id']) is None
    assert not list(store.media.iterdir())


def test_video_only_keeps_analysis_but_clears_media_poster_exports_and_playback(service):
    srv,base=service;store=srv.application.store;r=item();add(store,r)
    before=store.get(r['id'])['payload']
    for scope in ('all','cycle','highlight'):(srv.application.exports.directory/(r['id']+'-'+scope+'.mp4')).write_bytes(b'export')
    assert request(base,'/api/sets/'+r['id']+'/video','DELETE')[0]==200
    after=json.loads(request(base,'/api/result/'+r['id'])[2])
    assert after['analysis']==before['analysis'] and after['metadata']==r['metadata']
    assert not after['has_video'] and after['poster_url'] is None
    assert request(base,'/api/media/'+r['id'])[0]==404
    assert request(base,'/api/video-export/'+r['id']+'?scope=highlight','POST')[0]==400
    assert not list(store.media.iterdir()) and not list(srv.application.exports.directory.glob('*.mp4'))
    report=json.loads(request(base,'/api/training-report?day=2026-11-16&offset=480')[2])
    assert report['set_count']==1 and report['rep_count']==2


def test_delete_does_not_unlink_external_source_and_history_recomputes(service,tmp_path):
    srv,base=service;store=srv.application.store
    a=item(created='2026-11-15T08:00:00+00:00');b=item('b'*12,speeds=(.6,.5));add(store,a);add(store,b)
    assert json.loads(request(base,'/api/result/'+b['id'])[2])['review']['history']['status']=='ready'
    external=tmp_path/'external.mp4';external.write_bytes(b'keep')
    store.update(a['id'],video=str(external))
    assert request(base,'/api/sets/'+a['id'],'DELETE')[0]==200
    assert external.read_bytes()==b'keep'
    assert json.loads(request(base,'/api/result/'+b['id'])[2])['review']['history']['status']=='first'


@pytest.mark.skipif(not shutil.which('ffmpeg'),reason='ffmpeg optional')
def test_highlight_is_trimmed_and_keeps_matching_audio(tmp_path):
    r=item(speeds=(.4,.6,.3));video=tmp_path/'source.mp4';r['video']=str(video)
    subprocess.run(['ffmpeg','-loglevel','error','-y','-f','lavfi','-i','color=c=black:s=160x160:r=30:d=5',
        '-f','lavfi','-i','sine=frequency=200:sample_rate=44100:duration=1',
        '-f','lavfi','-i','sine=frequency=900:sample_rate=44100:duration=4',
        '-filter_complex','[1:a][2:a]concat=n=2:v=0:a=1[a]','-map','0:v','-map','[a]',
        '-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac',str(video)],check=True)
    output=tmp_path/'highlight.mp4';render_video(r,output,'highlight')
    streams=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-of','json',str(output)]))['streams']
    vs=next(x for x in streams if x['codec_type']=='video');audio=next(x for x in streams if x['codec_type']=='audio')
    start,stop=highlight_window(r)
    assert int(vs['nb_frames'])==stop-start
    assert float(vs['duration'])==pytest.approx((stop-start)/30,abs=.04)
    assert float(audio['duration'])<=float(vs['duration'])+.05
    import numpy as np
    samples=np.frombuffer(subprocess.check_output(['ffmpeg','-loglevel','error','-i',str(output),'-t','0.5','-f','f32le','-ac','1','-ar','44100','-']),np.float32)
    peak=np.fft.rfftfreq(len(samples),1/44100)[np.argmax(np.abs(np.fft.rfft(samples)))]
    assert peak==pytest.approx(900,abs=5)
