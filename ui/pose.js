/* Read pose landmarks and barbell+joint mechanics independently of raw VBT metrics. */
(()=>{
'use strict';
let C,token=0,timer,record,result,lastFrame=0,selectedRep='all';
const $=id=>document.getElementById(id),en=()=>document.documentElement.lang.startsWith('en'),t=(zh,eng)=>en()?eng:zh;
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const angleKeys=['knee_flexion','hip_interior','torso_inclination'];
const angleLabel=()=>[t('膝屈曲','Knee bend'),t('髋夹角','Hip angle'),t('躯干倾角','Torso tilt')];
const degrees=value=>Number.isFinite(value)?Math.round(value)+'°':'—';

function selectFrame(pose,frame){
 if(!pose)return null;
 const near=pose.frames?.reduce((a,b)=>!a||Math.abs(b.frame-frame)<Math.abs(a.frame-frame)?b:a,null);
 return near&&Math.abs(near.frame-frame)<=Math.max(0,(pose.step||1)/2)?near:null;
}
function dispose(){
 token++;clearTimeout(timer);record=null;result=null;selectedRep='all';
}
function setSelectedRep(rep){
 const next=rep==='all'||rep==null?'all':Number(rep);
 if(next===selectedRep)return;
 selectedRep=next;
 if(result&&$('pose-summary'))renderSummary(false);
}
function mount(r){
 dispose();record=r;lastFrame=Number($('current-frame')?.textContent)||0;
 const guard=token,stage=$('review-video')?.parentElement;
 if(stage)stage.insertAdjacentHTML('beforeend',`<svg id="pose-overlay" viewBox="0 0 ${r.seed.width} ${r.seed.height}" aria-hidden="true" hidden></svg>`);
 const button=$('pose-visible');
 if(button)button.onclick=()=>{
  button.setAttribute('aria-pressed',String(button.getAttribute('aria-pressed')!=='true'));
  update(lastFrame);
 };
 $('pose-slot').innerHTML=`<section class="panel analysis-panel pose-results"><h2>${t('动作技术分析','Movement mechanics')}</h2><p id="pose-status" role="status">${t('正在读取…','Loading…')}</p><div id="pose-summary"></div></section>`;
 $('pose-summary').onclick=e=>{
  const target=e.target.closest('[data-pose-seek]');
  if(target){
   const btn=$('pose-visible');
   if(btn&&!btn.disabled&&btn.getAttribute('aria-pressed')==='false')btn.click();
   $('review-video')?.pause();
   C.seek(Number(target.dataset.poseSeek),target.dataset.poseRep?Number(target.dataset.poseRep):null);
  }
 };
 load(r,guard);
}
async function load(r,guard){
 try{
  const state=await C.api('/api/pose/'+r.id);
  if(guard!==token)return;
  const status=$('pose-status'),layer=$('pose-visible');
  if(['queued','running'].includes(state.status)){
   status.textContent=t('正在分析骨架与角度','Analyzing skeleton and angles')+' · '+Math.round((state.progress||0)*100)+'%';
   timer=setTimeout(()=>load(r,guard),1100);
   return;
  }
  if(state.status==='done'){
   result=state.result;
   if(layer){
    const visible=jointFilter(result);
    layer.disabled=!result.frames.some(frame=>frame.reason!=='temporal_unstable'&&frame.points.some((p,i)=>p&&visible(i)));
   }
   renderSummary();
   document.dispatchEvent(new CustomEvent('openvbt-pose-loaded',{detail:{id:r.id}}));
   return;
  }
  status.textContent=state.status==='error'
   ?t('这段视频未能生成骨架。用侧面拍摄，让训练者全身入镜后可重新导入。','Pose analysis was unavailable. Try importing a side view with the lifter fully visible.')
   :t('这条记录没有保存角度。新导入的视频会自动分析。','This record has no saved angles. New imports are analyzed automatically.');
 }catch(e){
  if(guard===token)$('pose-status').textContent=t('角度读取失败。','Could not load the angles.');
 }
}
function fmtSignedCm(v,signed=true,prefixPos='',prefixNeg=''){
 if(!Number.isFinite(v))return '—';
 if(!signed)return `${Math.abs(v).toFixed(1)} cm`;
 if(prefixPos||prefixNeg){
  if(Math.abs(v)<1.5)return t('足中','Mid');
  return (v>0?prefixPos:prefixNeg)+` ${Math.abs(v).toFixed(1)} cm`;
 }
 return `${v>=0?'+':''}${v.toFixed(1)} cm`;
}
function fmtMechCell(col,row,ex){
 const v=row?.metrics?.[col.key];
 if(!Number.isFinite(v))return '—';
 if(col.key==='depth_cm')return (v>=0?'+':'')+v.toFixed(1)+' cm';
 if(col.key==='ascent_lean_delta_deg'||col.key==='hip_shoot_deg')return (v>=0?'+':'')+Math.round(v)+'°';
 if(col.key==='midfoot_offset_cm'||col.key==='setup_midfoot_cm'){
  return fmtSignedCm(v,row.midfoot_signed,t('前','+'),t('后','-'));
 }
 if(col.key==='touch_to_shoulder_cm'){
  if(!row.touch_signed)return Math.abs(v).toFixed(1)+' cm';
  return `${v>=0?'+':''}${v.toFixed(1)} cm`;
 }
 if(col.key==='rom_cm'){
  const mark=ex==='row'&&row.elbow_past_torso===true?' ✓':'';
  return `${v.toFixed(0)} cm${mark}`;
 }
 if(col.unit==='°')return Math.round(v)+'°';
 return `${v.toFixed(1)} ${col.unit||''}`.trim();
}
function isFlaggedCell(col,row){
 const flags=row?.flags||[];
 if(col.key==='depth_cm'&&flags.includes('high_depth'))return true;
 if(col.key==='ascent_lean_delta_deg'&&flags.includes('good_morning'))return true;
 if(col.key==='midfoot_offset_cm'&&flags.includes('midfoot_drift'))return true;
 if(col.key==='hip_shoot_deg'&&flags.includes('hip_shoot'))return true;
 if(col.key==='lockout_hip_deg'&&(flags.includes('soft_lockout')||flags.includes('hyperextend')))return true;
 if(col.key==='forearm_tilt_deg'&&flags.includes('forearm_skew'))return true;
 if(col.key==='torso_swing_deg'&&flags.includes('torso_swing'))return true;
 return false;
}
function renderSummary(refreshBrief=true){
 const {summary,frames,mechanics:mech}=result;
 const pct=Math.round((summary?.coverage||0)*100);
 const sideCode=mech?.side??summary?.side;
 const body=sideCode==='left'?t('身体左侧','Left side'):t('身体右侧','Right side');
 const status=$('pose-status');
 const useMech=mech?.status==='ready'&&Array.isArray(mech.columns)&&mech.columns.length===3&&Array.isArray(mech.repetitions)&&mech.repetitions.length>0;

 if(mech?.status==='view_unsuitable'){
  status.textContent=t('非正侧面拍摄，暂不做技术判读；可查看参考骨架','Non-side camera angle; mechanics checks disabled');
 }else if(useMech){
  const activeCount=frames.filter(f=>f.points?.some(Boolean)).length;
  const posePct=Math.round(activeCount/Math.max(1,frames.length)*100);
  status.textContent=body+' · '+t(`${posePct}% 采样画面检出关键点`,`Keypoints detected in ${posePct}% of sampled frames`)
   +(mech.midfoot_source?` · ${t(mech.midfoot_source==='foot'?'足中参考线已标定':'踝线参考已标定',mech.midfoot_source==='foot'?'Midfoot guide active':'Ankle guide active')}`:'');
 }else{
  status.textContent=summary.valid_frames
   ?body+' · '+t(`${pct}% 的采样画面可估算角度`,`Angles available in ${pct}% of sampled frames`)
   :t('关节遮挡或视角不足，暂时无法估算角度。','Angles are unavailable because of occlusion or camera angle.');
 }

 if(useMech){
  const sigs=(mech.signals||[]).map(sig=>`<button type="button" class="pose-sig ${esc(sig.tone||'cool')}" data-pose-seek="${sig.frame}" data-pose-rep="${sig.rep_number}">
   <div class="pose-sig-main">
    <div class="pose-sig-top"><span class="pose-sig-tag">${esc(en()?sig.label_en:sig.label_zh)}</span><span class="pose-sig-val">${esc(en()?sig.value_en:sig.value_zh)}</span></div>
    <div class="pose-sig-detail">${esc(en()?sig.detail_en:sig.detail_zh)}</div>
   </div>
   ${record.has_video?`<span class="pose-sig-go">F${sig.frame} ›</span>`:''}
  </button>`).join('');
  const cols=mech.columns;
  const rows=mech.repetitions;
  const labels=cols.map(c=>en()?c.en:c.zh);
  const header=labels.map(l=>`<th scope="col">${esc(l)}</th>`).join('');
  const repLabel=(row,compact=false,prefix='')=>{
   const name=t(`第 ${row.rep_number} 次`,`Rep ${row.rep_number}`);
   const text=prefix?`${prefix}·${row.rep_number}`:name;
   return Number.isInteger(row.ref_frame)&&record.has_video
    ?`<button type="button"${compact?' class="chip small"':''} data-pose-seek="${row.ref_frame}" data-pose-rep="${row.rep_number}" aria-label="${t('回看','Review')} ${name}">${text}<span aria-hidden="true"> ›</span></button>`
    :`<span class="pose-strip-plain">${text}</span>`;
  };
  const bodyRows=rows.map(row=>`<tr${selectedRep===row.rep_number?' class="is-selected"':''}><th scope="row">${repLabel(row)}</th>${cols.map(c=>`<td${isFlaggedCell(c,row)?' class="pose-flag-val"':''}>${esc(fmtMechCell(c,row,mech.exercise))}</td>`).join('')}</tr>`).join('');
  const firstRow=rows[0],lastRow=rows.at(-1);
  const activeRow=selectedRep==='all'?null:rows.find(row=>row.rep_number===selectedRep);
  let endpoints;
  if(rows.length<=1){
   endpoints=[[firstRow,'',Boolean(activeRow)]];
  }else if(activeRow&&activeRow.rep_number!==firstRow.rep_number){
   const tag=activeRow.rep_number===lastRow.rep_number?t('末次','Last'):t('当前','Active');
   endpoints=[[firstRow,t('首次','First'),false],[activeRow,tag,true]];
  }else{
   endpoints=[[firstRow,t('首次','First'),Boolean(activeRow&&activeRow.rep_number===firstRow.rep_number)],[lastRow,t('末次','Last'),false]];
  }
  const wasOpen=$('pose-summary')?.querySelector('.pose-table-disclosure')?.open===true;
  const summaryStrip=`<div class="pose-compact-strip">
   <div class="pose-strip-head"><span>${t('次数','Rep')}</span>${labels.map(l=>`<span>${esc(l)}</span>`).join('')}</div>
   ${endpoints.map(([row,label,hl])=>`<div class="pose-strip-item${hl?' is-selected':''}"><span class="pose-strip-tag">${repLabel(row,true,label)}</span>${cols.map(c=>`<b${isFlaggedCell(c,row)?' class="pose-flag-val"':''}>${esc(fmtMechCell(c,row,mech.exercise))}</b>`).join('')}</div>`).join('')}
  </div>`;
  const caption=t('以上指标由杠铃轨迹与关节位置联合计算，点击任意项可直跳对应视频帧。','Computed jointly from bar tracking and pose keypoints. Tap any row to jump to that frame.');
  $('pose-summary').innerHTML=`${sigs?`<div class="pose-signals">${sigs}</div>`:''}${summaryStrip}<details class="pose-table-disclosure"${wasOpen?' open':''}><summary>${t(`查看全部 ${rows.length} 次技术明细`,`View all ${rows.length} reps`)}</summary><div class="pose-table-wrap"><table class="pose-table"><thead><tr><th scope="col">${t('次数','Rep')}</th>${header}</tr></thead><tbody>${bodyRows}</tbody></table></div><p class="chart-caption">${caption}</p></details>`;
  if(refreshBrief)window.OpenVBTInsights?.updateBrief?.(record,result);
  update(lastFrame);
  return;
 }

 const rows=summary.repetitions??[];
 const hasReference=rows.some(row=>row.angles);
 const labels=angleLabel();
 const header=labels.map(label=>`<th scope="col">${label}</th>`).join('');
 const repLabel=(row,compact=false,prefix='')=>{
  const name=t(`第 ${row.rep_number} 次`,`Rep ${row.rep_number}`);
  const text=prefix?`${prefix}·${row.rep_number}`:name;
  return row.angles&&Number.isInteger(row.frame)&&record.has_video
   ?`<button type="button"${compact?' class="chip small"':''} data-pose-seek="${row.frame}" data-pose-rep="${row.rep_number}" aria-label="${t('回看','Review')} ${name}">${text}<span aria-hidden="true"> ›</span></button>`
   :`<span class="pose-strip-plain">${text}</span>`;
 };
 const bodyRows=rows.map(row=>`<tr${selectedRep===row.rep_number?' class="is-selected"':''}><th scope="row">${repLabel(row)}</th>${angleKeys.map(key=>`<td>${degrees(row.angles?.[key])}</td>`).join('')}</tr>`).join('');
 const first=frames.find(f=>f.angles);
 const caption=hasReference
  ?t('每次动作取一个稳定的参考画面估算角度。','Angles are estimated from one stable reference frame per rep.')+(record.has_video?t(' 点次数可跳到该帧查看骨架。',' Tap a rep to view its skeleton.'):'')
  :t('这组没有稳定的动作参考帧。','No stable reference frames were found for this set.');
 const firstRow=rows[0],lastRow=rows.at(-1);
 const activeRow=selectedRep==='all'?null:rows.find(row=>row.rep_number===selectedRep);
 let endpoints;
 if(rows.length<=1){
  endpoints=[[firstRow,'',Boolean(activeRow)]];
 }else if(activeRow&&activeRow.rep_number!==firstRow.rep_number){
  const tag=activeRow.rep_number===lastRow.rep_number?t('末次','Last'):t('当前','Active');
  endpoints=[[firstRow,t('首次','First'),false],[activeRow,tag,true]];
 }else{
  endpoints=[[firstRow,t('首次','First'),Boolean(activeRow&&activeRow.rep_number===firstRow.rep_number)],[lastRow,t('末次','Last'),false]];
 }
 const deltaNote=(row,key)=>{
  if(!firstRow?.angles||!row?.angles||row.rep_number===firstRow.rep_number)return '';
  const base=firstRow.angles[key],cur=row.angles[key];
  if(!Number.isFinite(base)||!Number.isFinite(cur))return '';
  const d=Math.round(cur)-Math.round(base);
  if(Math.abs(d)<2)return '';
  return `<small class="pose-delta">${d>0?'+'+d:d}°</small>`;
 };
 const wasOpen=$('pose-summary')?.querySelector('.pose-table-disclosure')?.open===true;
 const summaryStrip=hasReference?`<div class="pose-compact-strip">
  <div class="pose-strip-head"><span>${t('参考动作','Ref')}</span>${labels.map(l=>`<span>${l}</span>`).join('')}</div>
  ${endpoints.map(([row,label,hl])=>
   `<div class="pose-strip-item${hl?' is-selected':''}"><span class="pose-strip-tag">${repLabel(row,true,label)}</span>${angleKeys.map(key=>`<b>${degrees(row.angles?.[key])}${hl?deltaNote(row,key):''}</b>`).join('')}</div>`
  ).join('')}</div>`:'';

 $('pose-summary').innerHTML=rows.length
  ?`${summaryStrip}<details class="pose-table-disclosure"${wasOpen?' open':''}><summary>${t(`查看全部 ${rows.length} 次角度明细`,`View all ${rows.length} reps`)}</summary><div class="pose-table-wrap"><table class="pose-table"><thead><tr><th scope="col">${t('次数','Rep')}</th>${header}</tr></thead><tbody>${bodyRows}</tbody></table></div><p class="chart-caption">${caption}</p></details>`
  :first&&record.has_video?`<button class="button small" type="button" data-pose-seek="${first.frame}">${t('查看可估算角度的画面','View a frame with angles')}</button>`:'';
 if(refreshBrief)window.OpenVBTInsights?.updateBrief?.(record,result);
 update(lastFrame);
}
function jointFilter(pose){
 const mech=pose?.mechanics;
 const validBench=mech?.exercise==='bench'&&mech?.status==='ready';
 const side=pose?.options?.view==='other'||(!validBench&&pose?.summary?.valid_frames===0)
  ?null
  :(mech?.side??pose?.summary?.side??pose?.side);
 const parity=side==='left'?1:side==='right'?0:null;
 return i=>parity===null||(i>=11&&i<33&&i%2===parity);
}
function skeletonMarkup(pose,frame,{joints=false}={}){
 if(!pose||!frame||frame.reason==='temporal_unstable')return '';
 const {points}=frame,{width,height,connections=[]}=pose;
 const visible=jointFilter(pose);
 const color=i=>i%2?'#78f0cb':'#ffb354';
 let markup='';
 const mf=pose?.mechanics?.midfoot_x_norm;
 if(Number.isFinite(mf)){
  const mx=(mf*width).toFixed(1),numX=Number(mx);
  markup+=`<line x1="${mx}" y1="0" x2="${mx}" y2="${height}" stroke="#ffe08a" stroke-width="2" stroke-dasharray="10 7" opacity="0.72"/><polygon points="${mx},${Math.max(0,height-14).toFixed(1)} ${(numX-7).toFixed(1)},${height} ${(numX+7).toFixed(1)},${height}" fill="#ffe08a" opacity="0.88"/>`;
 }
 for(const [i,j] of connections){
  const p=points[i],q=points[j];
  if(p&&q&&visible(i)&&visible(j))markup+=`<line x1="${p[0]*width}" y1="${p[1]*height}" x2="${q[0]*width}" y2="${q[1]*height}" stroke="${color(i)}"/>`;
 }
 if(joints)for(let i=11;i<33;i++){
  const p=points[i];
  if(p&&visible(i))markup+=`<circle cx="${p[0]*width}" cy="${p[1]*height}" r="4" fill="${color(i)}"/>`;
 }
 return markup;
}
function benchAngles(pose,frameObj){
 if(!frameObj||!frameObj.points||frameObj.reason==='temporal_unstable')return null;
 const side=(pose?.mechanics?.side??pose?.side)==='right'?'right':'left';
 const [shI,elI,wrI]=side==='right'?[12,14,16]:[11,13,15];
 const sh=frameObj.points[shI],el=frameObj.points[elI],wr=frameObj.points[wrI];
 if(!sh||!el||!wr)return null;
 const w=pose.width||1,h=pose.height||1;
 const sx=sh[0]*w,sy=sh[1]*h,ex=el[0]*w,ey=el[1]*h,wx=wr[0]*w,wy=wr[1]*h;
 const ux=sx-ex,uy=sy-ey,vx=wx-ex,vy=wy-ey;
 const den=Math.hypot(ux,uy)*Math.hypot(vx,vy);
 if(den<1e-6)return null;
 const elbowDeg=Math.acos(Math.max(-1,Math.min(1,(ux*vx+uy*vy)/den)))*180/Math.PI;
 const tiltDeg=Math.atan2(Math.abs(wx-ex),Math.max(1e-6,Math.abs(wy-ey)))*180/Math.PI;
 return {elbowDeg,tiltDeg};
}
function frameMidfootCm(pose,frame){
 const mf=pose?.mechanics?.midfoot_x_norm,a=record?.analysis,mpp=a?.meters_per_pixel_h;
 if(!Number.isFinite(mf)||!a?.frame_indices?.length||!Number.isFinite(mpp)||mpp<=0)return null;
 let pt=null;
 for(const d of [0,1,-1,2,-2]){
  const idx=a.frame_indices.indexOf(frame+d);
  if(idx>=0&&a.bar_path?.[idx]&&Number.isFinite(a.bar_path[idx][0])){pt=a.bar_path[idx];break;}
 }
 if(!pt)return null;
 const barX=pt[0]/mpp,mfX=mf*(pose.width||1),facing=pose.mechanics?.facing;
 const raw=(barX-mfX)*mpp*100;
 return facing?raw*facing:Math.abs(raw);
}
function update(frame){
 lastFrame=Number(frame)||0;
 if(!result||!record?.has_video)return;
 const f=selectFrame(result,lastFrame);
 const mech=result.mechanics;
 const live=$('pose-live'),hudAngles=$('hud-angles');
 const isBench=mech?.exercise==='bench';
 if(isBench){
  const ba=benchAngles(result,f);
  if(live){
   live.hidden=false;
   live.textContent=ba
    ?`${t('肘角','Elbow')} ${Math.round(ba.elbowDeg)}° · ${t('小臂偏垂','Forearm tilt')} ${Math.round(ba.tiltDeg)}°`
    :t('当前画面角度不可用','Angles unavailable for this frame');
  }
  if(hudAngles){
   if(ba){hudAngles.hidden=false;hudAngles.textContent=`${t('肘','E')}${Math.round(ba.elbowDeg)}° ${t('斜','T')}${Math.round(ba.tiltDeg)}°`;}
   else hudAngles.hidden=true;
  }
 }else{
  const mfCm=frameMidfootCm(result,lastFrame);
  const mfText=Number.isFinite(mfCm)?` · ${t('足中','Mid')} ${fmtSignedCm(mfCm,Boolean(mech?.facing),t('前','+'),t('后','-'))}`:'';
  if(live){
   live.hidden=false;
   live.textContent=f?.angles
    ?angleLabel().map((label,i)=>label+' '+degrees(f.angles[angleKeys[i]])).join(' · ')+mfText
    :t('当前画面角度不可用','Angles unavailable for this frame');
  }
  if(hudAngles){
   const shortLabels=[t('膝','K'),t('髋','H'),t('躯','T')];
   if(f?.angles){
    hudAngles.hidden=false;
    hudAngles.textContent=shortLabels.map((l,i)=>l+degrees(f.angles[angleKeys[i]])).join(' ');
   }else hudAngles.hidden=true;
  }
 }
 const overlay=$('pose-overlay');
 if(!overlay)return;
 const hide=$('pose-visible')?.getAttribute('aria-pressed')!=='true'||!f||f.reason==='temporal_unstable';
 overlay.toggleAttribute('hidden',hide);
 overlay.innerHTML=hide?'':skeletonMarkup(result,f,{joints:true});
}
function anglesAt(frame){
 if(!result)return null;
 const f=selectFrame(result,Number(frame)||0);
 if(!f||f.reason==='temporal_unstable'||!f.angles)return null;
 return f.angles;
}
function stickingHint(frame,repNumber){
 if(!result)return null;
 const fNum=Number(frame);
 const f=selectFrame(result,fNum);
 const mech=result.mechanics;
 if(!f||f.reason==='temporal_unstable')return null;
 if(mech?.exercise==='bench'){
  const ba=benchAngles(result,f);
  if(!ba)return null;
  return t(`肘 ${Math.round(ba.elbowDeg)}° · 小臂偏垂 ${Math.round(ba.tiltDeg)}°`,`Elbow ${Math.round(ba.elbowDeg)}° · Tilt ${Math.round(ba.tiltDeg)}°`);
 }
 if(!f.angles)return null;
 const torso=Math.round(f.angles.torso_inclination);
 const repRow=mech?.status==='ready'&&repNumber!=null?mech.repetitions?.find(r=>r.rep_number===Number(repNumber)):null;
 if(mech?.exercise==='squat'){
  const base=repRow?.bottom_torso_deg;
  const delta=Number.isFinite(base)?Math.round(f.angles.torso_inclination-base):null;
  const mf=frameMidfootCm(result,fNum);
  const parts=[Number.isFinite(delta)?t(`躯干 ${torso}°（较底 ${delta>=0?'+':''}${delta}°）`,`Torso ${torso}° (${delta>=0?'+':''}${delta}° vs bottom)`):t(`躯干 ${torso}°`,`Torso ${torso}°`)];
  if(Number.isFinite(mf))parts.push(t('足中 ','Mid ')+fmtSignedCm(mf,Boolean(mech?.facing),t('前','+'),t('后','-')));
  return parts.join(' · ');
 }
 if(mech?.exercise==='row'){
  const base=repRow?.metrics?.start_torso_deg;
  const delta=Number.isFinite(base)?Math.round(base-f.angles.torso_inclination):null;
  return Number.isFinite(delta)&&delta>0
   ?t(`躯干俯身 ${torso}°（已抬 ${delta}°）`,`Torso ${torso}° (rose ${delta}°)`)
   :t(`躯干俯身 ${torso}°`,`Torso ${torso}°`);
 }
 const mf=frameMidfootCm(result,fNum);
 return t(`膝 ${Math.round(f.angles.knee_flexion)}° · 躯干 ${torso}°`,`Knee ${Math.round(f.angles.knee_flexion)}° · Torso ${torso}°`)
  +(Number.isFinite(mf)?` · ${t('足中 ','Mid ')}${fmtSignedCm(mf,Boolean(mech?.facing),t('前','+'),t('后','-'))}`:'');
}
window.OpenVBTPose={configure:c=>C=c,mount,update,dispose,skeletonMarkup,selectFrame,setSelectedRep,anglesAt,stickingHint};
})();
