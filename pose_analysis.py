"""Optional, offline 2D pose review. Independent of all barbell/VBT metrics.

Coordinates and angles are in the displayed (rotation applied) image plane.
They are observations, not 3D biomechanics or injury assessments.
"""
from __future__ import annotations
import json
import hashlib
import math
import queue
import threading
import time
import uuid
from pathlib import Path
import numpy as np
from pose_rtmpose import RTMPoseT

MODEL_NAME = 'pose_landmarker_lite.task'
RTM_MODEL_NAME = 'rtmpose_t_halpe26.onnx'
DEFAULT_MODEL = 'mediapipe_lite'
RTM_MODEL = 'rtmpose_t'
CONNECTIONS = [(11,12),(11,13),(13,15),(12,14),(14,16),(11,23),(12,24),
               (23,24),(23,25),(25,27),(24,26),(26,28),(27,29),(29,31),
               (27,31),(28,30),(30,32),(28,32)]
SIDES = {'left': (11,23,25,27), 'right': (12,24,26,28)}
UPPER_SIDES = {'left': (11,13,15), 'right': (12,14,16)}
CONFIDENCE = .6


def validate_options(value):
    if not isinstance(value, dict): raise ValueError('人体分析选项无效')
    roi = value.get('roi')
    if not isinstance(roi,list) or len(roi)!=4 or any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) for v in roi):
        raise ValueError('请框选训练者整个活动范围')
    if not (0<=roi[0]<roi[2]<=1 and 0<=roi[1]<roi[3]<=1 and roi[2]-roi[0]>=.1 and roi[3]-roi[1]>=.2):
        raise ValueError('人体活动框太小或超出画面')
    side=value.get('side','auto')
    if side not in ('auto','left','right'): raise ValueError('观察侧无效')
    if value.get('confirmed') is not True: raise ValueError('请确认框内只有要分析的训练者，并覆盖全程动作')
    view=value.get('view','side')
    if view not in ('side','other'): raise ValueError('拍摄方向无效')
    model=value.get('model',DEFAULT_MODEL)
    if model not in (DEFAULT_MODEL,RTM_MODEL): raise ValueError('未知的骨骼模型')
    return dict(roi=roi,side=side,view=view,model=model,confirmed=True)


def interior(a,b,c):
    u=np.asarray(a)-b; v=np.asarray(c)-b
    d=float(np.linalg.norm(u)*np.linalg.norm(v))
    return None if d<1e-6 else math.degrees(math.acos(float(np.clip(np.dot(u,v)/d,-1,1))))


def angles(points, width, height, side):
    """Pixel aspect must be restored BEFORE dot products (portrait matters)."""
    ids=SIDES[side]
    p=[points[i] for i in ids]
    if any(x is None for x in p): return None
    shoulder,hip,knee,ankle=[np.array([x[0]*width,x[1]*height]) for x in p]
    lengths=[np.linalg.norm(shoulder-hip),np.linalg.norm(hip-knee),np.linalg.norm(knee-ankle)]
    if min(lengths)<.025*height or max(lengths)>.60*height: return None
    # Upright squat/deadlift review: an ankle hallucinated on the plate often
    # lands above the knee, or produces a tiny shin despite a confident score.
    if ankle[1]<knee[1]+.015*height or max(lengths[1:])/min(lengths[1:])>2.5: return None
    k=interior(hip,knee,ankle); h=interior(shoulder,hip,knee)
    if k is None or h is None or shoulder[1]>=hip[1]+.1*height: return None
    torso=math.degrees(math.atan2(abs(shoulder[0]-hip[0]),hip[1]-shoulder[1]))
    return dict(knee_flexion=round(180-k,2),hip_interior=round(h,2),torso_inclination=round(torso,2))


def front_view(points,width,height):
    """Conservative projection gate, not a recovered 3D camera orientation."""
    if any(points[i] is None for i in (11,12,23,24)): return False
    p={i:np.array(points[i][:2])*[width,height] for i in (11,12,23,24)}
    torso=(np.linalg.norm(p[11]-p[23])+np.linalg.norm(p[12]-p[24]))/2
    return torso>0 and np.linalg.norm(p[11]-p[12])/torso>.85


def reject_angle_spikes(frames,step):
    """Reject isolated high-confidence joint hallucinations, without filling gaps."""
    raw=[f['angles'] for f in frames]
    for i,f in enumerate(frames):
        if raw[i] is None: continue
        near=[raw[j] for j in range(max(0,i-2),min(len(frames),i+3))
              if raw[j] and abs(frames[j]['frame']-f['frame'])<=step*2]
        if len(near)<3: continue
        if any(abs(raw[i][key]-float(np.median([a[key] for a in near])))>limit
               for key,limit in [('knee_flexion',20),('hip_interior',20),('torso_inclination',12)]):
            f['angles']=None;f['reason']='temporal_unstable'


