"""User-facing contracts for review tools; core tracking math is untouched."""
import copy
import json
import shutil
import subprocess
import sys
import threading
from pathlib import Path
import numpy as np
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from app_features import estimate_1rm,review_features
from app_store import Store
from media_export import render_video
import serve
from test_app import request


def test_1rm_requires_explicit_failure_and_low_rep_count():
    analysis={'rep_count':5}
    assert estimate_1rm({'weight_kg':100,'rpe':10},analysis)['value_kg'] is None
    assert estimate_1rm({'weight_kg':100,'to_failure':True},analysis)['value_kg']==pytest.approx(112.51125112511251)
    assert estimate_1rm({'weight_kg':100,'to_failure':True,'rm_reps':1},analysis)['value_kg']==100
    assert estimate_1rm({'weight_kg':None,'to_failure':True},analysis)['value_kg'] is None
    assert estimate_1rm({'weight_kg':100,'to_failure':True},{'rep_count':11})['value_kg'] is None
    assert estimate_1rm({'weight_kg':100,'to_failure':True,'rm_reps':2.5},analysis)['value_kg'] is None


def pause_analysis():
    return {'fps':30,'frame_indices':list(range(91)), 'velocities':[0]*91,
        'bar_path':[[.2,.3]]*91, 'repetitions':[
          {'kind':'eccentric','start_frame':10,'end_frame':20,'rep_number':1},
          {'kind':'concentric','start_frame':40,'end_frame':60,'peak_velocity_frame':50,'rep_number':1}]}


def test_pause_excludes_setup_tail_and_does_not_bridge_gaps():
    a=pause_analysis();original=copy.deepcopy(a)
    result=review_features({},a)
    assert a==original
    assert result['pauses']==[dict(start_frame=20,end_frame=40,duration_ms=666,position='bottom',rep_number=1)]
    assert [k['frame'] for k in result['keyframes']]==[40,50,60]
    # Remove seven middle frames. Both remaining sides are shorter than 0.2s.
    keep=[i for i in range(91) if not 26<=i<=34]
    for key in ('frame_indices','velocities','bar_path'):a[key]=[a[key][i] for i in keep]
    assert review_features({},a)['pauses']==[]


def test_pause_requires_stillness_and_minimum_duration():
    a=pause_analysis()
    a['velocities']=[.1]*91
    assert review_features({},a)['pauses']==[]
    a=pause_analysis();a['bar_path'][25]=[.2,.32]
    assert review_features({},a)['pauses']==[]


def test_catalog_edit_persistence_and_in_use_protection(tmp_path):
    s=Store(tmp_path)
    c=s.save_catalog('exercise',{'name':'暂停深蹲','icon':'squat'})
    exercise=c['exercise'][-1]['id']
    c=s.save_catalog('tag',{'name':'工作组'})
    tag=c['tag'][-1]['id']
    assert Store(tmp_path).catalog()['tag'][0]['name']=='工作组'
    s.create('a'*12,{'exercise':exercise,'tags':[tag]}, {},tmp_path/'v.mp4')
    s.save_catalog('tag',{'name':'训练 A'},tag)
    assert s.get('a'*12)['metadata']['tags']==[tag]
    with pytest.raises(ValueError,match='已有训练'):s.delete_catalog('exercise',exercise)
    with pytest.raises(ValueError,match='已有训练'):s.delete_catalog('tag',tag)
    with pytest.raises(ValueError):s.save_catalog('tag',{'name':'训练 A'})
    s.delete('a'*12);s.delete_catalog('tag',tag);s.delete_catalog('exercise',exercise)
    assert len(s.catalog()['exercise'])==5


