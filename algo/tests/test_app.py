"""App contracts: durable jobs, nonblocking HTTP and original frame mapping."""
import json
import sys
import threading
import time
import urllib.request
import urllib.error
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import serve
from app_store import Store


def request(base, path, method='GET', body=None, headers=None):
    req=urllib.request.Request(base+path, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req,timeout=20) as response:
            return response.status, response.headers, response.read()
    except urllib.error.HTTPError as response:
        return response.code,response.headers,response.read()


def test_store_survives_restart_and_marks_interrupted(tmp_path):
    store=Store(tmp_path)
    store.create('a'*12, {'title':'中文深蹲'}, {}, tmp_path/'video.mp4')
    store.update('a'*12,status='done',payload={'analysis':{'rep_count':5}})
    store.create('b'*12,{}, {},tmp_path/'pending.mp4')
    restarted=Store(tmp_path)
    assert restarted.get('a'*12)['payload']['analysis']['rep_count']==5
    assert restarted.get('a'*12)['metadata']['title']=='中文深蹲'
    assert restarted.get('b'*12)['status']=='error'
    assert '重启' in restarted.get('b'*12)['error']


def test_async_http_persistence_playback_edit_and_delete(tmp_path, monkeypatch):
    entered=threading.Event();release=threading.Event()
    def analyze(path,diameter,order,tracker,progress=None,confirmed_seed=None):
        entered.set()
        assert release.wait(10)
        return {'elapsed_s':.1,'seed':{'frame':0},'analysis':{'rep_count':2,'repetitions':[
            {'rep_number':1,'kind':'concentric','start_frame':1,'end_frame':10,'duration_ms':300,
             'range_of_motion':.5,'average_velocity':.7,'peak_velocity':1.2}]}}
    monkeypatch.setattr(serve,'analyze_file',analyze)
    srv=serve.create_server(port=0,data_dir=tmp_path)
    thread=threading.Thread(target=srv.serve_forever,daemon=True);thread.start()
    base=f'http://127.0.0.1:{srv.server_port}'
    try:
        status,_,body=request(base,'/api/jobs?title=sample&name=test.mp4&seed_box=0,0,20,20&seed_time=0','POST',b'0123456789')
        assert status==202
        rid=json.loads(body)['id']
        assert entered.wait(5)
        start=time.monotonic()
        assert request(base,'/api/health')[0]==200
        assert time.monotonic()-start<1
        assert json.loads(request(base,'/api/sets')[2])['sets'][0]['status']=='running'
        # An in-flight job cannot be deleted while the worker owns its file.
        assert request(base,'/api/sets/'+rid,'DELETE')[0]==409
        release.set();srv.application.jobs.join()
        result=json.loads(request(base,'/api/result/'+rid)[2])
        assert result['status']=='done' and result['analysis']['rep_count']==2
        assert result['has_video']
        assert json.loads(request(base,'/api/sets')[2])['sets'][0]['summary']['rep_count']==2
        status,headers,body=request(base,'/api/media/'+rid,headers={'Range':'bytes=2-5'})
        assert status==206 and body==b'2345' and headers['Content-Range']=='bytes 2-5/10'
        assert request(base,'/api/media/'+rid,headers={'Range':'bytes=-3'})[2]==b'789'
        assert request(base,'/api/media/'+rid,headers={'Range':'bytes=50-'})[0]==416
        status,_,body=request(base,'/api/sets/'+rid,'PATCH',json.dumps({'title':'新的标题','weight_kg':80,'notes':'动作稳定'}).encode(),{'Content-Type':'application/json'})
        assert status==200 and json.loads(body)['metadata']['weight_kg']==80
        assert b'concentric' in request(base,'/api/export/'+rid+'?format=csv')[2]
        assert json.loads(request(base,'/api/export/'+rid+'?format=json')[2])['metadata']['notes']=='动作稳定'
        assert request(base,'/api/jobs?order=wrong','POST',b'x')[0]==400
        assert request(base,'/api/jobs','POST',b'x',{'Origin':'https://example.com'})[0]==403
        assert request(base,'/api/sets/'+rid,'DELETE')[0]==200
        assert request(base,'/api/result/'+rid)[0]==404
        assert not list(srv.application.store.media.glob(rid+'*'))
    finally:
        release.set();srv.shutdown();srv.server_close();thread.join(3);srv.application.close()


def test_velocity_and_frame_indices_preserve_gaps():
    from openvbt_algo.analysis import FrameSample,analyze
    from openvbt_algo.exact import velocity_series
    indices=[0,1,2,10,11,12]
    ys=[100.,99.,98.,80.,79.,78.]
    track=[FrameSample(i,i/30,(120-y)*.002,0,1,200,y) for i,y in zip(indices,ys)]
    result=analyze(track,30,mpp_h=.002,mpp_v=.002)
    assert result.frame_indices==indices
    assert result.velocities==velocity_series(ys[:3],.002,30)+velocity_series(ys[3:],.002,30)
    assert result.velocities[2] is None
    assert result.frame_gaps==[(3,9)]
