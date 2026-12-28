"""Human annotations must be explicit, source-bound and local to one frame."""
import copy
import json
import sys
import threading
import urllib.request
import urllib.error
from pathlib import Path
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import pose_corrections as pc
from app_store import Store
from pose_analysis import PoseJobs


def source():
    p=[None]*33
    for i,x,y in [(11,.3,.1),(23,.3,.4),(25,.8,.4),(27,.8,.7),(29,.8,.78),(31,.9,.8)]:p[i]=[x,y,.85]
    return dict(width=100,height=200,video_frames=20,fps=30,step=2,side='left',run_id='one',
        model_sha256='test',options=dict(view='side'),connections=[[23,25],[25,27],[27,29],[29,31]],
        frames=[dict(frame=f,points=copy.deepcopy(p),angles=dict(knee_flexion=90),reason=None) for f in range(0,20,2)],
        summary=dict(coverage=1,repetitions=[]))


def note(r,**kw):
    return dict(source_revision=pc.revision(r),action='save',edits={'27':[.7,.8]},confirmed_sides=['left'],**kw)


def test_exact_frame_correction_recomputes_but_never_propagates_or_mutates_model():
    r=source();before=copy.deepcopy(r);value=pc.validate(r,5,note(r));out=pc.attach(r,[dict(frame=5,value=value)])
    assert r==before and out['frames']==before['frames'] and out['summary']==before['summary']
    assert list(out['manual_corrections'])==['5']
    f=out['manual_corrections']['5'];assert f['frame']==5 and f['base_frame']==4
    assert f['points'][27]==[.7,.8] and len(f['points'][27])==2  # no forged confidence
    assert f['angles']['knee_flexion']!=90 and f['reason']=='manual_confirmed'


def test_unconfirmed_chain_and_unsupported_view_never_invent_new_angles():
    r=source();v=note(r);v['confirmed_sides']=[]
    assert pc.apply(r,5,pc.validate(r,5,v))['angles'] is None
    r['options']['view']='other';v=note(r)
    assert pc.apply(r,5,pc.validate(r,5,v))['angles'] is None
    v['edits']['27']=None
    assert pc.apply(r,5,pc.validate(r,5,v))['points'][27] is None
    assert pc.apply(r,5,pc.validate(r,5,v))['angles'] is None


def test_reject_hides_skeleton_and_angle_and_reanalysis_expires_old_annotations():
    r=source();v=note(r);v['action']='reject'
    out=pc.apply(r,5,pc.validate(r,5,v));assert not any(out['points']) and out['angles'] is None
    saved=[dict(frame=5,value=pc.validate(r,5,note(r)))];r['run_id']='two'
    assert not pc.attach(r,saved)['manual_corrections']


@pytest.mark.parametrize('patch',[
 dict(source_revision='stale'),dict(action='other'),dict(edits=[]),dict(edits={'0':[.1,.2]}),
 dict(edits={'27':[True,.3]}),dict(edits={'27':[float('nan'),.3]}),dict(edits={'27':[1.1,.3]}),
 dict(edits={'27':[.1]}),dict(edits={'27':[.1,.2,1]}),dict(confirmed_sides=['left','left']),
 dict(confirmed_sides=['front']),dict(confirmed_sides=True),dict(edits={},confirmed_sides=[]),
])
def test_bad_annotation_rejected(patch):
    r=source();v=note(r);v.update(patch)
    with pytest.raises(ValueError):pc.validate(r,5,v)


@pytest.mark.parametrize('frame',[-1,20,True,5.0])
def test_bad_frame_rejected(frame):
    r=source()
    with pytest.raises(ValueError):pc.validate(r,frame,note(r))


def test_annotation_persistence_reset_and_video_vs_record_deletion(tmp_path):
    store=Store(tmp_path);rid='a'*12;video=store.media/'v.mp4';video.write_bytes(b'video')
    store.create(rid,{}, {},video);store.update(rid,status='done',payload={'analysis':{'rep_count':5}})
    r=source();store.save_pose_correction(rid,pc.validate(r,5,note(r)));store=Store(tmp_path)
    assert '5' in pc.attach(r,store.pose_corrections(rid))['manual_corrections']
    store.remove_video(rid);assert store.pose_corrections(rid)
    value=note(r);value['action']='reset';store.save_pose_correction(rid,pc.validate(r,5,value));assert not store.pose_corrections(rid)
    store.save_pose_correction(rid,pc.validate(r,5,note(r)));store.delete(rid);assert not store.pose_corrections(rid)


def test_http_source_lock_no_video_stale_reset_and_reanalysis(tmp_path):
    import serve
    srv=serve.create_server(port=0,data_dir=tmp_path/'data');thread=threading.Thread(target=srv.serve_forever,daemon=True);thread.start()
    store=srv.application.store;rid='b'*12;video=store.media/'v.mp4';video.write_bytes(b'video')
    store.create(rid,{}, {},video);payload=dict(analysis=dict(rep_count=5));store.update(rid,status='done',payload=payload)
    r=source()
    with store.connect() as db:db.execute('INSERT INTO poses VALUES (?,?,?,?,?,?)',(rid,'done',1,'{}',json.dumps(r),None))
    base=f'http://127.0.0.1:{srv.server_port}'
    def call(path,body=None):
        req=urllib.request.Request(base+path,data=None if body is None else json.dumps(body).encode(),headers={'Content-Type':'application/json'})
        try:
            with urllib.request.urlopen(req) as response:return response.status,json.load(response)
        except urllib.error.HTTPError as response:return response.code,json.load(response)
    path='/api/pose-correction/'+rid+'/5'
    try:
        assert call(path)[1]['base']['frame']==4
        assert call(path,note(r))[0]==200
        state=call('/api/pose/'+rid)[1];assert state['result']['manual_corrections']['5']['angles']
        assert srv.application.poses.source(rid)==r and store.get(rid)['payload']==payload
        assert call(path,dict(note(r),source_revision='stale'))[0]==400
        assert call(path,dict(note(r),action='reject'))[1]['correction']['reason']=='manual_rejected'
        assert call(path,dict(note(r),action='reset'))[1]['correction'] is None
        assert call(path,note(r))[0]==200
        r['run_id']='reanalysis'
        with store.connect() as db:db.execute('UPDATE poses SET result=? WHERE id=?',(json.dumps(r),rid))
        assert call('/api/pose/'+rid)[1]['result']['manual_corrections']=={}
        assert call(path)[1]['correction'] is None
        store.remove_video(rid);assert not call(path)[1]['editable']
        assert call(path,note(r))[0]==400
        store.delete(rid);assert call(path)[0]==404
    finally:srv.shutdown();srv.server_close();srv.application.close();thread.join(5)
