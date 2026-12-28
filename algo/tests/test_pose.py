"""Pose geometry, rejection, persistence and independent-job contracts."""
import json
from pathlib import Path
import sys
import time
import numpy as np
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import pose_analysis as pose


def points():
    p=[None]*33
    # On a 100x200 portrait: torso vertical; thigh horizontal; shin vertical.
    for i,x,y in [(11,.3,.1),(23,.3,.4),(25,.8,.4),(27,.8,.8)]: p[i]=[x,y,1]
    return p


def test_pixel_geometry_restores_portrait_aspect():
    p=points();p[25]=[.8,.65,1];p[27]=[.8,.95,1]
    a=pose.angles(p,100,200,'left')
    assert a['knee_flexion']==45
    assert a['torso_inclination']==0
    assert a['hip_interior']==135
    assert pose.interior(np.array([1.,1]),np.array([0.,0]),np.array([1.,0]))==pytest.approx(45)


def test_missing_joint_is_not_a_frozen_angle():
    p=points();assert pose.angles(p,100,200,'left')['knee_flexion']==90
    p[27]=None;assert pose.angles(p,100,200,'left') is None
    p[27]=p[25];assert pose.angles(p,100,200,'left') is None
    p[27]=[.7,.35,1];assert pose.angles(p,100,200,'left') is None


def test_front_view_gate():
    p=points();p[12]=[.9,.1,1];p[24]=[.9,.4,1]
    assert pose.front_view(p,200,200)
    p[12]=[.32,.1,1];p[24]=[.32,.4,1]
    assert not pose.front_view(p,200,200)


def test_confident_one_frame_angle_spike_is_rejected_not_smoothed():
    frames=[dict(frame=i*2,angles=dict(knee_flexion=k,hip_interior=80,torso_inclination=20),reason=None)
            for i,k in enumerate([80,81,155,82,81])]
    pose.reject_angle_spikes(frames,2)
    assert frames[2]['angles'] is None
    assert frames[2]['reason']=='temporal_unstable'
    assert frames[1]['angles']['knee_flexion']==81


def test_face_alone_is_not_counted_as_body_skeleton_coverage():
    f=dict(frame=0,points=[[.5,.5,1]]*11+[None]*22,angles=None,reason='occluded_or_geometry')
    r=dict(frames=[f],side='left',step=2)
    assert pose.summarize(r)['skeleton_coverage']==0


@pytest.mark.parametrize('bad',[{},dict(roi=[0,0,1,1],confirmed=False),dict(roi=[0,0,float('nan'),1],confirmed=True),
    dict(roi=[True,0,1,1],confirmed=True),dict(roi=[0,0,.01,.9],confirmed=True),
    dict(roi=[0,0,1,1],confirmed=True,side='back'),dict(roi=[0,0,1,1],confirmed=True,view='3d')])
def test_invalid_region(bad):
    with pytest.raises(ValueError):pose.validate_options(bad)


class FakeVideo:
    def __init__(self,*a):self.i=0
    def isOpened(self):return True
    def get(self,k):return {3:100,4:200,5:30,7:12}[k]
    def read(self):
        if self.i>=12:return False,None
        self.i+=1;return True,np.zeros((200,100,3),np.uint8)
    def release(self):pass


class FakeEngine:
    def __init__(self,*a):self.timestamps=[];self.i=0;self.closed=False
    def detect(self,rgb,stamp):
        assert not self.timestamps or stamp>self.timestamps[-1]
        self.timestamps.append(stamp);self.i+=1
        p=[[.4,.3,0,0] for _ in range(33)]
        for i,v in enumerate(points()):
            if v:p[i]=v[:2]+[1,1]
        p[24]=p[23][:]  # hip center for subject continuity
        if self.i==2:return [p,p]  # two people must not pick the more confident one
        if self.i==3:return []
        return [p]
    def close(self):self.closed=True


def test_sampling_multi_person_missing_and_view_gate(tmp_path,monkeypatch):
    import cv2
    monkeypatch.setattr(cv2,'VideoCapture',FakeVideo)
    model=tmp_path/'fake.task';model.write_bytes(b'x')
    r=pose.analyze_pose('fake.mp4',model,dict(roi=[0,0,1,1],confirmed=True),engine_factory=FakeEngine)
    assert [f['frame'] for f in r['frames']]==[0,2,4,6,8,10]
    assert r['frames'][1]['reason']=='multiple_people'
    assert all(p is None for p in r['frames'][1]['points'])
    assert r['frames'][2]['angles'] is None
    assert r['frames'][3]['angles']
    r=pose.analyze_pose('fake.mp4',model,dict(roi=[0,0,1,1],confirmed=True,view='other'),engine_factory=FakeEngine)
    assert r['summary']['coverage']==0
    assert r['frames'][0]['points'][11]