class DesktopLandmarker:
    def __init__(self, model):
        try:
            import mediapipe as mp
            from mediapipe.tasks.python import vision
        except ImportError as exc:
            raise RuntimeError('人体分析组件未安装。桌面端请安装 requirements-pose.txt；原有杠铃分析可继续使用。') from exc
        self.mp=mp
        self.landmarker=vision.PoseLandmarker.create_from_options(vision.PoseLandmarkerOptions(
            base_options=mp.tasks.BaseOptions(model_asset_path=str(model)),
            running_mode=vision.RunningMode.VIDEO,num_poses=3,
            min_pose_detection_confidence=.5,min_pose_presence_confidence=.5,min_tracking_confidence=.5))

    def detect(self, rgb, timestamp_ms):
        r=self.landmarker.detect_for_video(self.mp.Image(image_format=self.mp.ImageFormat.SRGB,data=np.ascontiguousarray(rgb)),timestamp_ms)
        return [[[float(p.x),float(p.y),float(p.visibility or 0),float(p.presence or 0)] for p in pose] for pose in r.pose_landmarks]

    def close(self): self.landmarker.close()


ENGINE_FACTORY = DesktopLandmarker  # Android installs a native, bundled CPU implementation.
RTM_ENGINE_FACTORY = RTMPoseT


def has_point(point, threshold):
    return (point is not None and len(point)>=4 and all(math.isfinite(v) for v in point[:4])
            and min(point[2:4])>=threshold)


