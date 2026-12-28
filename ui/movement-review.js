/* Offline, source-linked review. Manual references never change analysis boundaries. */
(()=>{'use strict';
let C,cleanup=()=>{},epoch=0;
const $=id=>document.getElementById(id),en=()=>document.documentElement.lang.startsWith('en'),t=(a,b)=>en()?b:a;
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const num=(x,d=2)=>typeof x==='number'&&Number.isFinite(x)?x.toFixed(d):'—';
const rep=p=>t(`第 ${p.rep_number} 次`,`Rep ${p.rep_number}`);
const image=(r,f)=>`/api/keyframe/${r.id}/${f}.jpg`;
function dispose(){epoch++;cleanup();cleanup=()=>{};}
function summary(m){
 if(m.intent==='changed')return t('这两次改变过幅度或节奏，分开理解速度。','Depth or tempo was intentionally changed. Interpret these reps separately.');
 if(m.metric_quality!=='ready')return t('先核对标定和轨迹，再解释这两次的数字。','Check calibration and tracking before interpreting these numbers.');
 return t('把速度和杠铃行程放在一起，再看对应画面。','Compare speed and bar travel, then check the matching video frames.');
}
function metrics(m){
 const a=m.pair[0],b=m.pair[1];
 return `<div class="mr-metrics" role="table" aria-label="${t('速度和杠铃行程比较','Speed and bar travel comparison')}"><div role="row"><span role="columnheader">${t('原分析指标','Recorded metric')}</span><b role="columnheader">${rep(a)}</b><b role="columnheader">${rep(b)}</b></div>${[
  [t('向心均速 · m/s','Mean lift speed · m/s'),'average_velocity',2],
  [t('杠铃行程 · m','Bar travel · m'),'range_of_motion',3],
  [t('向心时长 · s','Lift duration · s'),'duration_ms',2]
 ].map(([label,key,d])=>`<div role="row"><span role="cell">${label}</span>${[a,b].map(p=>`<b role="cell">${num(key==='duration_ms'&&p[key]!=null?p[key]/1000:p[key],d)}</b>`).join('')}</div>`).join('')}</div>`;
}
function card(r){
 const m=r.review?.movement;if(!m||m.status!=='ready')return '';
 return `<section class="panel mr-card" translate="no"><div class="section-head"><div><span class="eyebrow">YOUR SET, SIDE BY SIDE</span><h3>${t('这一组，首末次一起看','Your first and last reps, together')}</h3></div><span class="badge neutral">${t('画面对照','Video review')}</span></div><p>${summary(m)}</p>
 <div class="mr-card-grid"><div class="mr-thumbs">${m.pair.map((p,k)=>`<button type="button" data-mr-open ${!r.has_video?'disabled':''} aria-label="${t('打开首末次并排回看','Open first-to-last review')}">${r.has_video?`<img src="${image(r,m.frames[k])}" loading="lazy" alt="${rep(p)} · F${m.frames[k]}">`:`<span class="mr-no-video">${t('原片未保留','Video unavailable')}</span>`}<span>${rep(p)}<small>${m.confirmed[k]?t('已手动确认参考位置','Reference confirmed'):t('向心起点 · 待确认位置','Lift start · check position')}</small></span></button>`).join('')}</div><div>${metrics(m)}<p class="chart-caption">${t('杠铃行程不等于人体深度。先确认两次处于同一阶段，再看幅度与速度；变慢也可能与节奏或发力意图有关。','Bar travel is not body depth. Check matching phases before comparing range and speed; tempo and lifting intent can also change speed.')}</p></div></div>
 <div class="action-row"><button class="button orange small" data-mr-open>${r.has_video?t('首末次并排回看','Review first and last'):t('对比已保存指标','Compare saved metrics')}</button><span class="chart-caption">${r.has_video?t('参考帧可分别微调，确认后保存','Fine-tune and save each reference frame'):t('视频不可用，暂停画面确认','Video unavailable; visual confirmation is disabled')}</span></div></section>`;
}
function replayWindow(r,lift){
 const lower=r.analysis.repetitions.find(p=>p.kind==='eccentric'&&p.rep_number===lift.rep_number
  &&Number.isInteger(p.start_frame)&&Number.isInteger(p.end_frame)
  &&0<=p.start_frame&&p.start_frame<p.end_frame&&p.end_frame<r.seed.frames
  &&(p.end_frame<=lift.start_frame||p.start_frame>=lift.end_frame));
 const phases=lower?[lift,lower].sort((a,b)=>a.start_frame-b.start_frame):[lift];
 return {phases,from:phases[0].start_frame,to:phases.at(-1).end_frame};
}
function samePhaseOrder(windows){
 return windows.every(w=>w.phases.length===2)&&windows[0].phases[0].kind===windows[1].phases[0].kind;
}
function replayTimeline(windows,fpsList){
 const starts=windows.map(w=>w.from),ends=windows.map(w=>w.to);
 const turns=samePhaseOrder(windows)?windows.map(w=>w.phases[1].start_frame):null;
 let duration=0;
 const parts=(turns?[[starts,turns],[turns,ends]]:[[starts,ends]]).map(([from,to])=>{
  const own=to.map((end,k)=>Math.max(1/fpsList[k],(end-from[k])/fpsList[k]));
  const length=Math.max(...own);
  const part={from,to,own,length,offset:duration};duration+=length;return part;
 });
 return {parts,duration};
}
function replayPlan(records,phases){
 const full=phases.map((p,k)=>replayWindow(records[k],p));
 const ascentOnly=records[0].id!==records[1].id&&!samePhaseOrder(full);
 const windows=ascentOnly?phases.map(p=>({phases:[p],from:p.start_frame,to:p.end_frame})):full;
 return {windows,ascentOnly};
}
function player(r,p,k,first,{cross=false}={}){
 return `<div class="sync-video-stage mr-video-stage"><video id="compare-video-${k?'b':'a'}" muted playsinline preload="auto" src="${esc(r.media_url)}"></video><img id="mr-still-${k}" class="mr-still" src="${image(r,first)}" alt="${rep(p)} ${t('暂停画面','paused video frame')}"><svg id="mr-trail-${k}" class="mr-trail" viewBox="0 0 ${r.seed.width} ${r.seed.height}" aria-hidden="true" hidden></svg><svg id="mr-skeleton-${k}" class="mr-skeleton" viewBox="0 0 ${r.seed.width} ${r.seed.height}" aria-hidden="true"></svg><span>${rep(p)} · <b id="mr-frame-${k}">F${first}</b></span></div><details class="mr-frame-tools" translate="no"><summary>${t('微调参考帧','Adjust reference frame')}</summary><label>${t('微调参考位置','Adjust reference')}<input id="mr-frame-range-${k}" type="range" aria-label="${rep(p)} ${t('参考帧','reference frame')}" min="0" max="${r.seed.frames-1}" value="${p.start_frame}" disabled></label><div class="action-row"><button class="button small" id="mr-prev-${k}" aria-label="${rep(p)} ${t('前一帧','previous frame')}">−1 ${t('帧','frame')}</button><button class="button small" id="mr-next-${k}" aria-label="${rep(p)} ${t('后一帧','next frame')}">+1 ${t('帧','frame')}</button></div>${cross?'':`<label class="mr-confirm"><input id="mr-confirm-${k}" type="checkbox" disabled> ${t('已确认这一侧的参考位置','I checked this reference position')}</label>`}<div id="mr-angles-${k}" class="mr-angle-readout">${t('角度按已保存结果显示；缺测留空','Saved angle estimates; missing values stay blank')}</div></details>`;
}
function playbackControls(){return `<div class="sync-controls" translate="no"><div class="action-row"><button class="button orange small" id="sync-play" disabled>${t('同步慢放','Play together')}</button><button class="button small" id="sync-restart">${t('起点','Start')}</button><select id="sync-rate" aria-label="${t('同步播放速度','Replay speed')}"><option value=".25">0.25×</option><option value=".5" selected>0.5×</option><option value="1">1×</option></select><b id="sync-position">0%</b></div><div class="mr-progress-row"><input id="sync-progress" type="range" min="0" max="1000" value="0" aria-label="${t('同步进度','Progress')}"></div><div class="mr-path-controls" role="group" aria-label="${t('视频图层','Video layers')}"><button type="button" class="chip layer-path" id="mr-show-path" aria-pressed="true">${t('轨迹画线','Path line')}</button><button type="button" class="chip layer-pose" id="mr-show-pose" aria-pressed="true">${t('关节骨架','Skeleton')}</button><div class="legend motion-legend"><span><i aria-hidden="true" class="path-up"></i>${t('上行','Up')}</span><span><i aria-hidden="true" class="path-down"></i>${t('下行','Down')}</span></div></div><p id="mr-replay-note" class="chart-caption" hidden></p></div>`;}
function controls(){return `<details class="review-section mr-controls" id="mr-controls" translate="no"><summary>${t('保存对比位置与训练意图','Save reference positions and intent')}</summary><div class="review-section-body"><p>${t('默认位置是算法识别的向心起点。深蹲底部可能更早；分别微调两侧，再确认它们处于你想比较的同一阶段。','References start at detected lift boundaries. A squat bottom may occur earlier. Adjust both frames and check that they match the phase you want to compare.')}</p>
 <label class="mr-stage">${t('我在对比','Comparison phase')} <select id="mr-stage"><option value="ascent_start">${t('向心起点附近','Near lift start')}</option><option value="bottom">${t('深蹲底部（手动选择）','Squat bottom (manually selected)')}</option><option value="manual">${t('其他同一阶段（手动选择）','Another matching phase (manual)')}</option></select></label>

 <div id="mr-joint-facts">${t("正在读取所选动作指标…","Loading selected rep metrics…")}</div><p class="mr-story" id="mr-story" role="status">${t('正在读取已保存的对比位置…','Loading saved references…')}</p>
 <label class="mr-intent">${t('这两次，你有意改变幅度或停顿／节奏吗？','Did you intentionally change depth, pauses or tempo?')}<select id="mr-intent"><option value="unknown">${t('不确定 / 暂未记录','Unsure / not recorded')}</option><option value="same">${t('没有，计划保持相同','No, I intended to keep them the same')}</option><option value="changed">${t('有，这是有意变化','Yes, I changed them intentionally')}</option></select></label>
 <div class="action-row"><button class="button small" id="mr-view-references" disabled>${t('查看两侧参考帧','Show reference frames')}</button><button class="button small dark" id="mr-save" disabled>${t('保存对比位置与意图','Save references and intent')}</button><span id="mr-save-status" role="status"></span></div><p class="chart-caption">${t('参考帧用于暂停核对。同步慢放从动作起点播放。','Use the references to inspect a paused frame. Synchronized replay starts at the beginning of the rep.')}</p></div></details>`;}
async function bind(records,phases,{windows,ascentOnly}){
 dispose();const guard=epoch,sameRecord=records[0].id===records[1].id;
 const videos=[$('compare-video-a'),$('compare-video-b')],root=$('mr-controls'),host=root||$('sync-play');
 if(!host||videos.some(v=>!v))return;
 let disposed=false,playing=false,starting=false,playSerial=0,progress=0,raf=0,m=null,saving=false,dirty=false,readyToPlay=false;
 let referenceView=false,primeTimer=null;
 const poses=[null,null],fpsList=records.map(x=>x.analysis.fps),frames=[phases[0].start_frame,phases[1].start_frame],confirmed=[false,false],timers=[null,null];
 const timeline=replayTimeline(windows,fpsList);
 const cursors=windows.map(w=>w.from),finished=[false,false];
 const trails=videos.map((_,k)=>{
  const layer=$('mr-trail-'+k);
  return {layer,draw:C.videoTrail(records[k],layer),selection:{key:'rep-'+phases[k].rep_number,phases:windows[k].phases}};
 });
 const pathToggle=$('mr-show-path'),poseToggle=$('mr-show-pose'),frameRequests=[null,null],presented=[null,null],stillRequests=[null,null];
 const alive=()=>!disposed&&guard===epoch&&host.isConnected;
 const partAtFrame=(k,f)=>timeline.parts.find(part=>f<part.to[k])||timeline.parts.at(-1);
 function frameAt(k){
  const elapsed=progress*timeline.duration;
  const part=timeline.parts.find(p=>elapsed<p.offset+p.length)||timeline.parts.at(-1);
  return Math.round(part.from[k]+(part.to[k]-part.from[k])*(elapsed-part.offset)/part.length);
 }
 function offsetAt(k,frame){
  const part=partAtFrame(k,frame);
  const span=Math.max(1,part.to[k]-part.from[k]);
  return part.offset+(frame-part.from[k])*part.length/span;
 }
 const timeAt=k=>(frameAt(k)+.001)/fpsList[k];
 const playButton=$('sync-play');
 function setPlayState(){
  playButton.disabled=!readyToPlay;
  playButton.textContent=playing?t('暂停','Pause'):starting?t('准备视频…','Preparing videos…'):
   !referenceView&&progress===1?t('再播一遍','Replay'):t('同步慢放','Play together');
  playButton.setAttribute('aria-busy',String(starting));
 }
 function align(video,k){
  if(!video.readyState||video.seeking)return false;
  const at=timeAt(k);
  if(Math.abs(video.currentTime-at)<=.5/fpsList[k])return video.readyState>=2;
  if($('mr-still-'+k).hidden)paint(k,null);
  video.currentTime=at;
  return false;
 }
 function cancelPrime(){clearTimeout(primeTimer);primeTimer=null;}
 function schedulePrime(){
  cancelPrime();
  if(referenceView||progress===1||videos.some(v=>v.error))return;
  primeTimer=setTimeout(()=>{
   primeTimer=null;
   if(alive()&&!playing&&!starting)videos.forEach(prime);
  },180);
 }
 function prime(video,k){if(!$('mr-still-'+k).hidden)align(video,k);}
 function stopFrameUpdates(){
  videos.forEach((video,k)=>{
   if(frameRequests[k]!==null)video.cancelVideoFrameCallback?.(frameRequests[k]);
   frameRequests[k]=null;
  });
 }
 function pause(){playSerial++;starting=false;playing=false;cancelPrime();cancelAnimationFrame(raf);stopFrameUpdates();videos.forEach(v=>v.pause());if(alive())setPlayState();}
 cleanup=()=>{disposed=true;pause();timers.forEach(clearTimeout);videos.forEach(v=>{v.removeAttribute('src');v.load();});};
 function angles(k,f){
  const pose=poses[k];
  const found=window.OpenVBTPose.selectFrame(pose,f);
  const a=found?.reason==='temporal_unstable'?null:found?.angles;
  const readout=$('mr-angles-'+k);
  if(readout)readout.textContent=t('自动估计 · 未核对 · ','Automatic · unchecked · ')+(a?`${t('膝屈曲估计','Est. knee flexion')} ${num(a.knee_flexion,0)}° · ${t('躯干倾角','Torso tilt')} ${num(a.torso_inclination,0)}° · ${t('采样帧','sample')} F${found.frame}`:t('本位置角度不可用；仍可看原片','Angles unavailable here; review the original video'));
  $('mr-skeleton-'+k).innerHTML=window.OpenVBTPose.skeletonMarkup(pose,found);
 }
 function paint(k,frame){
  presented[k]=frame;
  const {layer,draw,selection}=trails[k],skeleton=$('mr-skeleton-'+k);
  const valid=frame!==null&&frame>=0&&frame<records[k].seed.frames;
  const pathOn=pathToggle?.getAttribute('aria-pressed')==='true';
  const poseOn=poseToggle?.getAttribute('aria-pressed')==='true';
  const path=valid&&pathOn&&frame>=windows[k].from&&frame<=windows[k].to;
  layer.toggleAttribute('hidden',!path);
  skeleton.style.visibility=valid&&poseOn?'':'hidden';
  if(!valid)return;
  $('mr-frame-'+k).textContent=`F${frame}`;
  if(path)draw(selection,frame,windows[k].from);
  angles(k,frame);
 }
 function presentVideo(video,k,frame){
  if(frame<cursors[k]||finished[k])return;
  const last=windows[k].to;
  cursors[k]=Math.min(frame,last);
  if(frame<=last){$('mr-still-'+k).hidden=true;paint(k,frame);}
  if(frame>=last){
   finished[k]=true;video.pause();
  }
 }
 function watchVideoFrame(video,k){
  const onFrame=(_,meta)=>{
   if(!alive()||!playing)return;
   presentVideo(video,k,Math.round(meta.mediaTime*fpsList[k]));
   frameRequests[k]=finished[k]?null:video.requestVideoFrameCallback(onFrame);
  };
  if(video.requestVideoFrameCallback)frameRequests[k]=video.requestVideoFrameCallback(onFrame);
 }
 function showStill(k,frame,force){
  const still=$('mr-still-'+k);
  if(still.dataset.frame===String(frame)&&still.complete&&still.naturalWidth){
   clearTimeout(timers[k]);stillRequests[k]=null;still.hidden=false;paint(k,frame);return;
  }
  if(stillRequests[k]?.frame===frame)return;
  const request={frame};stillRequests[k]=request;
  clearTimeout(timers[k]);
  timers[k]=setTimeout(async()=>{
   if(!alive()||playing||stillRequests[k]!==request)return;
   const url=image(records[k],frame);
   // A matching decoded image and its overlay become visible in the same paint.
   const next=still.getAttribute('src')===url?still:still.cloneNode(false);
   if(next!==still)next.src=url;
   try{await next.decode();}catch(_){if(stillRequests[k]===request)stillRequests[k]=null;return;}
   if(!alive()||playing||stillRequests[k]!==request)return;
   next.dataset.frame=String(frame);next.hidden=false;stillRequests[k]=null;
   if(next!==still)still.replaceWith(next);
   paint(k,frame);
   if(!referenceView&&!starting&&progress<1&&primeTimer===null)prime(videos[k],k);
  },force?0:90);
 }
 function showPosition(){
  $('sync-progress').value=progress===1?1000:Math.min(999,Math.round(progress*1000));
  $('sync-position').textContent=referenceView?t('参考帧','Reference'):Math.floor(progress*100)+'%';
 }
 function showPaused(force=false){
  showPosition();setPlayState();
  videos.forEach((_,k)=>showStill(k,referenceView?frames[k]:frameAt(k),force));
  schedulePrime();
 }
 function showReferences(force=true){
  pause();referenceView=true;progress=0;showPaused(force);
 }
 function story(){
  if(!m||!alive()||!root)return;
  const ok=confirmed.every(Boolean),intent=$('mr-intent').value;
  let text=ok?t('两侧参考位置已由你确认。','You confirmed both reference positions.'):t('参考位置尚未全部确认，先看画面，不判断深度变化。','Check both reference positions before interpreting depth changes.');
  text+=' '+summary({...m,intent});
  if(m.metric_quality==='ready'&&m.deltas)text+=` ${t('向心均速差','Mean speed difference')} ${m.deltas.speed_m_s>0?'+':''}${num(m.deltas.speed_m_s,3)} m/s；${t('杠铃行程差','Bar travel difference')} ${m.deltas.rom_m>0?'+':''}${num(m.deltas.rom_m*1000,0)} mm。`;
  text+=' '+t('行程差不直接代表蹲深变化，也不单独证明疲劳。','Travel difference alone does not establish squat-depth change or fatigue.');
  $('mr-story').textContent=text;
  $('mr-save').disabled=saving||!dirty;
 }
 function changed(){if(!sameRecord)return;dirty=true;$('mr-save-status').textContent=t('有未保存的调整','Unsaved changes');story();}
 function adjust(k,value,immediate=true){
  if(saving)return;
  const minF=m?m.pair[k].min_frame:windows[k].from;
  const maxF=m?m.pair[k].max_frame:windows[k].to;
  frames[k]=Math.max(minF,Math.min(maxF,Math.round(value)));
  if(sameRecord&&$('mr-confirm-'+k)){confirmed[k]=false;$('mr-confirm-'+k).checked=false;}
  $('mr-frame-range-'+k).value=frames[k];changed();showReferences(immediate);
 }
 try{
  if(sameRecord&&root){
   const r=records[0];
   const response=await C.api(`/api/movement-review/${r.id}?a=${phases[0].start_frame}&b=${phases[1].start_frame}`);if(!alive())return;m=response.review;
   if(m.status!=='ready')throw new Error(t('本组没有可用的动作对比','Rep comparison unavailable'));
   frames.splice(0,2,...m.frames);confirmed.splice(0,2,...m.confirmed);
   $('mr-stage').value=m.stage;$('mr-intent').value=m.intent;
   if(r.metadata.exercise!=='squat')$('mr-stage').querySelector('[value="bottom"]').disabled=true;
   $('mr-joint-facts').innerHTML=metrics(m);
   for(let k=0;k<2;k++){
    const slider=$('mr-frame-range-'+k);slider.min=m.pair[k].min_frame;slider.max=m.pair[k].max_frame;slider.value=frames[k];slider.disabled=false;
    slider.oninput=()=>adjust(k,Number(slider.value),false);$('mr-prev-'+k).onclick=()=>adjust(k,frames[k]-1);$('mr-next-'+k).onclick=()=>adjust(k,frames[k]+1);
    const check=$('mr-confirm-'+k);if(check){check.disabled=false;check.checked=confirmed[k];check.onchange=()=>{confirmed[k]=check.checked;showReferences();changed();};}
   }
   $('mr-stage').onchange=()=>{confirmed.fill(false);for(let k=0;k<2;k++){if($('mr-confirm-'+k))$('mr-confirm-'+k).checked=false;}showReferences();changed();};
   $('mr-view-references').disabled=false;
   $('mr-view-references').onclick=()=>showReferences();
   $('mr-intent').onchange=changed;
   $('mr-save-status').textContent=m.saved?t('已恢复本机保存的对比','Restored saved comparison'):t('尚未保存手动对比','No manual comparison saved');
   $('mr-save').onclick=async()=>{
    if(saving)return;saving=true;pause();story();
    const edits=[...document.querySelectorAll('.mr-frame-tools input,.mr-frame-tools button,#mr-stage,#mr-intent')];edits.forEach(e=>e.disabled=true);
    try{
     const res=await C.api('/api/movement-review/'+r.id,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({source_revision:m.source_revision,starts:phases.map(p=>p.start_frame),frames:[...frames],confirmed:[...confirmed],stage:$('mr-stage').value,intent:$('mr-intent').value})});
     C.invalidate(r.id);if(!alive())return;m=res.review;dirty=false;$('mr-save-status').textContent=t('已保存到本机，原始分析未改变','Saved locally.');
    }catch(e){if(alive())C.toast(e.message);}finally{saving=false;if(alive()){edits.forEach(e=>e.disabled=false);story();}}
   };
  }else{
   for(let k=0;k<2;k++){
    const slider=$('mr-frame-range-'+k);
    if(slider){slider.min=windows[k].from;slider.max=windows[k].to;slider.value=frames[k];slider.disabled=false;slider.oninput=()=>adjust(k,Number(slider.value),false);}
    if($('mr-prev-'+k))$('mr-prev-'+k).onclick=()=>adjust(k,frames[k]-1);
    if($('mr-next-'+k))$('mr-next-'+k).onclick=()=>adjust(k,frames[k]+1);
   }
  }
  readyToPlay=true;
  const partial=phases.filter((_,k)=>windows[k].phases.length===1).map(rep);
  if(ascentOnly||partial.length){
   const note=$('mr-replay-note');
   note.hidden=false;
   note.textContent=ascentOnly
    ?t('两段的上下行阶段不匹配，当前同步举起阶段。','The movement phases differ. Syncing the lifting phase.')
    :t(`${partial.join('、')}的下行未识别，回放覆盖已识别的上行。`,`Descent was not detected for ${partial.join(', ')}. Replay shows the detected lift.`);
  }
  function applyRates(offsets){
   const speed=Number($('sync-rate').value),behind=Math.min(...offsets);
   videos.forEach((video,k)=>{
    if(finished[k])return;
    const part=partAtFrame(k,cursors[k]);
    // Slow the leading side gently; seeking during playback can skip or repeat frames.
    const lead=offsets[k]-behind;
    const correction=Math.max(.8,1-Math.max(0,lead-.05)/.65);
    const rate=Math.max(.0625,speed*part.own[k]/part.length*correction);
    if(Math.abs(video.playbackRate-rate)>.003)video.playbackRate=rate;
   });
  }
  function tick(){
   if(!alive()||!playing)return;
   videos.forEach((v,k)=>{
    if(v.ended)finished[k]=true;
    else if(!v.requestVideoFrameCallback&&!v.seeking&&v.readyState>=2)presentVideo(v,k,Math.floor(v.currentTime*fpsList[k]+1e-4));
   });
   if(finished.every(Boolean)){
    progress=1;pause();showPosition();
    windows.forEach((w,k)=>{if(presented[k]!==w.to)showStill(k,w.to,true);});
    return;
   }
   const offsets=cursors.map((frame,k)=>offsetAt(k,frame));
   progress=Math.max(progress,Math.min(...offsets)/timeline.duration);
   showPosition();applyRates(offsets);
   raf=requestAnimationFrame(tick);
  }
  playButton.onclick=async()=>{
   if(playing){pause();return;}
   if(starting){pause();showPaused(true);return;}
   if(referenceView||progress===1){referenceView=false;progress=0;showPosition();}
   starting=true;const attempt=++playSerial;setPlayState();cancelPrime();
   const pending=()=>alive()&&attempt===playSerial;
   const failure=()=>{pause();showPaused(true);C.toast(t('视频暂时无法同步播放，可拖动进度看画面','Videos could not play together. Scrub to review frames.'));};
   const deadline=performance.now()+30000;
   while(!videos.map(align).every(Boolean)){
    if(videos.some(v=>v.error)||performance.now()>=deadline){failure();return;}
    await new Promise(resolve=>setTimeout(resolve,50));
    if(!pending())return;
   }
   finished.fill(false);cursors.splice(0,2,...windows.map((_,k)=>frameAt(k)));
   videos.forEach(v=>{v.muted=true;});
   applyRates([0,0]);
   let timeout;
   try{
    await Promise.race([
     Promise.all(videos.map(v=>v.play())),
     new Promise((_,reject)=>{timeout=setTimeout(reject,Math.max(0,deadline-performance.now()));})
    ]);
   }catch(_){if(pending())failure();return;}
   finally{clearTimeout(timeout);}
   if(!pending())return;
   starting=false;playing=true;setPlayState();
   videos.forEach((video,k)=>{clearTimeout(timers[k]);stillRequests[k]=null;watchVideoFrame(video,k);});
   raf=requestAnimationFrame(tick);
  };
  setPlayState();
  for(const btn of [pathToggle,poseToggle]){
   if(btn)btn.onclick=()=>{btn.setAttribute('aria-pressed',String(btn.getAttribute('aria-pressed')!=='true'));presented.forEach((frame,k)=>paint(k,frame));};
  }
  $('sync-progress').oninput=e=>{pause();referenceView=false;progress=Number(e.target.value)/1000;showPaused();};
  $('sync-restart').onclick=()=>{pause();referenceView=false;progress=0;showPaused(true);};
  videos.forEach((v,k)=>{
   const prepare=()=>{if(alive()&&readyToPlay&&!playing&&!starting&&!referenceView&&progress<1&&primeTimer===null)prime(v,k);};
   v.addEventListener('loadedmetadata',prepare);
   v.addEventListener('seeked',prepare);
   v.addEventListener('error',()=>{if(alive()){pause();showPaused(true);C.toast(t('视频无法播放，可查看参考截图和指标','Video cannot play; reference images and metrics remain available.'));}});
  });
  story();showPaused(true);
  const loadPose=(rec,idxs)=>C.api('/api/pose/'+rec.id).then(s=>{if(alive()&&s.status==='done'){idxs.forEach(k=>{poses[k]=s.result;paint(k,presented[k]);});}}).catch(()=>{});
  if(sameRecord)loadPose(records[0],[0,1]);
  else{loadPose(records[0],[0]);loadPose(records[1],[1]);}
 }catch(e){if(alive()){if($('mr-story'))$('mr-story').textContent=e.message;C.toast(e.message);}}
}
document.addEventListener('click',e=>{if(!e.target.closest('[data-mr-open]')||!C)return;const r=C.current(),m=r?.review?.movement;if(m?.status==='ready')C.compare(r,m.pair[0],m.pair[1]);});
window.OpenVBTMovement={configure:c=>C=c,card,player,replayPlan,playbackControls,controls,bind,dispose};
})();