def test_pose_jobs_preserve_vbt_and_delete_interlock(tmp_path,monkeypatch):
    import threading
    import serve
    model=tmp_path/'model'/pose.MODEL_NAME;model.parent.mkdir();model.write_bytes(b'fake')
    monkeypatch.setattr(serve,'ROOT',tmp_path)
    started=threading.Event();release=threading.Event()
    def analyze(*a,**kw):
        started.set();assert release.wait(5)
        return dict(summary={'coverage':.8},frames=[])
    monkeypatch.setattr(pose,'analyze_pose',analyze)
    app=serve.Application(tmp_path/'data');rid='a'*12
    try:
        video=app.store.media/(rid+'.mp4');video.write_bytes(b'video')
        payload={'analysis':{'rep_count':5}}
        app.store.create(rid,serve.validate_metadata({}),{},video);app.store.update(rid,status='done',payload=payload)
        app.poses.submit(rid,dict(roi=[0,0,1,1],confirmed=True));assert started.wait(3)
        with pytest.raises(ValueError):app.delete_records([rid],'video')
        assert app.store.get(rid)['payload']==payload
        release.set();app.poses.jobs.join()
        assert app.poses.state(rid,True)['result']['summary']['coverage']==.8
        app.delete_records([rid],'video');assert app.poses.state(rid)['status']=='done'
        app.delete_records([rid]);assert app.poses.state(rid)['status']=='idle'
    finally:release.set();app.close()


@pytest.mark.parametrize('pose_fails',[False,True])
def test_confirmed_import_automatically_runs_pose_before_discarding_video(tmp_path,monkeypatch,pose_fails):
    import serve

    model_dir=tmp_path/'model';model_dir.mkdir()
    for name in (pose.MODEL_NAME,pose.RTM_MODEL_NAME):
        (model_dir/name).write_bytes(b'model')
    monkeypatch.setattr(serve,'ROOT',tmp_path)
    payload=dict(seed=dict(frame=0),analysis=dict(rep_count=3,repetitions=[dict(rep_number=1)]))
    monkeypatch.setattr(serve,'analyze_file',lambda *a,**kw:dict(payload))
    monkeypatch.setattr(pose,'lifter_region',lambda *a:[.2,0,.9,.9])
    monkeypatch.setattr('cv2.VideoCapture',FakeVideo)
    calls=[]
    def analyze(video,model,opts,repetitions,progress):
        calls.append((Path(video).is_file(),model.name,opts['model'],repetitions))
        progress(.5)
        if pose_fails: raise ValueError('occluded')
        return dict(summary=dict(coverage=.8),frames=[])
    monkeypatch.setattr(pose,'analyze_pose',analyze)
    app=serve.Application(tmp_path/'data');rid='d'*12
    video=app.store.media/(rid+'.mp4');video.write_bytes(b'video')
    try:
        options=dict(plate_diameter_m=.45,phase_order='auto',tracker='hybrid',
                     requires_confirmation=True,plate_confirmation=dict(frame=0),save_video=False)
        app.submit(video,serve.validate_metadata({}),options,rid)
        app.jobs.join()
        assert calls==[(True,pose.RTM_MODEL_NAME,pose.RTM_MODEL,payload['analysis']['repetitions'])]
        item=app.store.get(rid)
        assert item['status']=='done'
        assert item['payload']['analysis']==payload['analysis']
        assert item['video'] is None and not video.exists()
        assert app.poses.state(rid)['status']==('error' if pose_fails else 'done')
    finally:app.close()


def test_failed_pose_leaves_velocity_result_untouched(tmp_path,monkeypatch):
    from app_store import Store
    def fail(*a,**kw):raise RuntimeError('bad codec')
    monkeypatch.setattr(pose,'analyze_pose',fail)
    model=tmp_path/'lite.task';model.write_bytes(b'x');store=Store(tmp_path/'data');rid='b'*12
    v=store.media/'v.mp4';v.write_bytes(b'x');store.create(rid,{}, {},v);store.update(rid,status='done',payload={'analysis':{'velocity_loss':20}})
    jobs=pose.PoseJobs(store,model)
    try:
        jobs.submit(rid,dict(roi=[0,0,1,1],confirmed=True));jobs.jobs.join()
        assert jobs.state(rid)['status']=='error'
        assert store.get(rid)['payload']['analysis']['velocity_loss']==20
        assert store.get(rid)['status']=='done'
    finally:jobs.close()