@pytest.fixture
def synthetic_item(tmp_path):
    import cv2
    video=tmp_path/'source.mp4'
    out=cv2.VideoWriter(str(video),cv2.VideoWriter_fourcc(*'mp4v'),30,(160,160))
    for i in range(60):out.write(np.zeros((160,160,3),np.uint8))
    out.release()
    phase=lambda k,start,end,n:dict(kind=k,start_frame=start,end_frame=end,rep_number=n,peak_velocity_frame=start+1)
    phases=[phase('concentric',0,19,1),phase('eccentric',20,39,1),phase('concentric',40,59,2)]
    pixels=[(30,130-i*2) if i<20 else (30,92+(i-20)*2) if i<40 else (110,130-(i-40)*2) for i in range(60)]
    a={'fps':30,'frame_indices':list(range(60)), 'bar_path':[[x*.01,(160-y)*.01] for x,y in pixels],
        'meters_per_pixel_h':.01,'meters_per_pixel_v':.01,'repetitions':phases,'velocities':[.5]*60,'rep_count':2}
    return dict(id='a'*12,video=str(video),payload={'analysis':a,'seed':{'width':160,'height':160,'frames':60}})


@pytest.mark.skipif(not shutil.which('ffmpeg'),reason='ffmpeg is optional')
def test_rendered_overlay_keeps_timing_audio_and_clears_previous_cycle(tmp_path,synthetic_item):
    import cv2
    item=synthetic_item;audio=tmp_path/'audio.mp4'
    subprocess.run(['ffmpeg','-loglevel','error','-y','-i',item['video'],'-f','lavfi','-i','sine=frequency=400:sample_rate=44100:duration=2',
        '-c:v','copy','-c:a','aac','-shortest',str(audio)],check=True)
    item['video']=str(audio);output=tmp_path/'overlay.mp4'
    render_video(item,output,'cycle')
    probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-of','json',str(output)]))
    streams=probe['streams'];v=next(s for s in streams if s['codec_type']=='video')
    assert int(v['nb_frames'])==60 and float(v['duration'])==pytest.approx(2,abs=.04)
    assert any(s['codec_type']=='audio' for s in streams)
    cap=cv2.VideoCapture(str(output))
    try:
        cap.set(cv2.CAP_PROP_POS_FRAMES,35);ok,both=cap.read();assert ok
        blue=both[110,30];orange=both[112,30] # Paths overlap geometrically; separately inspect selection before down pass.
        cap.set(cv2.CAP_PROP_POS_FRAMES,18);ok,up=cap.read();assert ok
        assert int(up[110,30,0])-int(up[110,30,2])>70
        cap.set(cv2.CAP_PROP_POS_FRAMES,35);ok,down=cap.read();assert ok
        assert int(down[110,30,2])-int(down[110,30,0])>100
        cap.set(cv2.CAP_PROP_POS_FRAMES,48);ok,new=cap.read();assert ok
        assert max(new[110,30])<30 # Previous cycle is gone.
        assert int(new[122,110,0])-int(new[122,110,2])>70
    finally:cap.release()


