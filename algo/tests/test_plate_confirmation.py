"""An automatic plate proposal must not start tracking before user approval."""
import json
import threading
from pathlib import Path
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import serve
from app_store import Store
from test_app import request


@pytest.fixture
def confirmation_app(tmp_path,monkeypatch):
    calls=[]
    def prepare(path,tracker,poster,frame=None):
        frame=40 if frame is None and tracker!='reference' else (frame or 0)
        if tracker=='reference' and frame!=0: raise ValueError('首帧兼容流程只能确认第 0 帧')
        if not 0<=frame<100: raise ValueError('预览帧超出视频范围')
        Path(poster).write_bytes(b'preview')
        return dict(frame=frame,frames=100,fps=30,width=720,height=1280,box=[500,600,650,750],
                    tracker=tracker,revision=f'frame-{frame}',candidates=[dict(box=[500,600,650,750],score=.99),
                    dict(box=[100,250,250,400],score=.8)])
    def analyze(path,diameter,order,tracker,progress=None,confirmed_seed=None):
        calls.append(dict(diameter=diameter,seed=confirmed_seed,tracker=tracker))
        return dict(seed=dict(frame=confirmed_seed['frame'],box=confirmed_seed['box'],width=720,height=1280),
                    analysis=dict(rep_count=1,repetitions=[]),options=dict(tracker=tracker))
    monkeypatch.setattr(serve,'prepare_plate',prepare)
    monkeypatch.setattr(serve,'analyze_file',analyze)
    server=serve.create_server(port=0,data_dir=tmp_path)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    base=f'http://127.0.0.1:{server.server_port}'
    try: yield server,base,calls
    finally: server.shutdown();server.server_close();thread.join(3);server.application.close()


def pending(env,path='/api/prepare?name=squat.mp4'):
    server,base,calls=env
    code,_,body=request(base,path,'POST',b'fake-video')
    assert code==202
    rid=json.loads(body)['id'];server.application.jobs.join()
    item=server.application.store.get(rid)
    assert item['status']=='awaiting_confirmation'
    assert calls==[]
    return rid,item['payload']['seed_preview']


def confirm_request(base,rid,preview,**overrides):
    value=dict(revision=preview['revision'],box=[100,250,250,400],diameter_m=.35,
               target_confirmed=True,diameter_confirmed=True)
    value.update(overrides)
    return request(base,f'/api/jobs/{rid}/confirm','POST',json.dumps(value).encode())


def test_changing_wrong_plate_and_diameter_before_analysis(confirmation_app):
    server,base,calls=confirmation_app
    rid,preview=pending(confirmation_app)
    code,_,body=request(base,'/api/result/'+rid)
    assert 'analysis' not in json.loads(body)
    assert json.loads(body)['has_video']
    assert confirm_request(base,rid,preview)[0]==202
    server.application.jobs.join()
    assert calls==[dict(diameter=.35,seed=dict(frame=40,time_s=40/30,box=[100.,250.,250.,400.]),tracker='hybrid')]
    record=server.application.store.get(rid)
    assert record['status']=='done'
    assert record['payload']['plate_confirmation']['diameter_m']==.35
    # Repeated taps must never enqueue the same analysis twice.
    assert confirm_request(base,rid,preview)[0]==409
    assert len(calls)==1


@pytest.mark.parametrize('overrides',[
    dict(target_confirmed=False),dict(diameter_confirmed=False),dict(target_confirmed='true'),
    dict(box=[-1,0,50,50]),dict(box=[0,0,721,100]),dict(box=[0,0,100,1281]),
    dict(box=[0,0,2,50]),dict(box=None),dict(diameter_m=0),dict(diameter_m=3),
])
def test_invalid_or_unconfirmed_input_cannot_start(confirmation_app,overrides):
    server,base,calls=confirmation_app;rid,preview=pending(confirmation_app)
    assert confirm_request(base,rid,preview,**overrides)[0]==400
    assert not calls
    assert server.application.store.get(rid)['status']=='awaiting_confirmation'


def test_change_frame_invalidates_old_approval(confirmation_app):
    server,base,calls=confirmation_app;rid,preview=pending(confirmation_app)
    code,_,body=request(base,f'/api/jobs/{rid}/preview','POST',json.dumps(dict(frame=65)).encode())
    assert code==200
    fresh=json.loads(body)['seed_preview'];assert fresh['frame']==65
    assert confirm_request(base,rid,preview)[0]==409
    assert not calls
    assert confirm_request(base,rid,fresh)[0]==202
    server.application.jobs.join()
    assert calls[0]['seed']['frame']==65


def test_default_jobs_also_waits_and_pending_survives_restart(confirmation_app):
    server,base,calls=confirmation_app;rid,preview=pending(confirmation_app,'/api/jobs?name=squat.mp4')
    # A process restart preserves the draft, rather than automatically approving it.
    restarted=Store(server.application.store.directory)
    assert restarted.get(rid)['status']=='awaiting_confirmation'
    assert restarted.get(rid)['payload']['seed_preview']==preview
    assert request(base,'/api/sets/'+rid,'DELETE')[0]==200
    assert not list(server.application.store.media.glob(rid+'*'))
    assert not calls


def test_reference_proposal_cannot_move_away_from_first_frame(confirmation_app):
    server,base,calls=confirmation_app;rid,preview=pending(confirmation_app,'/api/prepare?tracker=reference')
    assert preview['frame']==0
    assert request(base,f'/api/jobs/{rid}/preview','POST',b'{"frame":1}')[0]==400
    assert confirm_request(base,rid,preview)[0]==202
    server.application.jobs.join()
    assert calls[0]['tracker']=='reference' and calls[0]['seed']['frame']==0