def lifter_region(video, lite_model, payload, exercise, engine_factory=None):
    """Use a few tracked bar positions to select a consistent body before top-down inference."""
    import cv2

    analysis, seed = payload['analysis'], payload['seed']
    width, height = seed['width'], seed['height']
    scale_x, scale_y = analysis['meters_per_pixel_h'], analysis['meters_per_pixel_v']
    tracked = [(f, (p[0]/scale_x, height-p[1]/scale_y))
               for f,p in zip(analysis['frame_indices'], analysis['bar_path']) if p is not None] if scale_x and scale_y else []
    box = seed['box']
    seed_bar = ((box[0]+box[2])/2, (box[1]+box[3])/2)
    active = analysis.get('repetitions', [])
    if active:
        lo, hi = min(r['start_frame'] for r in active), max(r['end_frame'] for r in active)
        tracked = [(f,p) for f,p in tracked if lo<=f<=hi]
    probes = {seed['frame']:seed_bar}
    if tracked:
        probes.update(tracked[i] for i in {0,len(tracked)//4,len(tracked)//2,3*len(tracked)//4,len(tracked)-1})

    cap = cv2.VideoCapture(str(video))
    engine = None
    matches = []
    try:
        engine = (engine_factory or ENGINE_FACTORY)(lite_model)
        for frame, bar in sorted(probes.items()):
            cap.set(cv2.CAP_PROP_POS_FRAMES, frame)
            ok, image = cap.read()
            if not ok: continue
            resize = min(1,640/max(image.shape[:2]))
            if resize<1:
                image=cv2.resize(image,(round(width*resize),round(height*resize)))
            rgb = cv2.cvtColor(image,cv2.COLOR_BGR2RGB)
            candidates = []
            for pose in engine.detect(rgb, frame+1):
                pts = {i:np.array(p[:2])*[width,height] for i,p in enumerate(pose) if has_point(p,.35)}
                if len(pts)<8 or not any(i in pts for i in (23,24)): continue
                body = np.array(list(pts.values()))
                lower, upper = body.min(0), body.max(0)
                if exercise=='bench':
                    extent = float(max(upper[1]-lower[1], upper[0]-lower[0]))
                    if extent<min(width,height)*.12: continue
                else:
                    extent = float(upper[1]-lower[1])
                    if extent<height*.12: continue
                grips = (11,12,15,16) if exercise in ('squat','bench') else (15,16,23,24)
                distance = min((np.linalg.norm(pts[i]-bar)/extent for i in grips if i in pts),default=math.inf)
                if distance>.65: continue
                hips = np.mean([pts[i] for i in (23,24) if i in pts],axis=0)
                candidates.append((distance, hips, lower, upper, extent))
            candidates.sort(key=lambda c:c[0])
            if candidates and (len(candidates)==1 or candidates[1][0]-candidates[0][0]>=.12):
                matches.append(candidates[0])
    finally:
        cap.release()
        if engine: engine.close()
    if not matches:
        raise ValueError('未能在杠铃附近稳定定位训练者。侧拍并让训练者全身入镜后可重新导入。')
    anchor = min(matches,key=lambda c:c[0])
    same_lifter = [m for m in matches if abs(m[1][0]-anchor[1][0])<=.30*max(m[4],anchor[4])]
    if len(same_lifter)*2<=len(matches):
        raise ValueError('画面中有多名训练者，无法确认对应的骨架。')
    extent = max(m[4] for m in same_lifter)
    lower = np.min([m[2] for m in same_lifter],axis=0)-extent*np.array([.12,.16])
    upper = np.max([m[3] for m in same_lifter],axis=0)+extent*np.array([.12,.22])
    return np.clip(np.r_[lower/[width,height],upper/[width,height]],0,1).tolist()


def summarize(result, repetitions=()):
    frames=result['frames']; side=result['side']; good=[f for f in frames if f['angles']]
    phases=sorted([r for r in repetitions if r.get('kind')=='concentric'],key=lambda r:r['start_frame'])
    reps=[]
    for r in phases:
        samples=[f for f in frames if r['start_frame']-result['step']<=f['frame']<=r['end_frame']]
        valid=[f for f in samples if f['angles']]
        coverage=len(valid)/len(samples) if samples else 0
        entry=dict(rep_number=r['rep_number'],coverage=round(coverage,3),frame=None,angles=None)
        if coverage>=.6 and len(valid)>=3:
            # A one-frame maximum amplifies knee hallucinations. Use a high quantile
            # supported by neighboring frames; still link an actual video frame.
            stable=[]
            for f in valid:
                neighbors=[v for v in valid if abs(v['frame']-f['frame'])<=result['step']]
                if len(neighbors)>=2 and max(v['angles']['knee_flexion'] for v in neighbors)-min(v['angles']['knee_flexion'] for v in neighbors)<=15:
                    stable.append(f)
            if stable:
                target=float(np.percentile([f['angles']['knee_flexion'] for f in stable],90))
                bottom=min(stable,key=lambda f:abs(f['angles']['knee_flexion']-target))
                entry.update(frame=bottom['frame'],angles=bottom['angles'])
        reps.append(entry)
    observations=[]
    valid_reps=[r for r in reps if r['angles']]
    if len(valid_reps)>=2:
        first,last=valid_reps[0],valid_reps[-1]
        for key,label in [('knee_flexion','膝屈曲'),('torso_inclination','躯干倾角')]:
            diff=round(last['angles'][key]-first['angles'][key],1)
            if abs(diff)>=8:
                observations.append(dict(metric=key,delta=diff,first_frame=first['frame'],last_frame=last['frame'],
                    first_rep=first['rep_number'],last_rep=last['rep_number'],label=label))
    return dict(coverage=round(len(good)/max(1,len(frames)),4),valid_frames=len(good),sampled_frames=len(frames),
        skeleton_coverage=round(sum(sum(p is not None for p in f['points'][11:])>=8 for f in frames)/max(1,len(frames)),4),
        side=side,repetitions=reps,observations=observations,
        multiple_person_frames=sum(f['reason']=='multiple_people' for f in frames),
        rejected_frames=len(frames)-len(good))


def analyze_pose(path, model, options, repetitions=(), progress=None, engine_factory=None):
    import cv2
    opts=validate_options(options)
    rtm=opts['model']==RTM_MODEL
    confidence=.35 if rtm else CONFIDENCE
    presence=.35 if rtm else .5
    if not Path(model).is_file(): raise ValueError('离线人体模型文件不存在')
    started=time.monotonic(); cap=cv2.VideoCapture(str(path)); engine=None
    try:
        if not cap.isOpened(): raise ValueError('无法读取保留的视频')
        fps=float(cap.get(5)); width,height,count=[int(cap.get(i)) for i in (3,4,7)]
        if not math.isfinite(fps) or fps<=0 or min(width,height,count)<=0: raise ValueError('视频信息无效')
        if count/fps>600: raise ValueError('人体分析暂支持 10 分钟内视频，请先剪辑训练段')
        step=max(1,round(fps/(30 if rtm else 15))); roi=opts['roi']
        x0,y0,x1,y1=[int(round(a*b)) for a,b in zip(roi,(width,height,width,height))]
        engine=(engine_factory or (RTM_ENGINE_FACTORY if rtm else ENGINE_FACTORY))(model)
        frames=[]; previous=None; previous_frame=None; previous_raw=None
        for index in range(count):
            ok,image=cap.read()
            if not ok: break
            if index%step: continue
            crop=image[y0:y1,x0:x1]
            if crop.size==0: raise ValueError('人体活动框为空')
            ch,cw=crop.shape[:2]; scale=min(1,640/max(ch,cw))
            if scale<1: crop=cv2.resize(crop,(max(1,round(cw*scale)),max(1,round(ch*scale))))
            poses=engine.detect(cv2.cvtColor(crop,cv2.COLOR_BGR2RGB),int(round(index/fps*1000)))
            # Several people inside the confirmed region is ambiguous. Never silently switch to the strongest detection.
            candidates=[p for p in poses if len(p)==33 and (
                has_point(p[23],presence) or has_point(p[24],presence)
                or any(all(has_point(p[i],presence) for i in ids) for ids in UPPER_SIDES.values()))]
            reason='no_pose'; points=[None]*33
            if len(candidates)>1: reason='multiple_people'
            elif len(candidates)==1:
                raw=candidates[0]
                for i,p in enumerate(raw):
                    if has_point(p,confidence) and .005<p[0]<.995 and .005<p[1]<.995:
                        points[i]=[round((x0+p[0]*cw)/width,6),round((y0+p[1]*ch)/height,6),round(min(p[2:4]),3)]
                anchors=[raw[i] for i in (23,24) if has_point(raw[i],presence)] or [raw[i] for i in (11,12) if has_point(raw[i],presence)]
                cx=sum(a[0] for a in anchors)/len(anchors)
                cy=sum(a[1] for a in anchors)/len(anchors)
                center=np.array([(x0+cx*cw)/width,(y0+cy*ch)/height])
                reason=None
                # Identity continuity gate persists across long occlusions; explicit reselection is required after a large jump.
                if previous is not None and np.linalg.norm((center-previous)*[width/height,1])>.15:
                    points=[None]*33;reason='identity_jump'
                else:
                    if previous_raw is not None and previous_frame is not None and (index-previous_frame)/fps<=.2:
                        for i,p in enumerate(points):
                            old=previous_raw[i]
                            if p and old and np.linalg.norm((np.array(p[:2])-old[:2])*[width/height,1])>.16:
                                points[i]=None
                    previous=center;previous_frame=index;previous_raw=points
            frames.append(dict(frame=index,timestamp_ms=int(round(index/fps*1000)),points=points,reason=reason))
            if progress and (len(frames)%8==0 or index>=count-step): progress(min(.98,(index+1)/count))
        if not frames: raise ValueError('视频没有可读取的画面')
        # Fixed observation side for the whole clip, chosen by usable complete chains, never switched per frame.
        both={s:[angles(f['points'],width,height,s) for f in frames] for s in SIDES}
        side=opts['side']
        if side=='auto':
            counts={s:sum(a is not None for a in both[s]) for s in SIDES}
            if max(counts.values())>0:
                side=max(SIDES,key=lambda s:counts[s])
            else:
                def upper_score(s):
                    ids=UPPER_SIDES[s]
                    vis=[min(f['points'][i][2] for i in ids) for f in frames if all(f['points'][i] is not None for i in ids)]
                    return (len(vis), sum(vis))
                side=max(UPPER_SIDES,key=upper_score)
        # Do not turn front-view projection into sagittal-plane training advice.
        for f,a in zip(frames,both[side]):
            if opts['view']=='other' or front_view(f['points'],width,height):
                a=None
                if f['reason'] is None: f['reason']='camera_view'
            f['angles']=a
            if a is None and f['reason'] is None: f['reason']='occluded_or_geometry'
        reject_angle_spikes(frames,step)
        result=dict(schema=1,run_id=uuid.uuid4().hex,model=Path(model).name,model_sha256=hashlib.sha256(Path(model).read_bytes()).hexdigest(),
            model_family='RTMPose-t · Halpe26' if rtm else 'MediaPipe Pose Landmarker',
            runtime=('onnxruntime-android' if RTM_ENGINE_FACTORY is not RTMPoseT else 'onnxruntime-python') if rtm
                else ('native-android' if ENGINE_FACTORY is not DesktopLandmarker else 'mediapipe-python'),
            width=width,height=height,fps=fps,video_frames=count,decoded_frames=index+1,step=step,
            side=side,options=opts,confidence_threshold=confidence,connections=CONNECTIONS,frames=frames,
            elapsed_s=round(time.monotonic()-started,3),measurement='2d_image_plane_degrees')
        result['summary']=summarize(result,repetitions)
        return result
    finally:
        cap.release()
        if engine: engine.close()


class PoseJobs:
    """Separate durable jobs; a pose error cannot change an existing VBT result."""
    def __init__(self,store,model):
        self.store=store
        self.models={DEFAULT_MODEL:Path(model),RTM_MODEL:Path(model).with_name(RTM_MODEL_NAME)}
        self.lock=threading.RLock();self.jobs=queue.Queue(maxsize=2)
        self.inference=threading.Lock()
        with store.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS poses (id TEXT PRIMARY KEY, status TEXT, progress REAL, options TEXT, result TEXT, error TEXT)')
            db.execute("UPDATE poses SET status='error',error='服务重启中断了人体分析，请重新分析' WHERE status IN ('queued','running')")
        self.worker=threading.Thread(target=self._work,name='openvbt-pose',daemon=True);self.worker.start()

    def state(self,rid,full=False):
        with self.store.connect() as db: row=db.execute('SELECT * FROM poses WHERE id=?',(rid,)).fetchone()
        models=[key for key,path in self.models.items() if path.is_file()]
        if not row: return dict(status='idle',available=bool(models),available_models=models)
        d=dict(row);d['options']=json.loads(d['options']);result=json.loads(d.pop('result')) if d['result'] else None
        d['available_models']=models
        if result:
            d['summary']=result['summary']
            if full:
                # Model results remain immutable; current-frame human annotations
                # travel separately and never change automatic summaries.
                from pose_corrections import attach
                d['result']=attach(result,self.store.pose_corrections(rid))
        return d

    def busy(self,rid): return self.state(rid)['status'] in ('queued','running')

    def automatic(self, item, payload, progress):
        """Run before the parent import is published as complete or discards its video."""
        rid=item['id']
        with self.inference:
            with self.store.connect() as db:
                db.execute('INSERT OR REPLACE INTO poses VALUES (?,?,?,?,?,?)',(rid,'running',0,'{}',None,None))
            try:
                if not all(p.is_file() for p in self.models.values()):
                    raise ValueError('本机骨架模型未就绪。')
                roi=lifter_region(item['video'],self.models[DEFAULT_MODEL],payload,item['metadata'].get('exercise'))
                opts=validate_options(dict(roi=roi,model=RTM_MODEL,confirmed=True))
                self._update(rid,options=json.dumps(opts))
                self._analyze(item,opts,payload,progress)
            except Exception as exc:
                self._update(rid,status='error',error=str(exc))

    def source(self,rid):
        """Read immutable model output, never the display overlay of annotations."""
        with self.store.connect() as db:
            row=db.execute("SELECT result FROM poses WHERE id=? AND status='done'",(rid,)).fetchone()
        return json.loads(row['result']) if row and row['result'] else None

    def submit(self,rid,value):
        opts=validate_options(value)
        with self.lock:
            item=self.store.get(rid)
            if not item or item['status']!='done': raise ValueError('请先完成杠铃分析')
            if not item['video'] or not Path(item['video']).is_file(): raise ValueError('本组未保留视频，无法进行人体分析')
            if not self.models[opts['model']].is_file(): raise ValueError('所选离线骨骼模型未安装')
            if self.busy(rid): return self.state(rid)
            if self.jobs.full(): raise ValueError('人体分析队列已满，请稍后再试')
            with self.store.connect() as db:
                db.execute('INSERT OR REPLACE INTO poses VALUES (?,?,?,?,?,?)',(rid,'queued',0,json.dumps(opts),None,None))
            self.jobs.put_nowait(rid)
            return self.state(rid)

    def _work(self):
        while True:
            rid=self.jobs.get()
            if rid is None: self.jobs.task_done();return
            try:
                item=self.store.get(rid);opts=self.state(rid)['options']
                with self.inference:
                    self._update(rid,status='running',progress=.01)
                    self._analyze(item,opts,item['payload'])
            except Exception as exc: self._update(rid,status='error',error=str(exc))
            finally: self.jobs.task_done()

    def _analyze(self,item,opts,payload,progress=None):
        rid=item['id']
        def report(p):
            self._update(rid,progress=p)
            if progress: progress(p)
        result=analyze_pose(item['video'],self.models[opts.get('model',DEFAULT_MODEL)],opts,
            payload.get('analysis',{}).get('repetitions',[]),progress=report)
        self._update(rid,status='done',progress=1,result=json.dumps(result,allow_nan=False))

    def _update(self,rid,**values):
        with self.store.connect() as db:
            db.execute('UPDATE poses SET '+','.join(k+'=?' for k in values)+' WHERE id=?',(*values.values(),rid))

    def close(self):
        self.jobs.join();self.jobs.put(None);self.worker.join(timeout=5)