def test_review_http_keyframe_catalog_export_and_deletion_guard(tmp_path,synthetic_item,monkeypatch):
    import cv2
    entered=threading.Event();release=threading.Event()
    def fake_render(item,path,scope,progress):
        entered.set();assert release.wait(10);path.write_bytes(b'exported')
    monkeypatch.setattr('media_export.render_video',fake_render)
    srv=serve.create_server(port=0,data_dir=tmp_path/'db');thread=threading.Thread(target=srv.serve_forever,daemon=True);thread.start()
    base=f'http://127.0.0.1:{srv.server_port}';store=srv.application.store;rid=synthetic_item['id']
    try:
        video=store.media/(rid+'.mp4');shutil.copyfile(synthetic_item['video'],video)
        store.create(rid,{'title':'test'}, {},video);store.update(rid,status='done',payload=synthetic_item['payload'])
        assert json.loads(request(base,'/api/result/'+rid)[2])['review']['estimate_1rm']['value_kg'] is None
        status,_,data=request(base,f'/api/keyframe/{rid}/18.jpg');assert status==200
        frame=cv2.imdecode(np.frombuffer(data,np.uint8),cv2.IMREAD_COLOR);assert frame.shape==(160,160,3)
        assert request(base,f'/api/keyframe/{rid}/60.jpg')[0]==400
        status,_,data=request(base,'/api/catalog','POST',json.dumps({'kind':'tag','name':'工作组'}).encode());assert status==201
        cid=json.loads(data)['tag'][0]['id']
        assert request(base,'/api/catalog/tag/'+cid,'PATCH',json.dumps({'name':'工作组2'}).encode())[0]==200
        assert request(base,'/api/catalog/tag/'+cid,'DELETE')[0]==200
        assert request(base,f'/api/video-export/{rid}?scope=invalid','POST')[0]==400
        assert request(base,f'/api/video-export/{rid}','POST')[0]==202
        assert entered.wait(3)
        assert request(base,f'/api/sets/{rid}','DELETE')[0]==409
        assert request(base,f'/api/video-export/{rid}?download=1')[0]==409
        release.set();srv.application.exports.pool.shutdown(wait=True)
        status,headers,data=request(base,f'/api/video-export/{rid}?download=1')
        assert status==200 and data==b'exported' and 'attachment' in headers['Content-Disposition']
        assert request(base,f'/api/sets/{rid}','DELETE')[0]==200
        assert not list((tmp_path/'db/exports').glob('*.mp4'))
    finally:
        release.set();srv.shutdown();srv.server_close();thread.join(3);srv.application.close()


@pytest.mark.skipif(not shutil.which('ffmpeg'),reason='ffmpeg is optional')
def test_live_webm_is_normalized_before_analysis(tmp_path,synthetic_item,monkeypatch):
    import cv2
    live=tmp_path/'camera.webm'
    subprocess.run(['ffmpeg','-loglevel','error','-y','-i',synthetic_item['video'],'-c:v','libvpx',
                    '-live','1','-f','webm',str(live)],check=True)
    def analyze(path,diameter,order,tracker,progress=None,confirmed_seed=None):
        assert Path(path).suffix=='.mp4'
        cap=cv2.VideoCapture(str(path))
        try:
            assert cap.get(cv2.CAP_PROP_FRAME_COUNT)==60
            assert cap.get(cv2.CAP_PROP_FPS)==30
        finally:cap.release()
        return synthetic_item['payload']
    monkeypatch.setattr(serve,'analyze_file',analyze)
    srv=serve.create_server(port=0,data_dir=tmp_path/'db');thread=threading.Thread(target=srv.serve_forever,daemon=True);thread.start()
    base=f'http://127.0.0.1:{srv.server_port}'
    try:
        status,_,body=request(base,'/api/jobs?name=camera.webm','POST',live.read_bytes())
        assert status==202;rid=json.loads(body)['id'];srv.application.jobs.join()
        item=srv.application.store.get(rid)
        assert item['status']=='awaiting_confirmation',item['error']
        preview=item['payload']['seed_preview']
        confirmation=dict(revision=preview['revision'],box=[10,10,50,50],diameter_m=.45,
                          target_confirmed=True,diameter_confirmed=True)
        assert request(base,f'/api/jobs/{rid}/confirm','POST',json.dumps(confirmation).encode())[0]==202
        srv.application.jobs.join();item=srv.application.store.get(rid)
        assert item['status']=='done',item['error']
        assert Path(item['video']).suffix=='.mp4' and Path(item['video']).is_file()
        assert not (srv.application.store.media/(rid+'.webm')).exists()
    finally:srv.shutdown();srv.server_close();thread.join(3);srv.application.close()


def test_invalid_estimate_metadata_cannot_silently_enable_formula():
    for value in [{'to_failure':'true'}, {'rm_reps':11},{'rm_reps':2.5},{'weight_kg':float('nan')}]:
        with pytest.raises((ValueError,TypeError)):serve.validate_metadata(value)
