/* OpenVBT personal app. Real records only; all frame/time links use frame_indices. */
(() => {
'use strict';
const $ = id => document.getElementById(id);
const EX = {squat:'深蹲',deadlift:'硬拉',bench:'卧推',row:'划船',other:'其他动作'};
const ART = {squat:'squat.svg',deadlift:'deadlift.svg',bench:'bench.svg',row:'row.svg',other:'weight-plates.svg'};
const MOTION_COLOR = {concentric:'#346bd1',eccentric:'#ff6c02'};
const esc = value => String(value ?? '').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt = (v,d=2) => v == null || !Number.isFinite(Number(v)) ? '—' : Number(v).toFixed(d);
const icon = name => `<svg aria-hidden="true"><use href="#i-${name}"/></svg>`;
const detectSystemLanguage=()=>{const list=Array.isArray(navigator.languages)&&navigator.languages.length?navigator.languages:[navigator.language||'zh-CN'];return list.some(l=>/^zh\b/i.test(String(l)))?'zh-CN':'en';};
const defaults = {diameter:45,saveVideo:true,lossLimit:20,lossEnabled:false,lossBasis:'first_last',unit:'kg',language:window.OpenVBTI18n?.language||detectSystemLanguage()};
let settings = {...defaults};
try {const saved=JSON.parse(localStorage.getItem('openvbt-preferences')||'{}');settings={...defaults,...saved,language:saved.language||defaults.language};} catch (_) {}
const S = {records:[],examples:[],cache:new Map(),health:null,healthInfo:null,filter:'all',search:'',current:null,phase:'concentric',trackScope:'cycle',selectedRep:'all',motionKey:null,selected:null,compareId:null,compareA:0,compareB:null,compareMode:'intra',compareLeftId:null,compareLeftRep:0,compareRightId:null,compareRightRep:0,file:null,uploading:false,routeToken:0,initialized:false};
const t=(zh,en)=>settings.language==='en'?en:zh;
const sysText=s=>{const v=String(s??'');return settings.language==='en'?(window.OpenVBTI18n?.text?.(v)||v):v;};
const SYSTEM_TITLES={'深蹲 · 5 次':'Squat · 5 reps','硬拉 · 1 次':'Deadlift · 1 rep','训练记录':'Training set','深蹲 · 训练组':'Squat · Set','硬拉 · 训练组':'Deadlift · Set','卧推 · 训练组':'Bench · Set','划船 · 训练组':'Row · Set','其他动作 · 训练组':'Other · Set'};
const displayTitle=title=>settings.language==='en'&&SYSTEM_TITLES[title]?SYSTEM_TITLES[title]:title;
let recordsRevision=null;
S.bulk=false;S.selectedIds=new Set();
let animation, installEvent;
const date = v => new Date(v).toLocaleDateString(settings.language,{month:'short',day:'numeric'});
const shortDate = v => { const d = new Date(v); return `${d.getMonth() + 1}/${d.getDate()}`; };
const datetime = v => new Date(v).toLocaleString(settings.language,{year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false});
const conc = r => (r.analysis?.repetitions||[]).filter(x=>x.kind==='concentric');
function toast(message,kind){window.OpenVBTUI.notify(sysText(message),kind);}
async function api(path,options={}) {
 const response=await fetch(path,options);let data;
 if(response.status===401){location.href='/login';return new Promise(()=>{});}
 try {data=await response.json();} catch(_){throw new Error(t('服务响应异常，请确认本机分析服务正在运行。','Service error. Check that the local analysis service is running.'));}
 if(!response.ok||!data.ok)throw new Error(sysText(data.error||t(`请求未完成（${response.status}）`,`Request failed (${response.status})`)));
 return data;
}
function title(kicker,name,subtitle='',actions='') {return `<div class="page-title"><div><span class="eyebrow">${kicker}</span><h1>${name}</h1><p>${subtitle}</p></div>${actions}</div>`;}
function stat(label,value,unit='',note='') {return `<div class="stat"><span class="stat-label">${label}</span><div class="stat-value">${value}<small>${unit}</small></div>${note?`<div class="stat-note">${note}</div>`:''}</div>`;}
function empty(name,note,button=true){return `<div class="empty">${icon('play')}<h3>${name}</h3><p>${note}</p>${button?`<button class="button orange" data-action="import">${icon('plus')}${t('导入第一段视频','Import first video')}</button>`:''}</div>`;}
function exampleButtons(collapsed=false){
 if(!S.examples.length)return '';
 const cards=S.examples.map(x=>{const ttl=displayTitle(x.title);return `<article class="demo-mini-card"><img src="/assets/${x.id==='squats'?'squat':'deadlift'}.svg" alt="${esc(ttl)}"><div class="demo-mini-body"><h3 translate="no">${esc(ttl)}</h3><p>${x.id==='squats'?t('约 19 秒 · 多次对比与掉速','~19 s · rep compare & speed drop'):t('约 14 秒 · 单次轨迹与姿态','~14 s · bar path & pose')}</p><button class="button small orange" data-example="${x.id}" ${S.exampleSubmitting?'disabled':''}>${t('体验这段','Try clip')} ${icon('arrow')}</button></div></article>`;}).join('');
 if(collapsed){
  const names=S.examples.map(x=>displayTitle(x.title)).join(' / ');
  return `<details class="demo-fold" id="home-demos"><summary><span>${t('内置实拍示例','Sample clips')} <small translate="no">${esc(names)}</small></span><span class="demo-fold-action">${t('展开试玩','Try')}</span></summary><div class="demo-fold-body"><div class="demo-mini-grid">${cards}</div></div></details>`;
 }
 return `<section class="demo-section"><div class="section-head"><div><span class="eyebrow">TRY A REAL SET</span><h2>${t('没有视频？先体验一组。','No video? Try a real set.')}</h2></div><span class="badge neutral demo-badge">${t('离线实拍素材','Offline samples')}</span></div><p class="demo-intro">${t('内置深蹲与硬拉实拍，亲手确认杠铃片，体验完整速度、轨迹与骨架分析。','Try bundled squat and deadlift clips: confirm the plate, then explore velocity, bar path and pose.')}</p><div class="demo-mini-grid">${cards}</div><details class="demo-guide"><summary>${t('怎样体验','How it works')}</summary><ol><li>${t('检查橙框和实际片径。示例片径为 45 cm。','Check the orange box and plate diameter (45 cm for samples).')}</li><li>${t('确认后自动分析杠铃与骨架。','Confirm to analyze barbell velocity and pose automatically.')}</li><li>${t('首屏直接看视频与速度指标，按需开关轨迹画线或关节骨架。','Review video and metrics right away, toggling path or skeleton as needed.')}</li></ol></details></section>`;
}
function jobCard(r){
 const ttl=displayTitle(r.metadata.title);
 if(r.status==='awaiting_confirmation'){
  return `<div class="job-card plate-pending compact-job"><span class="job-tag">${t('待确认','Pending')}</span><div class="job-info"><strong translate="no">${esc(ttl)}</strong><span>${t('选片预览已就绪，确认后开始分析','Preview ready — confirm plate to analyze')}</span></div><a class="button small job-go" href="#confirm/${r.id}">${t('去选片','Confirm')} ›</a><button type="button" class="job-dismiss" data-delete="${r.id}" aria-label="${t('取消导入','Cancel import')}">×</button></div>`;
 }
 const failed=r.status==='error';
 return `<div class="job-card"><div class="job-heading"><a href="#job/${r.id}"><strong translate="no">${esc(ttl)}</strong></a><span>${failed?t('分析未完成','Analysis incomplete'):esc(sysText(r.stage))}</span></div>${failed?`<p>${esc(sysText(r.error))} <button class="danger-link" data-delete="${r.id}">${t('移除此记录','Remove')}</button></p>`:`<div class="job-progress"><i style="width:${Math.round(r.progress*100)}%"></i></div><p>${t('可继续浏览其他记录，结果会自动保存。','Keep browsing — results save automatically.')}</p>`}</div>`;
}
function setCard(r){
 const m=r.metadata,a=r.summary;
 const ttl=displayTitle(m.title);
 const exName=EX[m.exercise]||m.exercise;
 const exDisp=defaultExerciseNames[m.exercise]===exName?sysText(exName):exName;
 const meta=[];
 if(!String(ttl||'').toLowerCase().includes(String(exDisp||'').toLowerCase())&&!String(m.title||'').includes(exName))meta.push(exerciseLabel(m.exercise));
 if(m.weight_kg!=null)meta.push(weightLabel(m.weight_kg,0));
 meta.push(date(r.created_at));
 const lossWarn=Number.isFinite(a.velocity_loss)&&a.velocity_loss>=(settings.lossEnabled?settings.lossLimit:20);
 const lossBadge=a.velocity_loss==null?'':`<span class="badge neutral${lossWarn?' warn':''}">${t('掉速','Loss')} ${fmt(a.velocity_loss,1)}%</span>`;
 const repCount=a.rep_count??0;
 return `<div class="set-card-shell ${S.bulk&&location.hash==='#history'?'bulk-mode':''}"><a class="set-card" href="#set/${r.id}"><div class="thumb ${r.poster_url?'':'exercise'}"><img src="${r.poster_url||'/assets/'+(ART[m.exercise]||ART.other)}" alt="${esc(exDisp||t('训练','Set'))}" loading="lazy"></div><div class="set-info"><strong translate="no">${esc(ttl)}</strong><p>${meta.join(' · ')}</p><span class="badge">${t(`${repCount} 次`,`${repCount} ${repCount===1?'rep':'reps'}`)}</span> ${lossBadge}</div><div class="set-speed"><b>${fmt(a.mean_velocity)}</b><small>m/s ${icon('arrow')}</small></div></a>${S.bulk&&location.hash==='#history'?`<input class="set-check" type="checkbox" data-select-record="${r.id}" ${S.selectedIds.has(r.id)?'checked':''} aria-label="${t('选择训练记录','Select record')}">`:''}</div>`;
}
function svg(content,w=500,h=200,label=t('数据图','Chart')){return `<svg viewBox="0 0 ${w} ${h}" class="speed-chart" role="img" aria-label="${label}">${content}</svg>`;}
function extrema(values){let lo=Infinity,hi=-Infinity;for(const v of values){if(Number.isFinite(v)){lo=Math.min(lo,v);hi=Math.max(hi,v);}}return [lo===Infinity?0:lo,hi===-Infinity?1:hi];}
function lineChart(series,{w=520,h=210,xMin=0,xMax=1,yMin=0,yMax=1,xLabel='',yLabel='',cursor=false,label='速度曲线'}={}){
 const L=43,R=15,T=20,B=32,iw=w-L-R,ih=h-T-B;
 if(yMax-yMin<.01)yMax=yMin+.1;
 if(xMax<=xMin)xMax=xMin+1;
 const xx=x=>L+(x-xMin)/(xMax-xMin)*iw, yy=y=>T+(yMax-y)/(yMax-yMin)*ih;
 let body='';
 for(let k=0;k<=4;k++){const y=yMin+(yMax-yMin)*k/4;body+=`<line x1="${L}" x2="${w-R}" y1="${yy(y)}" y2="${yy(y)}" stroke="#14141420" stroke-width="1"/><text x="${L-8}" y="${yy(y)+3}" text-anchor="end" fill="#70737a" font-size="9" font-family="Rubik">${fmt(y,1)}</text>`;}
 body+=`<text x="${L}" y="11" font-size="9" fill="#70737a">${yLabel}</text><text x="${L}" y="${h-8}" font-size="9" fill="#70737a">${fmt(xMin,0)}</text><text x="${w-R}" y="${h-8}" text-anchor="end" font-size="9" fill="#70737a">${fmt(xMax,xMax<30?1:0)} ${xLabel}</text>`;
 if(yMin<0&&yMax>0)body+=`<line x1="${L}" x2="${w-R}" y1="${yy(0)}" y2="${yy(0)}" stroke="#14141470" stroke-width="1"/>`;
 for(const s of series){let d='',last=null;const stride=Math.max(1,Math.floor(s.points.length/1200));for(let i=0;i<s.points.length;i++){
  const p=s.points[i];if(!p||p[1]==null||!Number.isFinite(p[1])){last=null;continue;}if(i%stride&&i!==s.points.length-1)continue;
  const continuous=last!=null&&(!s.maxGap||p[0]-last<=s.maxGap*stride);
  d+=`${continuous?'L':'M'}${xx(p[0]).toFixed(2)},${yy(p[1]).toFixed(2)} `;last=p[0];
 }body+=`<path d="${d}" stroke="${s.color}" stroke-width="2.3" fill="none" stroke-linejoin="round" stroke-linecap="round"/>`;}
 if(cursor)body+=`<line id="speed-cursor" data-left="${L}" data-width="${iw}" x1="${L}" x2="${L}" y1="${T}" y2="${h-B}" stroke="#a352d8" stroke-width="1.5" stroke-dasharray="3 3"/>`;
 return svg(body,w,h,label);
}
function pathBounds(series){
 const points=series.flatMap(s=>s.points).filter(Boolean);
 return points.length?[extrema(points.map(p=>p[0])),extrema(points.map(p=>p[1]))]:null;
}
function pathChart(series,label=t('杠铃轨迹','Bar path'),bounds=pathBounds(series),{compact=false,review=false,dots=null}={}){
 if(!bounds)return `<div class="no-chart">${t('没有轨迹数据','No path data')}</div>`;
 const w=review?156:compact?136:320,h=review?186:compact?210:230,p=review?12:compact?12:24,[[xmin,xmax],[ymin,ymax]]=bounds;
 const scale=Math.min((w-p*2)/Math.max(.18,xmax-xmin),(h-p*2)/Math.max(.18,ymax-ymin));
 const xx=x=>w/2+(x-(xmin+xmax)/2)*scale, yy=y=>h/2-(y-(ymin+ymax)/2)*scale;
 let content='';
 const xStart=Math.floor((xmin-.15)*10)/10,xEnd=xmax+.15;
 for(let x=xStart;x<=xEnd;x+=.1){const px=xx(x);if(px>=p-1&&px<=w-p+1)content+=`<line x1="${px.toFixed(1)}" x2="${px.toFixed(1)}" y1="${p}" y2="${h-p}" stroke="#14141414"/>`;}
 for(let y=Math.floor(ymin*10)/10;y<=ymax+.1;y+=.1){const py=yy(y);if(py>=p-1&&py<=h-p+1)content+=`<line x1="${p}" x2="${w-p}" y1="${py.toFixed(1)}" y2="${py.toFixed(1)}" stroke="#14141414"/>`;}
 // Faint plumb reference line through the horizontal midpoint so drift stands out immediately.
 content+=`<line x1="${(w/2).toFixed(1)}" x2="${(w/2).toFixed(1)}" y1="${p}" y2="${h-p}" stroke="#14141436" stroke-width="1" stroke-dasharray="3 3"/>`;
 const ordered=review?series:layeredPaths(series);
 for(const s of ordered){
  let last=null,d='';
  s.points.forEach((point)=>{if(!point){last=null;return;}d+=`${last?'L':'M'}${xx(point[0]).toFixed(2)},${yy(point[1]).toFixed(2)} `;last=point;});
  if(d.includes('L'))content+=`<path d="${d}" ${directionStroke(s,review?'review-chart':'chart')}/>`;
 }
 if(review&&dots?.length){
  for(const pt of dots){
   if(pt?.point)content+=`<circle cx="${xx(pt.point[0]).toFixed(2)}" cy="${yy(pt.point[1]).toFixed(2)}" r="2.7" fill="${pt.color}" stroke="#fffef9" stroke-width="1"/>`;
  }
 }
 if(!compact&&!review)content+=`<text x="${p}" y="${h-5}" font-size="9" fill="#70737a">${t('等比例坐标 · 网格 10 cm','Equal scale · 10 cm grid')}</text>`;
 return svg(content,w,h,label);
}
function motionSelection(analysis,frame){
 const phases=analysis.repetitions;
 if(S.trackScope==='all')return {key:'all',label:t('整组','All'),phases};
 let latest=null;
 for(const phase of phases){
  if(phase.start_frame<=frame&&(!latest||phase.start_frame>latest.start_frame))latest=phase;
 }
 if(!latest)return {key:'before',label:t('动作尚未开始','Before first rep'),phases:[]};
 const rep=latest.rep_number;
 const paired=phases.filter(phase=>phase.rep_number===rep);
 return {key:'rep-'+rep,label:t('第 '+rep+' 次','Rep '+rep),phases:paired};
}
function directionStroke(part, surface){
 if(surface==='review-chart'){
  const style=part.style||'focus';
  const down=part.kind==='eccentric';
  if(style==='ghost'){
   return `stroke="#8c887f" stroke-width="0.95" stroke-opacity="${part.opacity??0.22}" stroke-linecap="round" stroke-linejoin="round" fill="none"`;
  }
  if(style==='first-ref'){
   return `stroke="#169c65" stroke-width="1.35" stroke-dasharray="3 2" stroke-opacity="0.85" stroke-linecap="round" stroke-linejoin="round" fill="none"`;
  }
  if(style==='overlay'){
   return `stroke="${part.color}" stroke-width="${down?1.05:1.35}" stroke-opacity="${down?0.48:0.70}" stroke-linecap="round" stroke-linejoin="round" fill="none"`;
  }
  return `stroke="${part.color}" stroke-width="${down?1.5:2.0}" stroke-linecap="round" stroke-linejoin="round" fill="none"`;
 }
 if(!part.kind)return `stroke="${part.color}" stroke-width="2.5" fill="none"`;
 // Keep the measured coordinates and leave blue edges visible when the paths overlap.
 const down=part.kind==='eccentric';
 const overlay=surface==='video';
 const width=down?(overlay?2.8:1.6):(overlay?4.6:2.2);
 return `data-direction="${part.kind}" data-start-frame="${part.start}" stroke="${part.color}" stroke-width="${width}" vector-effect="non-scaling-stroke" stroke-linecap="round" stroke-linejoin="round" fill="none"`;
}
function layeredPaths(series){
 return [...series.filter(part=>part.kind!=='eccentric'),...series.filter(part=>part.kind==='eccentric')];
}
function motionParts(a,phases,through=Infinity,from=-Infinity){
 return phases.map(phase=>{const points=[];let previous=null;
  const start=Math.max(phase.start_frame,from),end=Math.min(phase.end_frame,through);
  a.frame_indices.forEach((f,i)=>{if(f<start||f>end)return;if(previous!=null&&f!==previous+1)points.push(null);points.push(a.bar_path[i]);previous=f;});
  return {kind:phase.kind,rep:phase.rep_number,start:phase.start_frame,color:MOTION_COLOR[phase.kind],points};
 });
}
function lastPathFrame(phases,frame){
 return phases.reduce((last,phase)=>phase.start_frame<=frame?Math.max(last,Math.min(frame,phase.end_frame)):last,-1);
}
function pathStatsMarkup(r,selectedRep){
 const ts=window.OpenVBTInsights?.trajectoryStats?.(r);
 if(!ts)return `<p class="chart-caption">${t('暂无足够轨迹点生成量化统计。','Not enough path points for stats.')}</p>`;
 const isSingle=selectedRep!=='all'&&ts.count>1;
 const cur=isSingle?ts.perRep?.find(x=>x.rep===Number(selectedRep)):null;
 const first=ts.perRep?.[0];
 const span=cur?cur.spanCm:ts.avgSpanCm;
 const gap=cur?cur.loopGapCm:ts.avgLoopGapCm;
 const romText=cur
  ?`${fmt(cur.romCm,1)} cm`
  :(ts.count>1?`${fmt(ts.minRomCm,0)}–${fmt(ts.maxRomCm,0)} cm`:`${fmt(ts.minRomCm,1)} cm`);
 const driftWarn=cur&&first?(cur.spanCm-first.spanCm>=2||cur.spanCm>8):span>8;
 let verdict='';
 if(cur&&first){
  if(cur.rep===first.rep){
   verdict=t('<b>基准轨迹</b>：其余灰影为同组后续次数，方便对照漂移。','<b>Baseline path</b>: gray traces show later reps for drift comparison.');
  }else{
   const diff=cur.spanCm-first.spanCm;
   verdict=diff>=2
    ?t(`<b>较第 1 次多漂 +${fmt(diff,1)} cm</b>，起杠时留意脚掌居中。`,`<b>+${fmt(diff,1)} cm more drift vs Rep 1</b>; keep balance over mid-foot.`)
    :diff<=-1.5
     ?t(`<b>比第 1 次更收束（${fmt(diff,1)} cm）</b>，重心控制更稳。`,`<b>Tighter than Rep 1 (${fmt(diff,1)} cm)</b> with steadier balance.`)
     :t('<b>稳定落在走廊内</b>，相对首次偏移变化小。','<b>Inside the corridor</b> with minimal drift vs Rep 1.');
  }
 }else if(ts.count>6){
  verdict=t(`灰影为全组走廊，绿虚线第 1 次、实线末次；第 <b>${ts.worstRep}</b> 次偏移最大（${fmt(ts.maxSpanCm,1)} cm）。`,`Gray corridor = all reps, green dashed = Rep 1, solid = last; Rep <b>${ts.worstRep}</b> drifted most (${fmt(ts.maxSpanCm,1)} cm).`);
 }else if(ts.count>1){
  verdict=ts.avgSpanCm<=4.5
   ?t(`<b>${ts.count} 次收束紧凑</b>，整体贴近中垂线。`,`<b>Tight path across ${ts.count} reps</b>, staying close to plumb line.`)
   :t(`均偏移 ${fmt(ts.avgSpanCm,1)} cm，第 <b>${ts.worstRep}</b> 次最宽（${fmt(ts.maxSpanCm,1)} cm）。`,`Avg drift ${fmt(ts.avgSpanCm,1)} cm; Rep <b>${ts.worstRep}</b> widest (${fmt(ts.maxSpanCm,1)} cm).`);
 }else{
  verdict=ts.avgSpanCm<=4.5?t('<b>单次路径笔直</b>，水平晃动很小。','<b>Straight single path</b> with minimal sway.'):t(`单次横向跨度 ${fmt(ts.avgSpanCm,1)} cm，可结合视频复核落点。`,`Horizontal span ${fmt(ts.avgSpanCm,1)} cm; check bar balance on video.`);
 }
 return `<div class="path-metrics">
  <div class="path-metric-row"><span>${t('横向偏移','Horiz. drift')}</span><strong${driftWarn?' class="warn"':''}>${fmt(span,1)} <small>cm</small></strong></div>
  <div class="path-metric-row"><span>${t('上下间距','Loop gap')}</span><strong>${Number.isFinite(gap)?fmt(gap,1)+' <small>cm</small>':'—'}</strong></div>
  <div class="path-metric-row"><span>${t('竖直行程','Vertical ROM')}</span><strong>${romText}</strong></div>
 </div>
 <p class="path-verdict">${verdict}</p>`;
}
function renderTrajectoryCard(r){
 const chart=$('trajectory-chart'),stats=$('path-stats'),badge=$('motion-label'),hint=$('path-hint');
 if(!chart)return;
 const a=r.analysis,reps=conc(r),count=reps.length;
 const allParts=motionParts(a,a.repetitions);
 const bounds=pathBounds(allParts);
 const sel=S.selectedRep;
 let drawSeries=[],dots=[];
 if(!count||!bounds){
  chart.innerHTML=`<div class="no-chart">${t('没有轨迹数据','No path data')}</div>`;
  if(stats)stats.innerHTML='';
  return;
 }
 if(sel!=='all'&&count>1){
  const target=Number(sel);
  const ghostOp=count>6?0.16:0.28;
  const ghosts=allParts.filter(p=>p.rep!==target).map(p=>({...p,style:'ghost',opacity:ghostOp}));
  const focus=layeredPaths(allParts.filter(p=>p.rep===target)).map(p=>({...p,style:'focus'}));
  drawSeries=[...ghosts,...focus];
  const upPart=focus.find(p=>p.kind==='concentric');
  const pts=(upPart?.points||[]).filter(Boolean);
  if(pts.length>=2)dots=[{point:pts[0],color:'#ff6c02'},{point:pts.at(-1),color:'#346bd1'}];
  if(badge){badge.textContent=t(`第 ${target} 次`,`Rep ${target}`);badge.classList.add('is-single');}
  if(hint)hint.textContent=t('灰影 = 其余次参照','Gray = other reps');
 }else if(count>6){
  const firstRep=reps[0].rep_number,lastRep=reps.at(-1).rep_number;
  const mid=allParts.filter(p=>p.rep!==firstRep&&p.rep!==lastRep).map(p=>({...p,style:'ghost',opacity:0.20}));
  const firstUp=allParts.filter(p=>p.rep===firstRep&&p.kind==='concentric').map(p=>({...p,style:'first-ref'}));
  const lastParts=layeredPaths(allParts.filter(p=>p.rep===lastRep)).map(p=>({...p,style:'focus'}));
  drawSeries=[...mid,...firstUp,...lastParts];
  if(badge){badge.textContent=t('首末 + 走廊','1st/Last + band');badge.classList.remove('is-single');}
  if(hint)hint.textContent=t('绿虚第 1 次 · 实线末次','Green = Rep 1 · Solid = last');
 }else if(count>1){
  drawSeries=layeredPaths(allParts).map(p=>({...p,style:'overlay'}));
  if(badge){badge.textContent=t(`整组 ${count} 次`,`All ${count} reps`);badge.classList.remove('is-single');}
  if(hint)hint.textContent=t('等比例网格 10 cm','10 cm grid');
 }else{
  drawSeries=layeredPaths(allParts).map(p=>({...p,style:'focus'}));
  const upPart=drawSeries.find(p=>p.kind==='concentric');
  const pts=(upPart?.points||[]).filter(Boolean);
  if(pts.length>=2)dots=[{point:pts[0],color:'#ff6c02'},{point:pts.at(-1),color:'#346bd1'}];
  if(badge){badge.textContent=t('第 1 次','Rep 1');badge.classList.remove('is-single');}
  if(hint)hint.textContent=t('等比例网格 10 cm','10 cm grid');
 }
 chart.innerHTML=pathChart(drawSeries,t('杠铃轨迹','Bar path'),bounds,{review:true,dots});
 if(stats)stats.innerHTML=pathStatsMarkup(r,sel);
}
function updateTrajectory(r,frame=0){
 S.motionFrame=frame;
 const selection=motionSelection(r.analysis,frame);
 if($('player-motion-label'))$('player-motion-label').textContent=selection.label;
 return selection;
}
const hasTrendSpeed=r=>r.status==='done'&&r.summary.quality==='ready'&&r.summary.rep_count>0
 &&Number.isFinite(r.summary.mean_velocity)&&r.summary.mean_velocity>0;
function trendPanel(){
 const done=S.records.filter(hasTrendSpeed);
 const counts=new Map();
 for(const r of done){const k=r.metadata.exercise;counts.set(k,(counts.get(k)||0)+1);}
 const eligible=[...counts.entries()].filter(([,n])=>n>=2).map(([k])=>k);
 if(!eligible.length)return '';
 const filter=eligible.includes(S.trendFilter)?S.trendFilter:eligible[0];
 S.trendFilter=filter;
 const rows=done.filter(r=>r.metadata.exercise===filter).slice(0,8).reverse();
 const vals=rows.map(r=>r.summary.mean_velocity);
 if(vals.length<2)return '';
 const W=340,H=92,L=32,R=16,T=18,B=18;
 const [loRaw,hiRaw]=extrema(vals);
 const pad=Math.max(.04,(hiRaw-loRaw)*.28);
 const lo=Math.max(0,loRaw-pad),hi=hiRaw+pad;
 const xx=i=>L+i/(vals.length-1)*(W-L-R);
 const yy=v=>T+(hi-v)/Math.max(.05,hi-lo)*(H-T-B);
 const poly=vals.map((v,i)=>`${xx(i).toFixed(1)},${yy(v).toFixed(1)}`).join(' ');
 const dots=vals.map((v,i)=>{
  const isLast=i===vals.length-1;
  const cx=xx(i).toFixed(1),cy=yy(v).toFixed(1);
  return `<circle cx="${cx}" cy="${cy}" r="${isLast?4:2.8}" fill="${isLast?'#ff6c02':'#141414'}" stroke="#fffef9" stroke-width="1.2"/>${isLast?`<text x="${cx}" y="${Math.max(12,yy(v)-7).toFixed(1)}" text-anchor="end" font-size="10" font-weight="700" font-family="Rubik" fill="#d45400">${fmt(v,2)}</text>`:''}`;
 }).join('');
 const chart=`<svg viewBox="0 0 ${W} ${H}" class="home-trend-svg" role="img" aria-label="${t('最近训练向心平均速度趋势','Recent mean velocity trend')}"><line x1="${L}" x2="${W-R}" y1="${T}" y2="${T}" stroke="#14141416"/><line x1="${L}" x2="${W-R}" y1="${H-B}" y2="${H-B}" stroke="#14141416"/><text x="4" y="${T+3}" font-size="9" font-family="Rubik" fill="#70737a">${fmt(hi,2)}</text><text x="4" y="${H-B+3}" font-size="9" font-family="Rubik" fill="#70737a">${fmt(lo,2)}</text><polyline points="${poly}" fill="none" stroke="#141414" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>${dots}</svg>`;
 const pills=eligible.map(k=>{
  const label=defaultExerciseNames[k]===EX[k]?sysText(EX[k]):EX[k]||k;
  return `<button type="button" class="trend-ex-pill${filter===k?' active':''}" data-trend-ex="${esc(k)}" aria-pressed="${filter===k}">${esc(label)}</button>`;
 }).join('');
 const exName=defaultExerciseNames[filter]===EX[filter]?sysText(EX[filter]):EX[filter]||filter;
 const prevAvg=vals.slice(0,-1).reduce((a,b)=>a+b,0)/(vals.length-1);
 const delta=vals.at(-1)-prevAvg;
 const deltaText=Math.abs(delta)>=.005?t(` · 较前 ${vals.length-1} 组 ${delta>0?'+':''}${fmt(delta,2)}`,` · ${delta>0?'+':''}${fmt(delta,2)} vs prev ${vals.length-1}`):t(' · 输出平稳',' · Steady output');
 return `<section class="home-trend-card" id="home-trend"><div class="home-trend-head"><h3>${t('速度趋势','Velocity trend')}</h3><div class="trend-ex-pills">${pills}</div></div>${chart}<div class="home-trend-foot"><span>${t(`最近 ${vals.length} 组${exName}均速`,`Last ${vals.length} ${exName} sets`)}${deltaText}</span><span>m/s</span></div></section>`;
}
function renderHome(){
 const done=S.records.filter(r=>r.status==='done');
 const pending=S.records.filter(r=>['queued','running','awaiting_confirmation'].includes(r.status));
 const latestSpeed=done.find(hasTrendSpeed)?.summary.mean_velocity;
 const ready=S.health!==false;
 const healthText=S.health===null?t('连接中…','Connecting…'):healthLabel(true);
 const heroTop=done.length
  ?`<div class="home-hero-stats"><span class="home-hero-nums">${t('已记','Logged')} <b>${done.length}</b> ${t('组','sets')}${latestSpeed!=null?` · ${t('最近均速','Latest')} <b>${fmt(latestSpeed)}</b> m/s`:''}</span><a class="home-report-link" href="#report">${t('训练战报','Report')} ›</a></div>`
  :`<p class="home-hero-welcome">${t('导入侧拍训练视频，自动追踪杠铃速度、位移轨迹与关节角度。数据全程留在本机。','Import a side-view lift video to track bar velocity, path and joint angles — 100% offline.')}</p>`;
 const recent=done.length?`<section class="home-recent"><div class="section-head"><h2>${t('最近训练','Recent sets')}</h2><a href="#history">${t('全部记录','View all')} ${icon('arrow')}</a></div><div class="set-list">${done.slice(0,3).map(setCard).join('')}</div></section>`:'';
 const trend=done.length>=2?trendPanel():'';
 const examples=exampleButtons(done.length>0);
 $('main').innerHTML=`<div id="home-page">
  <header class="home-brand-bar"><div class="home-brand-left"><strong>OPENVBT</strong><span>LOCAL VBT</span></div><span class="home-health${ready?'':' bad'}" id="home-health"><i></i><span>${healthText}</span></span></header>
  <section class="home-hero">${heroTop}<button class="button orange wide home-import-btn" data-action="import">${icon('plus')}${t('导入训练视频','Import training video')}</button></section>
  ${pending.map(jobCard).join('')}
  ${recent}
  ${trend}
  ${examples}
 </div>`;
}
function renderHistory(){
 let rows=S.records.filter(r=>S.filter==='all'||r.metadata.exercise===S.filter).filter(r=>!S.tagFilter||(r.metadata.tags||[]).includes(S.tagFilter)).filter(r=>!S.search||`${r.metadata.title} ${displayTitle(r.metadata.title)} ${r.metadata.notes||''} ${(r.metadata.tags||[]).map(tagName).join(' ')}`.toLowerCase().includes(S.search.toLowerCase()));
 const totalDone=S.records.filter(r=>r.status==='done').length;
 const activeJobs=rows.filter(r=>['queued','running','awaiting_confirmation'].includes(r.status));
 const failedJobs=rows.filter(r=>r.status==='error');
 const doneRows=rows.filter(r=>r.status==='done');
 const tags=S.catalog?.tag||[];
 const tagSelect=tags.length?`<select id="tag-filter" class="history-tag-select" aria-label="${t('标签筛选','Filter by tag')}"><option value="">${t('全部标签','All tags')}</option>${tags.map(tg=>`<option translate="no" value="${tg.id}" ${S.tagFilter===tg.id?'selected':''}>${esc(tg.name)}</option>`).join('')}</select>`:'';
 const bulkBar=S.bulk?`<div class="history-bulk-bar"><span>${t(`已选 ${S.selectedIds.size} 条 · 最多 100 条`,`${S.selectedIds.size} selected · Max 100`)}</span><div class="history-bulk-actions"><button type="button" class="button small" data-action="select-visible">${t('全选当前','Select all')}</button><button type="button" class="button small danger" data-action="bulk-delete" ${S.selectedIds.size?'':'disabled'}>${t(`删除所选（${S.selectedIds.size}）`,`Delete (${S.selectedIds.size})`)}</button></div></div>`:'';
 const failedFold=failedJobs.length?`<details class="failed-fold" id="history-failed"><summary><span class="failed-fold-title">⚠ ${t(`${failedJobs.length} 条分析未完成`,`${failedJobs.length} unfinished`)}</span><span class="failed-fold-right"><button type="button" class="failed-clear-btn" data-action="clear-failed">${t('一键清理','Clear all')}</button><span class="failed-fold-arrow">${t('展开','Show')}</span></span></summary><div class="failed-fold-body">${failedJobs.map(jobCard).join('')}</div></details>`:'';
 $('main').innerHTML=`<div id="history-page">
  <header class="history-top-row"><h1>${t('训练记录','Training log')} <small>${t(`${totalDone} 组`,`${totalDone} sets`)}</small></h1><button type="button" class="button small history-bulk-btn${S.bulk?' active':''}" data-action="toggle-bulk">${S.bulk?t('完成','Done'):t('批量管理','Manage')}</button></header>
  <div class="history-filters">
   <div class="history-search-row"><input id="history-search" placeholder="${t('搜索名称或训练笔记…','Search title or notes…')}" aria-label="${t('搜索训练记录','Search training log')}" value="${esc(S.search)}">${tagSelect}</div>
   <div class="chips history-chips">${Object.entries({all:t('全部','All'),...EX}).map(([k])=>`<button class="chip ${S.filter===k?'active':''}" data-filter="${k}">${k==='all'?t('全部','All'):exerciseLabel(k)}</button>`).join('')}</div>
  </div>
  ${bulkBar}
  ${activeJobs.map(jobCard).join('')}
  ${failedFold}
  <div class="history-grid">${doneRows.map(setCard).join('')}</div>
  ${!doneRows.length&&!activeJobs.length&&!failedJobs.length?empty(S.records.length?t('没有找到匹配记录','No matching records'):t('还没有训练记录','No training records yet'),S.records.length?t('试试其他关键词或动作筛选。','Try another keyword or exercise filter.'):t('导入第一段训练视频，建立你的训练档案。','Import your first video to build your training log.'),!S.records.length):''}
  <p class="all-saved">${t(`${totalDone} 条已保存记录 · 视频与数据仅存于本机`,`${totalDone} saved sets · Videos & data stay on this device`)}</p>
 </div>`;
}
async function getRecord(id,refresh=false){if(!refresh&&S.cache.has(id))return S.cache.get(id);const r=await api('/api/result/'+id);S.cache.set(id,r);return r;}
function qualityNote(r){const a=r.analysis,q=a.tracking_quality||{},ratio=q.coverage??1,missing=q.failed_frames?.length||0;
 const selected=r.seed?.selection==='user_confirmed'?(r.options?.tracker==='reference'?t('首帧目标由你确认；按首帧兼容流程分析。','First-frame target confirmed; analyzed in first-frame mode.'):t('训练目标由你确认；按确认框跟踪。','Target plate confirmed and tracked from your box.')):t('自动选中的目标尚需核对，跟踪覆盖率不代表选片正确。','Auto-selected target needs checking; coverage alone does not confirm the right plate.');
 const calibration=a.calibration_details||{},imageSource=calibration.image_source||'';
 const scale=imageSource.startsWith('desktop_approximate')?t('裁切标定使用桌面近似参考图，可能与手机端相差 1 像素。','Clipped calibration uses a desktop reference and may differ by ~1 px.'):a.calibration_source==='estimated_clipped_seed_box'?t('杠铃片被裁切，当前标定为估计值。','The plate was clipped; scale calibration is estimated.'):t('实际片径请与设置一致。','Verify actual plate diameter matches the setting.');
 const seed=r.poster_url?`<figure class="seed-evidence"><div style="aspect-ratio:${r.seed.width}/${r.seed.height}"><img src="${r.poster_url}" alt="${t('选片确认帧','Confirmed plate frame')}"><svg viewBox="0 0 ${r.seed.width} ${r.seed.height}"><rect x="${r.seed.box[0]}" y="${r.seed.box[1]}" width="${r.seed.box[2]-r.seed.box[0]}" height="${r.seed.box[3]-r.seed.box[1]}" fill="none" stroke="#ea5b27" stroke-width="4"/></svg></div><figcaption>${r.seed?.selection==='user_confirmed'?t('已确认的训练目标','Confirmed target'):t('请核对建议目标','Check suggested target')} · F${r.seed.frame}</figcaption></figure>`:'';
 const evidence=`<details class="quality-evidence"><summary>${t('核对选片与标定','Check plate & scale')}</summary><p>${selected} ${scale}</p>${seed}</details>`;
 if(!a.rep_count)return `<div class="quality-note"><strong>${t('尚未识别出有效动作','No valid reps recognized')}</strong>${t('请检查选片框与视频中是否包含完整动作，或换用更清楚的侧拍视频。','Check the plate box and video for complete reps, or use a clearer side view.')}${evidence}</div>`;
 if(missing||ratio<.98)return `<div class="quality-note"><strong>${t('部分轨迹缺失','Some tracking frames missing')}</strong>${t(`有效覆盖 ${fmt(ratio*100,1)}%，${missing} 帧跟踪未通过。失效坐标不参与计算，缺口断开；本组不显示速度损失。`,`Coverage ${fmt(ratio*100,1)}% (${missing} frames missed). Missing gaps are excluded and velocity loss is hidden.`)}${evidence}</div>`;
 return `<div class="quality-note good"><strong>${t('轨迹已生成，请核对选片','Path ready — verify plate')}</strong>${t(`片径按 ${fmt(a.plate_diameter_m*100,1)} cm 换算。`,`Calibrated at ${fmt(a.plate_diameter_m*100,1)} cm diameter.`)}${evidence}</div>`;
}
function pathLegend(){
 return `<div class="legend motion-legend"><span><i aria-hidden="true" class="path-up"></i>${t('上行','Up')}</span><span><i aria-hidden="true" class="path-down"></i>${t('下行','Down')}</span></div>`;
}
function phaseRows(r) {
 return r.analysis.repetitions.filter(x=>x.kind===S.phase).map(x=>`<button class="phase-row" data-seek="${x.start_frame}" data-rep="${x.rep_number}"><span class="phase-name">${t(`第 ${x.rep_number} 次`,`Rep ${x.rep_number}`)}<small>${t(`${x.start_frame}–${x.end_frame} 帧`,`F${x.start_frame}–${x.end_frame}`)}</small></span><span class="phase-num">${fmt(x.average_velocity)}<small>${t('平均速度 m/s','Mean m/s')}</small></span><span class="phase-num">${fmt(Math.abs(x.range_of_motion))}<small>${t('行程 m','ROM m')}</small></span><span class="phase-num">${fmt(x.duration_ms/1000)}<small>${t('时长 s','Time s')}</small></span></button>`).join('')||`<p class="chart-caption">${t('没有这一方向的有效阶段','No valid phases in this direction')}</p>`;
}
function repSwitcher(r){
 const reps=conc(r);
 if(reps.length<2)return '';
 const firstV=reps[0]?.average_velocity;
 const warnLimit=settings.lossEnabled?settings.lossLimit:20;
 const showStep=reps.length>6;
 const pills=reps.map(rep=>{
  const drop=firstV>0?(firstV-rep.average_velocity)/firstV*100:0;
  const warn=drop>=warnLimit&&rep.rep_number!==reps[0].rep_number;
  const act=S.selectedRep===rep.rep_number;
  return `<button type="button" class="rs-pill${act?' active':''}${warn?' warn-dot':''}" data-select-rep="${rep.rep_number}" aria-pressed="${act}">${rep.rep_number}</button>`;
 }).join('');
 return `<nav class="rep-switcher" id="rep-switcher" aria-label="${t('切换整体或单次','Switch full set or single rep')}">
  <button type="button" class="rs-all${S.selectedRep==='all'?' active':''}" data-select-rep="all" aria-pressed="${S.selectedRep==='all'}">${t('整组','All')}</button>
  <span class="rs-div" aria-hidden="true"></span>
  <div class="rs-rail-wrap" id="rs-rail-wrap"><div class="rs-rail" id="rs-rail">${pills}</div></div>
  ${showStep?`<div class="rs-step-pair"><button type="button" class="rs-step" data-rep-step="-1" aria-label="${t('上一次','Previous rep')}">‹</button><button type="button" class="rs-step" data-rep-step="1" aria-label="${t('下一次','Next rep')}">›</button></div>`:''}
 </nav>`;
}
function reviewSummaryBody(r, fastest) {
 const a=r.analysis,reps=conc(r),sel=S.selectedRep;
 const rep=sel!=='all'?reps.find(x=>x.rep_number===Number(sel)):null;
 if(rep){
  const first=reps[0];
  const pct=first&&first.average_velocity>0?(rep.average_velocity-first.average_velocity)/first.average_velocity*100:null;
  const warnLimit=settings.lossEnabled?settings.lossLimit:20;
  const isWarn=pct!=null&&-pct>=warnLimit;
  const isGain=pct!=null&&pct>0.5&&rep.rep_number!==first.rep_number;
  const delta=pct==null||rep.rep_number===first.rep_number?t('基准次','Base'):`${pct>=0?'+':''}${fmt(pct,1)}%`;
  const toneCls=isWarn?' warn':isGain?' gain':'';
  return `<dl class="is-single">
   <div><dt>${t(`第 ${rep.rep_number} 次均速`,`Rep ${rep.rep_number} mean`)}</dt><dd>${fmt(rep.average_velocity)} <small>m/s</small></dd><span class="summary-delta${toneCls}">${delta}</span></div>
   <div><dt>${t('峰值速度','Peak vel.')}</dt><dd>${fmt(rep.peak_velocity)} <small>m/s</small></dd></div>
   <div><dt>${t('竖直行程','ROM')}</dt><dd>${fmt(Math.abs(rep.range_of_motion)*100,1)} <small>cm</small></dd></div>
   <div><dt>${t('举起耗时','Lift time')}</dt><dd>${fmt(rep.duration_ms/1000,2)} <small>s</small></dd></div>
  </dl>`;
 }
 const loss=a.velocity_loss;
 return `<dl>
  <div><dt>${t('动作次数','Reps')}</dt><dd>${a.rep_count} <small>${t('次','')}</small></dd></div>
  <div><dt>${t('平均举起','Mean vel.')}</dt><dd>${fmt(a.mean_velocity)} <small>m/s</small></dd></div>
  <div><dt>${t('峰值速度','Peak vel.')}</dt><dd>${fmt(a.peak_velocity)} <small>m/s</small></dd></div>
  <div><dt>${fastest?t('首末掉速','First-last'):t('速度损失','Vel. loss')}</dt><dd>${fmt(loss,1)}${Number.isFinite(loss)?' <small>%</small>':''}</dd></div>
 </dl>`;
}
function reviewSummary(r, fastest) {
 const limited=r.review?.insights?.status==='limited';
 return `<section class="review-summary" id="review-summary" aria-label="${t('本组概览','Set overview')}"><div id="review-summary-body">${reviewSummaryBody(r,fastest)}</div>
 ${limited?`<button class="review-text-action" type="button" data-action="insight-quality">${t('查看需要核对的地方','See what to check')}</button>`:''}</section>`;
}
function syncRepSwitcher(scrollInto=true){
 const nav=$('rep-switcher');
 if(!nav||!S.current)return;
 const reps=conc(S.current),sel=S.selectedRep;
 nav.querySelectorAll('[data-select-rep]').forEach(btn=>{
  const v=btn.dataset.selectRep==='all'?'all':Number(btn.dataset.selectRep);
  const act=v===sel;
  btn.classList.toggle('active',act);
  btn.setAttribute('aria-pressed',String(act));
 });
 const prev=nav.querySelector('[data-rep-step="-1"]'),next=nav.querySelector('[data-rep-step="1"]');
 if(prev)prev.disabled=typeof sel==='number'&&sel<=reps[0]?.rep_number;
 if(next)next.disabled=typeof sel==='number'&&sel>=reps.at(-1)?.rep_number;
 const rail=$('rs-rail'),wrap=$('rs-rail-wrap');
 if(rail&&wrap){
  if(scrollInto&&typeof sel==='number'){
   const actEl=rail.querySelector(`[data-select-rep="${sel}"]`);
   if(actEl){
    const target=actEl.offsetLeft-rail.clientWidth/2+actEl.offsetWidth/2;
    rail.scrollTo({left:Math.max(0,target),behavior:'smooth'});
   }
  }
  const syncFade=()=>{
   wrap.classList.toggle('fade-left',rail.scrollLeft>4);
   wrap.classList.toggle('fade-right',rail.scrollLeft+rail.clientWidth<rail.scrollWidth-4);
  };
  if(!rail.dataset.fadeBound){rail.addEventListener('scroll',syncFade,{passive:true});rail.dataset.fadeBound='1';}
  requestAnimationFrame(syncFade);
 }
}
function updateSpeedCursor(frame){
 const cursor=$('speed-cursor'),a=S.current?.analysis;
 if(!cursor||!a)return;
 const frames=a.frame_indices||[],left=Number(cursor.dataset.left||36),width=Number(cursor.dataset.width||412);
 const x=left+Math.min(1,Math.max(0,(frame||0)/Math.max(1,frames.at(-1)||1)))*width;
 cursor.setAttribute('x1',x);cursor.setAttribute('x2',x);
}
function detectStickingPoint(r,repPhase){
 const a=r.analysis,{start_frame:start,end_frame:end}=repPhase;
 const frames=a.frame_indices||[],vs=a.velocities||[],bp=a.bar_path||[];
 const first=sampleIndex(frames,start),last=sampleIndex(frames,end);
 // undefined: insufficient data. null: evaluated without a candidate.
 if(first<0||last<first)return;
 const expected=Math.max(1,end-start+1);
 const samples=[];
 let maxSpeed=0;
 for(let i=first;i<=last;i++){
  const v=vs[i],pos=bp[i];
  if(!Number.isFinite(v)||!Number.isFinite(pos?.[0])||!Number.isFinite(pos?.[1]))continue;
  samples.push({frame:frames[i],v,pos});
  maxSpeed=Math.max(maxSpeed,v);
 }
 if(samples.length<7||samples.length/expected<0.75||maxSpeed<0.25)return;
 const peaks=[],valleys=[];
 let direction=0,flatStart=0;
 for(let i=1;i<samples.length;i++){
  const next=Math.sign(samples[i].v-samples[i-1].v);
  if(!next)continue;
  const turningPoint=Math.floor((flatStart+i-1)/2);
  if(direction===1&&next===-1)peaks.push(turningPoint);
  if(direction===-1&&next===1)valleys.push(turningPoint);
  direction=next;
  flatStart=i;
 }
 // A local rebound is sufficient. It need not exceed the earlier peak.
 const laterPeak=new Array(peaks.length+1).fill(-Infinity);
 for(let i=peaks.length-1;i>=0;i--)laterPeak[i]=Math.max(laterPeak[i+1],samples[peaks[i]].v);
 let peak=0,earlierPeak=-Infinity,best=null;
 const minIdx=Math.max(2,Math.floor(samples.length*0.12));
 const maxIdx=Math.min(samples.length-3,Math.floor(samples.length*0.88));
 for(const i of valleys){
  while(peaks[peak]<i)earlierPeak=Math.max(earlierPeak,samples[peaks[peak++]].v);
  const v=samples[i].v,rebound=laterPeak[peak];
  const peakSpeed=Math.max(earlierPeak,rebound);
  if(i<minIdx||i>maxIdx||v<=0||peakSpeed<0.25||earlierPeak<Math.max(0.18,peakSpeed*0.28))continue;
  if(samples[i].frame-samples[i-1].frame>2||samples[i+1].frame-samples[i].frame>2)continue;
  if(earlierPeak-v>=Math.max(0.04,earlierPeak*0.10)&&rebound-v>=Math.max(0.06,rebound*0.12)){
   if(!best||v<best.v)best=samples[i];
  }
 }
 if(!best)return null;
 const baseY=samples[0].pos[1],rom=repPhase.range_of_motion;
 const heightM=Math.max(0,best.pos[1]-baseY);
 const heightCm=heightM*100;
 const heightPct=rom>0.05&&heightM<=rom?Math.round(heightM/rom*100):null;
 const pxX=best.pos[0]/a.meters_per_pixel_h;
 const pxY=r.seed.height-best.pos[1]/a.meters_per_pixel_v;
 const bottomPxY=r.seed.height-baseY/a.meters_per_pixel_v;
 const plateRadiusPx=(a.calibration_details?.horizontal_diameter_px||(a.plate_diameter_m/a.meters_per_pixel_h)||80)/2;
 return {rep:repPhase.rep_number,frame:best.frame,speed:best.v,heightCm,heightPct,pxX,pxY,bottomPxY,plateRadiusPx};
}
function computeSetKinematics(r){
 if(r._kinematics)return r._kinematics;
 const a=r.analysis,all=a.repetitions||[],reps=conc(r),pauses=r.review?.pauses||[];
 const weightKg=Number(r.metadata?.weight_kg);
 const canEstimatePower=Number.isFinite(weightKg)&&weightKg>0;
 const frames=a.frame_indices||[],vs=a.velocities||[];
 const perRep=reps.map(rep=>{
  const ecc=all.find(p=>p.kind==='eccentric'&&p.rep_number===rep.rep_number);
  const bPause=pauses.find(p=>p.rep_number===rep.rep_number&&p.position==='bottom');
  const stick=detectStickingPoint(r,rep);
  let meanPower=null,peakPower=null;
  if(canEstimatePower&&Number.isFinite(rep.average_velocity)){
   meanPower=weightKg*9.80665*Math.max(0,rep.average_velocity);
   const first=sampleIndex(frames,rep.start_frame),last=sampleIndex(frames,rep.end_frame);
   if(first>=0&&Number.isFinite(a.fps)&&a.fps>0){
    for(let i=first+1;i<last;i++){
     if(frames[i+1]!==frames[i]+1||frames[i-1]!==frames[i]-1||
      !Number.isFinite(vs[i-1])||!Number.isFinite(vs[i])||!Number.isFinite(vs[i+1]))continue;
     const acc=Math.max(-9.8,Math.min(18,(vs[i+1]-vs[i-1])*a.fps/2));
     const p=weightKg*Math.max(0,9.80665+acc)*Math.max(0,vs[i]);
     peakPower=Math.max(peakPower??0,p);
    }
   }
  }
  return {
   rep:rep.rep_number,
   eccS:ecc?ecc.duration_ms/1000:null,
   pauseS:bPause?bPause.duration_ms/1000:0,
   concS:rep.duration_ms/1000,
   stick,
   meanPower,
   peakPower
  };
 });
 const validEcc=perRep.map(x=>x.eccS).filter(Number.isFinite);
 const avgEccS=validEcc.length?validEcc.reduce((s,v)=>s+v,0)/validEcc.length:null;
 const avgPauseS=perRep.length?perRep.reduce((s,x)=>s+x.pauseS,0)/perRep.length:0;
 const avgConcS=perRep.length?perRep.reduce((s,x)=>s+x.concS,0)/perRep.length:0;
 const sticks=perRep.map(x=>x.stick).filter(Boolean);
 const worstStick=sticks.length?sticks.reduce((b,x)=>x.speed<b.speed?x:b,sticks[0]):null;
 const means=perRep.map(x=>x.meanPower).filter(Number.isFinite);
 const peaks=perRep.map(x=>x.peakPower).filter(Number.isFinite);
 const avgPower=means.length?means.reduce((s,x)=>s+x,0)/means.length:null;
 const maxPower=peaks.length?Math.max(...peaks):null;
 r._kinematics={perRep,avgEccS,avgPauseS,avgConcS,sticks,worstStick,avgPower,maxPower};
 return r._kinematics;
}
function renderSpeedExtras(r){
 const slot=$('speed-extras');
 if(!slot||!r)return;
 const kin=computeSetKinematics(r);
 if(!kin.perRep.length){slot.innerHTML='';return;}
 const isSingle=S.selectedRep!=='all'&&kin.perRep.length>1;
 const cur=isSingle?kin.perRep.find(x=>x.rep===Number(S.selectedRep)):(kin.perRep.length===1?kin.perRep[0]:null);
 const stick=cur?cur.stick:kin.worstStick;
 const ecc=cur?cur.eccS:kin.avgEccS;
 const pau=cur?cur.pauseS:kin.avgPauseS;
 const con=cur?cur.concS:kin.avgConcS;
 const avgP=cur?cur.meanPower:kin.avgPower;
 const peakP=cur?cur.peakPower:kin.maxPower;

 let stickHtml='';
 if(stick){
  const hint=window.OpenVBTPose?.stickingHint?.(stick.frame,stick.rep);
  const ang=hint?null:window.OpenVBTPose?.anglesAt?.(stick.frame);
  const angleRow=hint
   ?`<div class="sr-fact-row"><span>${t('此时姿态','Pose here')}</span><b>${esc(hint)}</b></div>`
   :(ang&&Number.isFinite(ang.knee_flexion)&&Number.isFinite(ang.torso_inclination)
    ?`<div class="sr-fact-row"><span>${t('此时姿态','Pose here')}</span><b>${t(`膝 ${Math.round(ang.knee_flexion)}° · 躯干 ${Math.round(ang.torso_inclination)}°`,`Knee ${Math.round(ang.knee_flexion)}° · Torso ${Math.round(ang.torso_inclination)}°`)}</b></div>`
    :'');
  const W=r.seed.width,H=r.seed.height;
  const sw=Math.max(2,W/160),dash=`${(W/50).toFixed(1)} ${(W/70).toFixed(1)}`;
  const padX=W*0.06,xLine=W*0.16;
  const photoHtml=r.has_video
   ?`<button type="button" class="stick-frame-btn" data-stick-seek="${stick.frame}" data-stick-rep="${stick.rep}" aria-label="${t(`回看卡点帧 F${stick.frame}`,`Jump to sticking frame F${stick.frame}`)}">
      <img src="/api/keyframe/${r.id}/${stick.frame}.jpg" alt="${t(`第 ${stick.rep} 次粘滞点 F${stick.frame}`,`Rep ${stick.rep} sticking point F${stick.frame}`)}">
      <svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
       <line x1="${padX}" x2="${W-padX}" y1="${stick.bottomPxY.toFixed(1)}" y2="${stick.bottomPxY.toFixed(1)}" stroke="#ff6c02" stroke-width="${sw.toFixed(1)}" stroke-dasharray="${dash}" opacity="0.92"/>
       <line x1="${xLine}" x2="${xLine}" y1="${stick.bottomPxY.toFixed(1)}" y2="${stick.pxY.toFixed(1)}" stroke="#ffffff" stroke-width="${(sw*1.5).toFixed(1)}" opacity="0.8"/>
       <line x1="${xLine}" x2="${xLine}" y1="${stick.bottomPxY.toFixed(1)}" y2="${stick.pxY.toFixed(1)}" stroke="#8b3dff" stroke-width="${sw.toFixed(1)}"/>
       <line x1="${padX}" x2="${W-padX}" y1="${stick.pxY.toFixed(1)}" y2="${stick.pxY.toFixed(1)}" stroke="#8b3dff" stroke-width="${(sw*1.1).toFixed(1)}"/>
       <circle cx="${stick.pxX.toFixed(1)}" cy="${stick.pxY.toFixed(1)}" r="${Math.max(18,stick.plateRadiusPx).toFixed(1)}" fill="none" stroke="#8b3dff" stroke-width="${(sw*1.5).toFixed(1)}"/>
       <circle cx="${stick.pxX.toFixed(1)}" cy="${stick.pxY.toFixed(1)}" r="${(sw*2.2).toFixed(1)}" fill="#8b3dff" stroke="#fff" stroke-width="${(sw*0.9).toFixed(1)}"/>
      </svg>
      <span class="sf-chip">${t(`F${stick.frame} · 点看回放`,`F${stick.frame} · Replay`)}</span>
     </button>`:'';
  const pillText=t(`第 ${stick.rep} 次粘滞点`,`Rep ${stick.rep} sticking pt`);
  const heightText=stick.heightPct!=null
   ?t(`离底 ${fmt(stick.heightCm,0)} cm (${stick.heightPct}%)`,`${fmt(stick.heightCm,0)} cm up (${stick.heightPct}%)`)
   :t(`离底 ${fmt(stick.heightCm,0)} cm`,`${fmt(stick.heightCm,0)} cm up`);
  stickHtml=`<div class="stick-photo-card${r.has_video?'':' no-video'}">
   ${photoHtml}
   <div class="stick-right">
    <div>
     <div class="sr-top"><span class="sr-pill">${pillText}</span>${!cur&&kin.sticks.length>1?`<span class="sr-count">${t(`${kin.sticks.length}/${kin.perRep.length} 次出现`,`${kin.sticks.length}/${kin.perRep.length} reps`)}</span>`:''}</div>
     <div class="sr-speed">${fmt(stick.speed,2)} <small>m/s</small></div>
     <div class="sr-facts">
      <div class="sr-fact-row"><span>${t('卡点高度','Height')}</span><b>${heightText}</b></div>
      ${angleRow}
     </div>
    </div>
    ${r.has_video?`<button type="button" class="sr-jump-btn" data-stick-seek="${stick.frame}" data-stick-rep="${stick.rep}">${t('回看卡点瞬间 ›','Jump to frame ›')}</button>`:''}
   </div>
  </div>`;
 }else{
  const assessed=cur?cur.stick!==undefined:kin.perRep.every(x=>x.stick!==undefined);
  const smoothText=assessed
   ?(cur?t(`第 ${cur.rep} 次全程加速连贯`,`Rep ${cur.rep} accelerated smoothly`):t('整组加速连贯，无明显减速谷','Smooth acceleration with no dip'))
   :t('当前速度数据不足以判断','Not enough velocity data to judge');
  stickHtml=`<div class="smooth-bar"><span class="smooth-badge">${assessed?t('顺畅通过','Smooth lift'):t('卡点待核对','Needs check')}</span><span class="smooth-text">${smoothText}</span></div>`;
 }

 const hasEcc=Number.isFinite(ecc)&&ecc>0.05;
 const tot=(hasEcc?ecc:0)+pau+con||1;
 const tempoVal=hasEcc?`${fmt(ecc,1)} · ${fmt(pau,1)} · ${fmt(con,1)}s`:`${fmt(pau,1)} · ${fmt(con,1)}s`;
 const tempoSub=hasEcc
  ?t(`下放 ${fmt(ecc,1)}s · 底部停顿 ${fmt(pau,1)}s · 举起 ${fmt(con,2)}s`,`Ecc ${fmt(ecc,1)}s · Pause ${fmt(pau,1)}s · Conc ${fmt(con,2)}s`)
  :t(`底部停顿 ${fmt(pau,1)}s · 举起 ${fmt(con,2)}s`,`Pause ${fmt(pau,1)}s · Conc ${fmt(con,2)}s`);
 const powerBox=avgP!=null
  ?`<div class="sm-box"><div class="sm-row"><span class="sm-k">${t('杠铃功率估算','Est. power')}</span><span class="sm-v">${Math.round(avgP)} W</span></div><div class="sm-power-foot"><span class="sm-sub">${peakP!=null?`${t('峰值','Peak')} <b>${Math.round(peakP)} W</b>`:t('平均举升功率','Mean')}</span><button type="button" class="sm-weight-pill" data-action="quick-weight">${esc(weightLabel(r.metadata.weight_kg,0))} ✎</button></div></div>`
  :'';
 const hasWeight=Number.isFinite(Number(r.metadata?.weight_kg))&&Number(r.metadata.weight_kg)>0;
 const weightCta=avgP==null&&!hasWeight
  ?`<button type="button" class="sm-box sm-weight-cta" data-action="quick-weight"><div class="sm-row"><span class="sm-k">${t('杠铃功率 / 1RM','Power / 1RM')}</span><span class="sm-cta-pill">+ ${t('填重量','Add load')}</span></div><div class="sm-sub">${t('补填重量解锁功率与战报 LVP','Log load for power & 1RM')}</div></button>`
  :'';
 const rightBox=powerBox||weightCta;

 slot.innerHTML=`${stickHtml}
  <div class="speed-sub-metrics${rightBox?' cols-2':' cols-1'}">
   <div class="sm-box">
    <div class="sm-row"><span class="sm-k">${t('节奏 Tempo','Tempo')}</span><span class="sm-v">${tempoVal}</span></div>
    <div class="tempo-bar">${hasEcc?`<i style="width:${(ecc/tot*100).toFixed(0)}%;background:#ff6c02"></i>`:''}<i style="width:${(pau/tot*100).toFixed(0)}%;background:#a8a296"></i><i style="width:${(con/tot*100).toFixed(0)}%;background:#2f66c7"></i></div>
    <div class="sm-sub">${tempoSub}</div>
   </div>
   ${rightBox}
  </div>`;
}
function selectRep(val,{seekVideo=true,scrollRail=true,scrollToVideo=false}={}){
 const r=S.current;
 if(!r)return;
 const reps=conc(r);
 const next=val==='all'||val==null||reps.length<2?'all':Number(val);
 S.selectedRep=next;
 const fastest=settings.lossEnabled&&settings.lossBasis==='fastest_last';
 if($('review-summary-body'))$('review-summary-body').innerHTML=reviewSummaryBody(r,fastest);
 syncRepSwitcher(scrollRail);
 renderTrajectoryCard(r);
 const kin=computeSetKinematics(r);
 const activeStick=typeof next==='number'?kin.perRep.find(x=>x.rep===next)?.stick:kin.worstStick;
 const targetRep=typeof next==='number'?reps.find(x=>x.rep_number===next):null;
 const speedWrap=$('speed-chart-wrap');
 if(speedWrap){
  speedWrap.innerHTML=speedChart(r.analysis,next,activeStick);
  updateSpeedCursor(seekVideo&&targetRep?targetRep.start_frame:(S.motionFrame||0));
 }
 renderSpeedExtras(r);
 const speedBadge=$('speed-scope-badge');
 if(speedBadge){
  speedBadge.textContent=next==='all'?t(`1–${reps.length} 次`,`Reps 1–${reps.length}`):t(`锁定第 ${next} 次`,`Rep ${next}`);
  speedBadge.classList.toggle('is-single',next!=='all');
 }
 window.OpenVBTPose?.setSelectedRep?.(next);
 if(seekVideo&&targetRep){
  $('review-video')?.pause();
  seek(targetRep.start_frame,next,{scroll:scrollToVideo,focusVideo:scrollToVideo,syncRep:false});
 }
}
function bindSpeedScrub(r){
 const wrap=$('speed-chart-wrap');
 if(!wrap)return;
 const reps=conc(r),frames=r.analysis.frame_indices||[],maxFrame=Math.max(1,frames.at(-1)||1);
 if(reps.length<2)return;
 const centers=reps.map(rep=>({rep:rep.rep_number,norm:((rep.start_frame+rep.end_frame)/2)/maxFrame}));
 const pickFromClientX=clientX=>{
  const svgEl=wrap.querySelector('svg');
  if(!svgEl)return;
  const rect=svgEl.getBoundingClientRect();
  if(!rect.width)return;
  const padL=36/460*rect.width,padR=12/460*rect.width;
  const norm=Math.min(1,Math.max(0,(clientX-rect.left-padL)/Math.max(1,rect.width-padL-padR)));
  let best=centers[0],bestDist=Infinity;
  for(const c of centers){const d=Math.abs(c.norm-norm);if(d<bestDist){bestDist=d;best=c;}}
  if(best&&S.selectedRep!==best.rep)selectRep(best.rep,{seekVideo:true,scrollRail:true,scrollToVideo:false});
 };
 let down=false,startX=0,startY=0,scrubbing=false;
 wrap.addEventListener('pointerdown',e=>{
  if(e.button!==0&&e.pointerType==='mouse')return;
  down=true;scrubbing=false;startX=e.clientX;startY=e.clientY;
 });
 wrap.addEventListener('pointermove',e=>{
  if(!down)return;
  const dx=Math.abs(e.clientX-startX),dy=Math.abs(e.clientY-startY);
  if(!scrubbing){
   if(dx>8&&dx>dy*1.2){scrubbing=true;try{wrap.setPointerCapture(e.pointerId);}catch(_){}}
   else if(dy>10){down=false;return;}
   else return;
  }
  pickFromClientX(e.clientX);
 });
 const finish=e=>{
  if(!down)return;
  const wasScrub=scrubbing;
  down=false;scrubbing=false;
  if(!wasScrub&&Math.abs(e.clientX-startX)<10&&Math.abs(e.clientY-startY)<10)pickFromClientX(e.clientX);
 };
 wrap.addEventListener('pointerup',finish);
 wrap.addEventListener('pointercancel',()=>{down=false;scrubbing=false;});
}
function renderDetail(r){
 const sameRecord=$('review-page')?.dataset.record===r.id;
 const pathLayer=$('show-overlay')?.getAttribute('aria-pressed')??'true';
 const poseLayer=$('pose-visible')?.getAttribute('aria-pressed')??'false';
 const expanded=new Set(sameRecord?[...$('review-page').querySelectorAll('details[id][open]')].map(d=>d.id):[]);
 const playbackRate=$('playback-rate')?.value;
 cancelAnimationFrame(animation);
 $('review-video')?.pause();
 S.current=r;
 const a=r.analysis,reps=conc(r),m=r.metadata;
 if(!sameRecord){S.phase='concentric';S.trackScope='cycle';S.selectedRep='all';}
 const limit={enabled:settings.lossEnabled,limit:settings.lossLimit,basis:settings.lossBasis};
 const loss=a.velocity_loss;
 const facts=r.review?.insights;
 const fastest=limit.enabled&&limit.basis==='fastest_last';
 const compared=fastest?facts?.speed?.fastest_last_loss_pct:loss;
 const showLoss=facts?.status!=='limited'&&Number.isFinite(compared);
 const reached=showLoss&&limit.enabled&&compared>=limit.limit;
 const label=fastest?t('最快→末次','Best→last'):limit.enabled?t('首末次','1st→last'):compared<0?t('提速','Gain'):t('掉速','Loss');
 const rounded=fmt(limit.enabled?compared:Math.abs(compared),1);
 const percent=limit.enabled&&!reached&&Number(rounded)>=limit.limit?`<${limit.limit}%`:`${rounded}%`;
 const lossBadge=showLoss
  ?`<span class="review-loss${reached?' warning':''}">${label} ${esc(percent)}${reached?`<small>${t('达提醒线','Alert')}</small>`:''}</span>`:'';
 const ttl=displayTitle(m.title);
 $('main').innerHTML=`<div id="review-page" data-record="${r.id}">
 <header class="review-heading"><a class="review-back" href="#history" aria-label="${t('全部训练','All sets')}">${icon('back')}</a>
  <h1 translate="no" title="${esc(ttl)}">${esc(ttl)}</h1>${lossBadge}
 </header>
 <div class="review-grid"><div class="player-panel">
  ${r.has_video?`<div class="video-layer-controls" role="group" aria-label="${t('视频图层','Video layers')}"><strong>${t('视频回放','Video replay')}</strong>
   <button type="button" class="chip layer-path" id="show-overlay" aria-pressed="${sameRecord?pathLayer:'true'}" aria-controls="path-overlay">${t('轨迹画线','Bar path')}</button>
   <button type="button" class="chip layer-pose" id="pose-visible" aria-pressed="${sameRecord?poseLayer:'false'}" aria-controls="pose-overlay" disabled>${t('关节骨架','Skeleton')}</button>
  </div>`:''}
  <div class="video-stage">${r.has_video?`<video id="review-video" controls playsinline preload="metadata" src="${r.media_url}" ${r.poster_url?'poster="'+r.poster_url+'"':''}></video>
   <svg id="path-overlay" class="path-overlay" viewBox="0 0 ${r.seed.width} ${r.seed.height}" preserveAspectRatio="xMidYMid meet" aria-hidden="true"></svg>`:`<div class="video-unavailable">${t('本组未保留原视频。','Source video was not kept.')}</div>`}</div>
  ${r.has_video?`<div class="player-live-hud" id="player-live-hud"><span id="hud-frame">F0</span><span id="hud-phase">${t('待播放','Ready')}</span><b id="hud-speed">— m/s</b><span id="hud-angles" hidden></span></div>
   <div class="video-export-bar"><button type="button" class="button small" data-action="export-video">${icon('download')}<span>${t('导出轨迹视频','Export overlay video')}</span></button><button type="button" class="button small" data-training="highlight">${t('精彩片段','Highlight clip')}</button></div>
   <div id="export-status" class="export-status" role="status" hidden></div><div id="highlight-status" class="export-status" role="status" hidden></div>`:''}
 </div></div>
 ${repSwitcher(r)}
 ${reviewSummary(r,fastest)}
 <div id="set-brief-slot">${window.OpenVBTInsights.brief(r,null,limit,settings.language)}</div>
 <div class="review-analysis">
  <div id="pose-slot"></div>
  <section class="panel analysis-panel path-card" id="path-analysis">
   <div class="charts-head">
    <div class="charts-title-group"><h2>${t('位移轨迹','Bar path')}</h2><span id="motion-label" class="chart-scope-badge"></span></div>
    <span id="path-hint" class="chart-caption">${t('等比例网格 10 cm','10 cm grid')}</span>
   </div>
   <div class="path-card-grid">
    <div class="path-canvas-box">
     <div id="trajectory-chart"></div>
     <div class="path-mini-legend">${pathLegend()}</div>
    </div>
    <div id="path-stats" class="path-stats-col"></div>
   </div>
  </section>
  <section class="panel analysis-panel speed-card" id="speed-analysis">
   <div class="charts-head">
    <div class="charts-title-group"><h2>${t('速度曲线','Velocity curve')}</h2>${reps.length>=2?`<span id="speed-scope-badge" class="chart-scope-badge${S.selectedRep!=='all'?' is-single':''}">${S.selectedRep==='all'?t(`1–${reps.length} 次`,`Reps 1–${reps.length}`):t(`锁定第 ${S.selectedRep} 次`,`Rep ${S.selectedRep}`)}</span>`:''}</div>
    <span class="chart-caption">${reps.length>=2?t('点击或左右拖扫选次','Tap or scrub to pick rep'):'m/s · s'}</span>
   </div>
   <div id="speed-chart-wrap" class="speed-chart-wrap">${speedChart(a,S.selectedRep,S.selectedRep==='all'?computeSetKinematics(r).worstStick:computeSetKinematics(r).perRep.find(x=>x.rep===S.selectedRep)?.stick)}</div>
   <div id="speed-extras"></div>
  </section>
 </div>
 <div class="review-sections">
 <details class="review-section" id="review-replays"><summary>${t('逐次明细与高级回看','Per-rep breakdown & replay')} <small>${t('速度/行程/时长、停顿、逐帧截屏','Velocity/ROM/time, pauses, frame step')}</small></summary><div class="review-section-body review-reps">
  <div class="section-head phase-head"><h3>${t('逐次动作明细','Per-rep table')}</h3><div class="chips"><button class="chip ${S.phase==='concentric'?'active':''}" data-phase="concentric" aria-pressed="${S.phase==='concentric'}">${t('举起','Lift')}</button><button class="chip ${S.phase==='eccentric'?'active':''}" data-phase="eccentric" aria-pressed="${S.phase==='eccentric'}">${t('下放','Lower')}</button></div></div>
  <div class="phase-list">${phaseRows(r)}</div>
  <p class="chart-caption">${t('点击任意一次直接跳到对应画面；下放速度保留负号，行程按绝对值展示。','Tap any rep to seek. Lowering velocity is negative; ROM is shown as magnitude.')}</p>
  <div id="review-extra-data"></div>
  ${r.has_video?`<div class="frame-tools" id="review-frame-tools">
   <div class="frame-position"><label for="frame-range">${t('逐帧定位与截屏','Frame scrubber & snapshot')}</label><span aria-hidden="true"><b id="current-frame">0</b> / ${r.seed.frames-1}</span></div>
   <input id="frame-range" type="range" min="0" max="${r.seed.frames-1}" step="1" value="0">
   <div class="frame-buttons">
    <div class="frame-step-buttons" role="group" aria-label="${t('逐帧查看','Frame stepping')}">
     <button class="button small" type="button" data-step="-1" aria-keyshortcuts="ArrowLeft">${icon('back')}<span>${t('后退一帧','Prev frame')}</span></button>
     <button class="button small" type="button" data-step="1" aria-keyshortcuts="ArrowRight"><span>${t('前进一帧','Next frame')}</span>${icon('arrow')}</button>
    </div>
    <a class="button small" id="snapshot-link" href="/api/keyframe/${r.id}/0.jpg?download=1" download>${icon('download')}<span>${t('下载当前帧','Save frame')}</span></a>
   </div>
  </div>`:''}
  <div class="player-controls">
   <label><input type="checkbox" id="all-trajectories" ${S.trackScope==='all'?'checked':''}>${t('整组轨迹','Full-set path')}</label>
   <label ${r.has_video?'':'hidden'}>${t('播放速度','Speed')}<select id="playback-rate"><option value=".25">0.25×</option><option value=".5">0.5×</option><option value="1" selected>1×</option></select></label>
  </div>
 </div></details>
 <details class="review-section" id="review-record"><summary>${t('记录、导出与质量','Notes, export & quality')} <small>${t('训练笔记、视频导出、选片核对','Notes, video export, plate check')}</small></summary><div class="review-section-body">
  <div class="review-record-meta"><p>${exerciseLabel(m.exercise)}${m.weight_kg==null?'':' · '+weightLabel(m.weight_kg,1)} · ${datetime(r.created_at)}${m.rpe!=null?' · RPE '+fmt(m.rpe,1):''}</p><button type="button" class="button small" data-action="edit">${t('编辑记录','Edit set')}</button></div>
  ${m.tags?.length?`<div class="record-tags">${m.tags.map(id=>`<span class="badge neutral" translate="no">${esc(tagName(id))}</span>`).join('')}</div>`:''}
  <div class="review-export-actions"><a class="button small" href="/api/export/${r.id}?format=csv" download>${icon('download')}CSV</a><a class="button small" href="/api/export/${r.id}?format=json" download>JSON</a></div>
  <div class="panel cream"><h3>${t('训练笔记','Training notes')}</h3><p class="notes"${m.notes?' translate="no"':''}>${esc(m.notes||t('记下本次动作感受、重量调整或下一次要注意的细节。','Note how the set felt, load tweaks, or cues for next time.'))}</p><button class="button small" data-action="edit">${m.notes?t('编辑笔记','Edit notes'):t('添加笔记','Add notes')}</button><div class="metadata-line"><span>${t('分析耗时','Elapsed')} ${fmt(r.elapsed_s,1)} s</span><span>${t('种子帧','Seed')} F${r.seed.frame}</span><span>${t('片径','Plate')} ${fmt(a.plate_diameter_m*100,1)} cm</span><span>${t('标定','Scale')} ${fmt(a.calibration_details?.horizontal_diameter_px,0)} × ${fmt(a.calibration_details?.vertical_diameter_px,0)} px</span></div><div class="inline-delete-tools"><button class="danger-link" data-delete="${r.id}">${t('删除这条记录','Delete set')}</button>${r.has_video?`<button class="danger-link" data-delete="${r.id}" data-mode="video">${t('只删视频，保留分析','Delete video only')}</button>`:''}</div></div>
  <details class="quality-subdetails" id="review-quality"><summary>${t('选片与数据质量核对','Plate & tracking quality')}</summary>${qualityNote(r)}</details>
 </div></details>
 </div></div>`;
 for(const id of expanded){if($(id))$(id).open=true;}
 renderTrajectoryCard(r);
 renderSpeedExtras(r);
 syncRepSwitcher(false);
 bindSpeedScrub(r);
 updateTrajectory(r,0);
 addReviewTools(r);
 bindPlayer(r);
 if(sameRecord&&playbackRate&&$('review-video')){
  $('playback-rate').value=playbackRate;
  $('review-video').playbackRate=Number(playbackRate);
 }
 window.OpenVBTTraining.afterDetail(r);
 window.OpenVBTPose.mount(r);
 if(S.selectedRep!=='all')window.OpenVBTPose.setSelectedRep(S.selectedRep);
}
function refreshDetail(record){
 const time=$('review-video')?.currentTime;
 renderDetail(record);
 const video=$('review-video');
 if(video&&time!=null)video.currentTime=time;
}
function speedChart(a,selectedRep='all',activeStick=null){
 const frames=a.frame_indices||[],vs=a.velocities||[];
 const valid=vs.filter(x=>x!=null&&Number.isFinite(x));
 const [lo,hi]=extrema(valid);
 const w=460,h=158,L=36,R=12,T=22,B=24,iw=w-L-R,ih=h-T-B;
 const xMax=Math.max(1,frames.at(-1)||0)/a.fps;
 let yMin=Math.min(-.1,lo*1.12),yMax=Math.max(.1,hi*1.18);
 if(yMax-yMin<.1)yMax=yMin+.2;
 const xx=x=>L+(x/xMax)*iw, yy=y=>T+(yMax-y)/(yMax-yMin)*ih;
 const isSingle=selectedRep!=='all';
 let body='';
 for(let k=0;k<=4;k++){
  const y=yMin+(yMax-yMin)*k/4;
  body+=`<line x1="${L}" x2="${w-R}" y1="${yy(y).toFixed(1)}" y2="${yy(y).toFixed(1)}" stroke="#14141418" stroke-width="1"/><text x="${L-6}" y="${(yy(y)+3).toFixed(1)}" text-anchor="end" fill="#70737a" font-size="9" font-family="Rubik">${fmt(y,1)}</text>`;
 }
 body+=`<text x="${L}" y="12" font-size="9" fill="#70737a">m/s</text><text x="${L}" y="${h-6}" font-size="9" fill="#70737a">0</text><text x="${w-R}" y="${h-6}" text-anchor="end" font-size="9" fill="#70737a">${fmt(xMax,xMax<30?1:0)} s</text>`;
 if(yMin<0&&yMax>0)body+=`<line x1="${L}" x2="${w-R}" y1="${yy(0).toFixed(1)}" y2="${yy(0).toFixed(1)}" stroke="#14141460" stroke-width="1"/>`;
 const allPhases=a.repetitions||[];
 if(isSingle){
  const targetPhases=allPhases.filter(p=>p.rep_number===Number(selectedRep));
  if(targetPhases.length){
   const sF=Math.min(...targetPhases.map(p=>p.start_frame)),eF=Math.max(...targetPhases.map(p=>p.end_frame));
   const x1=xx(sF/a.fps),x2=xx(eF/a.fps);
   body+=`<rect x="${x1.toFixed(1)}" y="${T}" width="${Math.max(6,x2-x1).toFixed(1)}" height="${ih}" rx="4" fill="#ff6c0218"/>`;
  }
 }
 const drawLine=(pts,color,sw,op=1)=>{
  let d='',last=null;
  const maxGap=1.5/a.fps,stride=Math.max(1,Math.floor(pts.length/1200));
  for(let i=0;i<pts.length;i++){
   const p=pts[i];
   if(!p||p[1]==null||!Number.isFinite(p[1])){last=null;continue;}
   if(i%stride&&i!==pts.length-1)continue;
   const continuous=last!=null&&(p[0]-last<=maxGap*stride);
   d+=`${continuous?'L':'M'}${xx(p[0]).toFixed(2)},${yy(p[1]).toFixed(2)} `;
   last=p[0];
  }
  if(d)body+=`<path d="${d}" stroke="${color}" stroke-width="${sw}" stroke-opacity="${op}" fill="none" stroke-linejoin="round" stroke-linecap="round"/>`;
 };
 drawLine(frames.map((f,i)=>[f/a.fps,vs[i]]),'#96999f',1.2,isSingle?0.35:0.55);
 for(const p of allPhases){
  const pts=frames.flatMap((f,i)=>f>=p.start_frame&&f<=p.end_frame?[[f/a.fps,vs[i]]]:[]);
  const hit=!isSingle||p.rep_number===Number(selectedRep);
  const sw=p.kind==='concentric'?(isSingle&&hit?2.5:2.0):(isSingle&&hit?1.85:1.4);
  drawLine(pts,MOTION_COLOR[p.kind],sw,hit?1:0.22);
 }
 const reps=allPhases.filter(p=>p.kind==='concentric');
 reps.forEach((rep,idx)=>{
  let bestF=(rep.start_frame+rep.end_frame)/2,bestV=-Infinity;
  for(let i=0;i<frames.length;i++){
   const f=frames[i];
   if(f<rep.start_frame||f>rep.end_frame)continue;
   const v=vs[i];
   if(Number.isFinite(v)&&v>bestV){bestV=v;bestF=f;}
  }
  if(!Number.isFinite(bestV))return;
  const px=xx(bestF/a.fps),py=yy(bestV);
  const isSel=isSingle&&rep.rep_number===Number(selectedRep);
  const showTag=reps.length<=8||idx===0||idx===reps.length-1||rep.rep_number%5===0||isSel;
  if(isSel){
   const bx=Math.min(w-R-38,Math.max(L+38,px));
   body+=`<circle cx="${px.toFixed(1)}" cy="${py.toFixed(1)}" r="3.4" fill="#ff6c02" stroke="#141414" stroke-width="1.2"/>`;
   body+=`<rect x="${(bx-38).toFixed(1)}" y="2" width="76" height="16" rx="4" fill="#141414"/><text x="${bx.toFixed(1)}" y="13" text-anchor="middle" fill="#fff" font-size="9.5" font-weight="700" font-family="Rubik">#${rep.rep_number} · ${fmt(rep.average_velocity,2)}</text>`;
  }else if(showTag){
   body+=`<text x="${px.toFixed(1)}" y="${Math.max(T+8,py-5).toFixed(1)}" text-anchor="middle" fill="${isSingle?'#70737a':'#244d96'}" fill-opacity="${isSingle?0.45:0.9}" font-size="9.5" font-weight="700" font-family="Rubik">${rep.rep_number}</text>`;
  }
 });
 if(activeStick&&Number.isFinite(activeStick.speed)){
  const sx=xx(activeStick.frame/a.fps),sy=yy(activeStick.speed),y0=yy(0);
  const bx=Math.min(w-R-34,Math.max(L+34,sx));
  body+=`<line x1="${sx.toFixed(1)}" y1="${sy.toFixed(1)}" x2="${sx.toFixed(1)}" y2="${y0.toFixed(1)}" stroke="#8b3dff" stroke-width="1.3" stroke-dasharray="2.5 2.5"/>`;
  body+=`<circle cx="${sx.toFixed(1)}" cy="${sy.toFixed(1)}" r="4.2" fill="#fff" stroke="#8b3dff" stroke-width="2.2"/>`;
  body+=`<rect x="${(bx-32).toFixed(1)}" y="${Math.min(h-B-15,y0+3).toFixed(1)}" width="64" height="14" rx="3.5" fill="#8b3dff"/><text x="${bx.toFixed(1)}" y="${(Math.min(h-B-15,y0+3)+10).toFixed(1)}" text-anchor="middle" fill="#fff" font-size="8.5" font-weight="700" font-family="Rubik">${t('卡点','Stick')} ${fmt(activeStick.speed,2)}</text>`;
 }
 body+=`<line id="speed-cursor" data-left="${L}" data-width="${iw}" x1="${L}" x2="${L}" y1="${T}" y2="${h-B}" stroke="#a352d8" stroke-width="1.5" stroke-dasharray="3 3"/>`;
 return svg(body,w,h,t('逐帧瞬时速度曲线，上行蓝色、下行橙色','Instantaneous velocity curve: blue up, orange down'));
}
function sampleIndex(frames,frame){let lo=0,hi=frames.length-1;while(lo<=hi){const mid=(lo+hi)>>1;if(frames[mid]===frame)return mid;if(frames[mid]<frame)lo=mid+1;else hi=mid-1;}return -1;}
function videoTrail(r,overlay){
 const a=r.analysis, markerColor='#f5eac1';
 let lastDrawn=null;
 return (selection,frame,from=-Infinity)=>{
  const through=lastPathFrame(selection.phases,frame);
  const drawKey=selection.key+':'+from+':'+through;
  const hasPoint=frame>=from&&frame>=0;
  if(drawKey!==lastDrawn){
   const paths=layeredPaths(motionParts(a,selection.phases,through,from)).map(part=>{
    let connected=false,data='';
    for(const point of part.points){
     if(!point){connected=false;continue;}
     const x=point[0]/a.meters_per_pixel_h,y=r.seed.height-point[1]/a.meters_per_pixel_v;
     data+=`${connected?'L':'M'}${fmt(x,2)},${fmt(y,2)} `;
     connected=true;
    }
    return data.includes('L')?`<path d="${data}" ${directionStroke(part,'video')}/>`:'';
   }).join('');
   overlay.innerHTML=paths+`<circle data-path-position r="9" fill="${markerColor}" stroke="#141414" stroke-width="3"/>`;
   lastDrawn=drawKey;
  }
  const marker=overlay.querySelector('[data-path-position]');
  const point=hasPoint?a.bar_path[sampleIndex(a.frame_indices,frame)]:null;
  marker.style.display=point?'':'none';
  if(point){
   marker.setAttribute('cx',point[0]/a.meters_per_pixel_h);
   marker.setAttribute('cy',r.seed.height-point[1]/a.meters_per_pixel_v);
  }
 };
}
function bindPlayer(r){
 const v=$('review-video');if(!v)return;
 const a=r.analysis,frames=a.frame_indices||[],ov=$('path-overlay'),drawTrail=videoTrail(r,ov);let lastFrame=null;
 const speedLabel=$('current-speed'),phaseLabel=$('current-phase'),pathInfo=$('player-path-info');
 const hudFrame=$('hud-frame'),hudPhase=$('hud-phase'),hudSpeed=$('hud-speed');
 const update=(force=false,presentedFrame=null)=>{
  if(!v.isConnected||!$('current-frame'))return;
  const frame=Math.max(0,Math.min(r.seed.frames-1,presentedFrame??Math.floor(v.currentTime*a.fps+1e-4)));if(!force&&frame===lastFrame)return;lastFrame=frame;
  const idx=sampleIndex(frames,frame),phase=a.repetitions.find(x=>frame>=x.start_frame&&frame<=x.end_frame);
  window.OpenVBTPose.update(frame);
  $('current-frame').textContent=frame;
  $('frame-range').value=frame;
  $('snapshot-link').href=`/api/keyframe/${r.id}/${frame}.jpg?download=1`;
  const speedText=idx<0?'—':fmt(a.velocities[idx]);
  const direction=phase?.kind==='concentric'?t('向心','Lift'):t('离心','Lower');
  const phaseText=idx<0?t('轨迹缺失','Missing track'):phase
   ?t(`${direction} · 第 ${phase.rep_number} 次`,`${direction} · Rep ${phase.rep_number}`)
   :t('停顿 / 调整','Pause / setup');
  if(speedLabel)speedLabel.textContent=speedText;
  if(phaseLabel)phaseLabel.textContent=phaseText;
  if(hudFrame)hudFrame.textContent='F'+frame;
  if(hudPhase)hudPhase.textContent=idx<0?t('缺测','No track'):phase
   ?t(`第${phase.rep_number}次${phase.kind==='concentric'?'上行':'下行'}`,`Rep ${phase.rep_number} ${direction}`)
   :t('准备/停顿','Setup / pause');
  if(hudSpeed)hudSpeed.textContent=speedText+' m/s';
  updateSpeedCursor(frame);
  const selection=updateTrajectory(r,frame);
  const showOverlay=$('show-overlay').getAttribute('aria-pressed')==='true';
  ov.style.display=showOverlay?'block':'none';
  if(pathInfo)pathInfo.hidden=!showOverlay;
  if(showOverlay)drawTrail(selection,frame);
 };
 function loop(){update();if(!v.paused)animation=requestAnimationFrame(loop);}
 if(v.requestVideoFrameCallback){const presented=(now,metadata)=>{if(!v.isConnected)return;update(false,Math.round(metadata.mediaTime*a.fps));v.requestVideoFrameCallback(presented);};v.requestVideoFrameCallback(presented);}
 v.addEventListener('play',()=>{cancelAnimationFrame(animation);if(!v.requestVideoFrameCallback)loop();});v.addEventListener('pause',update);v.addEventListener('seeked',update);v.addEventListener('loadedmetadata',update);
 v.addEventListener('error',()=>toast(t('当前浏览器无法播放这个视频编码；分析结果仍可查看。','This video codec cannot play in the browser; analysis results are still available.')));
 $('playback-rate').onchange=e=>v.playbackRate=Number(e.target.value);$('show-overlay').onclick=e=>{e.currentTarget.setAttribute('aria-pressed',String(e.currentTarget.getAttribute('aria-pressed')!=='true'));update(true);};$('all-trajectories').onchange=e=>{S.trackScope=e.target.checked?'all':'cycle';update(true);restoreExportLink(r);};update();
}
function seek(frame,rep,{scroll=true,focusVideo=false,syncRep=true}={}){
 const video=$('review-video');
 document.querySelectorAll('[data-rep]').forEach(button=>{
  const selected=Number(button.dataset.rep)===Number(rep);
  button.classList.toggle('selected',selected);
  if(button.hasAttribute('aria-pressed'))button.setAttribute('aria-pressed',String(selected));
 });
 if(syncRep&&rep!=null&&rep!=='')selectRep(Number(rep),{seekVideo:false,scrollRail:true,scrollToVideo:false});
 if(!video){
  updateTrajectory(S.current,frame);
  if(scroll)$('trajectory-chart')?.scrollIntoView({behavior:'smooth',block:'center'});
  return;
 }
 video.currentTime=(frame+.001)/S.current.analysis.fps;
 if(scroll&&(focusVideo||window.innerWidth<800)){
  const target=focusVideo?video.closest('.player-panel'):video;
  const behavior=matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth';
  target.scrollIntoView({behavior,block:focusVideo?'start':'center'});
 }
}
function crossCompareDifferences(left,right){
 const a=left.metadata,b=right.metadata,hard=[],soft=[];
 if(a.exercise!==b.exercise)hard.push(t('动作不同','different lifts'));
 else if((a.variation||'')!==(b.variation||''))hard.push(t('变式不同','different variations'));
 if(![a.weight_kg,b.weight_kg].every(w=>Number.isFinite(w)&&w>0))soft.push(t('未填重量','load not logged'));
 else if(Math.abs(a.weight_kg-b.weight_kg)>0.26)hard.push(t('重量不同','different loads'));
 if((a.concentric_intent||'unknown')!==(b.concentric_intent||'unknown')&&[a.concentric_intent,b.concentric_intent].includes('controlled'))hard.push(t('发力方式不同','different lifting intent'));
 if(left.summary?.quality!=='ready'||right.summary?.quality!=='ready')soft.push(t('数据待核对','check tracking'));
 return {hard,soft,all:[...hard,...soft]};
}
function crossComparePresets(right,choices){
 const others=choices.filter(x=>x.id!==right.id);
 if(!others.length)return {presets:[],fallbackId:null};
 const before=Date.parse(right.created_at);
 const sameEx=others.filter(x=>x.metadata.exercise===right.metadata.exercise);
 const earlierSame=sameEx.filter(x=>Date.parse(x.created_at)<before);
 const pool=sameEx.length?sameEx:others;
 const presets=[],seen=new Set();
 const add=(id,label)=>{if(!id||seen.has(id))return;seen.add(id);presets.push({id,label});};
 // 1. Strict earlier match: same lift/variation/weight & verified
 let strict=null;
 for(const rec of earlierSame){
  if(!crossCompareDifferences(rec,right).all.length&&(!strict||Date.parse(rec.created_at)>Date.parse(strict.created_at)))strict=rec;
 }
 if(strict)add(strict.id,t(`⚡ 上次同重量 · ${weightLabel(right.metadata.weight_kg,0)}`,`⚡ Prev ${weightLabel(right.metadata.weight_kg,0)}`));
 // 2. Previous same lift (earlier preferred, fallback to another set of same lift)
 const prevSame=earlierSame.sort((a,b)=>Date.parse(b.created_at)-Date.parse(a.created_at))[0]||sameEx[0];
 if(prevSame)add(prevSame.id,t('📅 上次同动作','📅 Prev same lift'));
 // 3. Fastest set of same lift
 const fastest=[...pool].filter(x=>Number.isFinite(x.summary?.mean_velocity)).sort((a,b)=>b.summary.mean_velocity-a.summary.mean_velocity)[0];
 if(fastest)add(fastest.id,t('🏆 历史最快','🏆 Fastest set'));
 if(!presets.length&&others[0])add(others[0].id,t('📅 最近另一组','📅 Recent set'));
 return {presets:presets.slice(0,3),fallbackId:presets[0]?.id||others[0]?.id||null};
}
let compareRequest=0;
async function renderCompare(id,token){
 const request=++compareRequest,current=()=>request===compareRequest&&token===S.routeToken;
 window.OpenVBTTraining.dispose();window.OpenVBTPose.dispose();
 const intraChoices=S.records.filter(r=>r.status==='done'&&(r.summary.rep_count||0)>=2);
 const crossChoices=S.records.filter(r=>r.status==='done'&&(r.summary.rep_count||0)>=1);
 const canIntra=intraChoices.length>=1,canCross=crossChoices.length>=2;
 if(!canIntra&&!canCross){
  window.OpenVBTMovement.dispose();
  $('main').innerHTML=title('REP VS REP',t('看见动作的变化。','See how your reps change.'),t('比较同组或跨组两次动作的速度、行程与轨迹。','Compare velocity, travel and bar path across reps or sets.'))+empty(t('需要至少两次动作','At least two reps needed'),t('导入包含两次以上连续动作，或记录两组训练后，即可并排同步对比。','Import a multi-rep set or log two sets to compare side by side.'));
  return;
 }
 if(id){
  if(crossChoices.some(r=>r.id===id)&&S.compareRightId!==id){
   S.compareRightId=id;S.compareRightRep=0;S.compareLeftId=null;S.compareLeftRep=0;
  }
  if(intraChoices.some(r=>r.id===id)){S.compareMode='intra';S.compareId=id;}
  else if(canCross&&crossChoices.some(r=>r.id===id))S.compareMode='cross';
 }
 if(S.compareMode==='intra'&&!canIntra)S.compareMode='cross';
 if(S.compareMode==='cross'&&!canCross)S.compareMode='intra';
 const isCross=S.compareMode==='cross';
 const modeBar=canIntra&&canCross?`<div class="compare-mode-seg" role="tablist" aria-label="${t('对比模式','Compare mode')}"><button type="button" role="tab" aria-selected="${!isCross}" class="${!isCross?'active':''}" data-compare-mode="intra">${t('同组对比（组内）','Same set')}</button><button type="button" role="tab" aria-selected="${isCross}" class="${isCross?'active':''}" data-compare-mode="cross">${t('跨组对比（历史）','Cross-set')}</button></div>`:'';
 const optText=x=>{
  const wShort=x.metadata.weight_kg!=null?`${fmt(fromKg(x.metadata.weight_kg),0)}${settings.unit}`:null;
  const vShort=Number.isFinite(x.summary?.mean_velocity)?fmt(x.summary.mean_velocity,2):(x.summary?.rep_count?t(`${x.summary.rep_count}次`,`${x.summary.rep_count}r`):null);
  return [shortDate(x.created_at),wShort,vShort,displayTitle(x.metadata.title)].filter(Boolean).join(' · ');
 };
 const crossHead=(rec,i,rightId)=>{
  const label=i?t('选择对比组','Choose comparison set'):t('选择基准组','Choose baseline set');
  const tag=i?t('对比','Comparison'):t('基准','Baseline');
  const details=rec?` · ${shortDate(rec.created_at)}${rec.metadata.weight_kg!=null?' · '+weightLabel(rec.metadata.weight_kg,0):''}`:'';
  const choices=crossChoices.filter(c=>i||c.id!==rightId);
  return `<div class="pane-cross-top"><span class="pane-tag">${tag}${details}</span><select id="compare-set-${i?'b':'a'}" class="pane-set-sel" aria-label="${label}">${rec?'':`<option value="" selected disabled>${label}</option>`}${choices.map(c=>`<option translate="no" value="${c.id}" ${c.id===rec?.id?'selected':''}>${esc(optText(c))}</option>`).join('')}</select></div>`;
 };
 async function loadRecords(...ids){
  try{
   const records=await Promise.all(ids.map(id=>getRecord(id)));
   if(current())return records;
  }catch(error){
   if(!current())return;
   window.OpenVBTMovement.dispose();
   $('main').innerHTML=`<div id="compare-page">${modeBar}${empty(t('无法读取对比记录','Comparison could not be loaded'),esc(error.message),false)}<button type="button" class="button small" data-action="retry-compare">${t('重新加载对比','Reload comparison')}</button></div>`;
  }
 }

 let recA,recB,repsA,repsB,idxA,idxB,topHtml='',presetsHtml='';
 if(!isCross){
  const rid=intraChoices.find(r=>r.id===id)?.id||intraChoices.find(r=>r.id===S.compareId)?.id||intraChoices[0].id;
  S.compareId=rid;
  const records=await loadRecords(rid);if(!records||!current())return;
  recA=recB=records[0];
  repsA=repsB=conc(recA);
  S.compareA=Math.max(0,Math.min(S.compareA,repsA.length-1));
  let bidx=S.compareB==null?repsB.length-1:Math.max(0,Math.min(S.compareB,repsB.length-1));
  if(bidx===S.compareA)bidx=S.compareA===0?repsB.length-1:0;
  S.compareB=bidx;
  idxA=S.compareA;idxB=bidx;
  topHtml=`<header class="compare-heading"><a class="review-back" href="#set/${rid}" aria-label="${t('返回这组训练','Back to set')}">${icon('back')}</a><label class="compare-select"><span class="sr-only">${t('选择训练记录','Choose a set')}</span><select id="compare-set" aria-label="${t('选择训练记录','Choose a set')}">${intraChoices.map(x=>`<option translate="no" value="${x.id}" ${x.id===rid?'selected':''}>${esc(displayTitle(x.metadata.title))} · ${date(x.created_at)}</option>`).join('')}</select></label></header>`;
 }else{
  const rightMeta=crossChoices.find(r=>r.id===S.compareRightId)||crossChoices[0];
  S.compareRightId=rightMeta.id;
  const {presets,fallbackId}=crossComparePresets(rightMeta,crossChoices);
  const leftMeta=crossChoices.find(r=>r.id===S.compareLeftId&&r.id!==rightMeta.id)||crossChoices.find(r=>r.id===fallbackId);
  if(!leftMeta){
   window.OpenVBTMovement.dispose();
   $('main').innerHTML=`<div id="compare-page" class="is-cross">${modeBar}<div class="compare-grid"><div class="compare-pane">${crossHead(null,0,rightMeta.id)}</div><div class="compare-pane second">${crossHead(rightMeta,1,rightMeta.id)}</div></div><p class="quality-note">${t('请选择另一组作基准对比。','Choose another set as baseline.')}</p></div>`;
   return;
  }
  S.compareLeftId=leftMeta.id;
  const records=await loadRecords(leftMeta.id,rightMeta.id);
  if(!records||!current())return;
  [recA,recB]=records;
  repsA=conc(recA);repsB=conc(recB);
  S.compareLeftRep=Math.max(0,Math.min(S.compareLeftRep,repsA.length-1));
  S.compareRightRep=Math.max(0,Math.min(S.compareRightRep,repsB.length-1));
  idxA=S.compareLeftRep;idxB=S.compareRightRep;
  if(presets.length){
   presetsHtml=`<div class="compare-smart-strip" role="group" aria-label="${t('快捷基准选择','Quick baseline picks')}">${presets.map(p=>`<button type="button" class="compare-smart-chip${p.id===recA.id?' active':''}" aria-pressed="${p.id===recA.id}" data-compare-preset="${p.id}">${esc(p.label)}</button>`).join('')}</div>`;
  }
 }

 const first=repsA[idxA],last=repsB[idxB];
 const bothVideo=recA.has_video&&recB.has_video;
 const pairRecs=[recA,recB],pairReps=[first,last];
 const replay=bothVideo?window.OpenVBTMovement.replayPlan(pairRecs,pairReps):null;
 const pane=(rec,repsList,selIdx,x,i)=>{
  return `<div class="compare-pane ${i?'second':''}">${isCross?crossHead(rec,i,recB.id):''}<div class="compare-pane-head"><select id="compare-${i?'b':'a'}" aria-label="${i?t('比较动作','Comparison rep'):t('基准动作','Baseline rep')}">${repsList.map((p,j)=>`<option value="${j}" ${selIdx===j?'selected':''}>${t(`第 ${p.rep_number} 次`,`Rep ${p.rep_number}`)}</option>`).join('')}</select><div class="compare-number">${fmt(x.average_velocity)} <small>m/s</small></div></div>${replay?window.OpenVBTMovement.player(rec,x,i,replay.windows[i].from,{cross:isCross}):''}</div>`;
 };

 const speedDelta=last.average_velocity-first.average_velocity,sign=speedDelta>=0?'+':'';
 const speedPct=first.average_velocity>0?speedDelta/first.average_velocity*100:null;
 const romA=Math.abs(first.range_of_motion)*100,romB=Math.abs(last.range_of_motion)*100,romDiff=romB-romA;
 const durA=first.duration_ms/1000,durB=last.duration_ms/1000,durDiff=durB-durA;

 const sliceOne=(rec,p)=>{
  const a=rec.analysis;
  return a.frame_indices.map((f,i)=>f>=p.start_frame&&f<=p.end_frame?{frame:f,index:i}:null).filter(Boolean);
 };
 const slices=[sliceOne(recA,first),sliceOne(recB,last)];
 const speed=slices.map((pts,k)=>{
  const a=pairRecs[k].analysis,repP=pairReps[k],span=Math.max(1,repP.end_frame-repP.start_frame);
  return {color:k?'#ff6c02':'#5485da',points:pts.map(p=>[(p.frame-repP.start_frame)/span*100,a.velocities[p.index]])};
 });
 const paths=slices.map((pts,k)=>{
  const a=pairRecs[k].analysis,base=a.bar_path[pts[0]?.index];
  return {color:k?'#ff6c02':'#5485da',points:base?pts.map(p=>[a.bar_path[p.index][0]-base[0],a.bar_path[p.index][1]-base[1]]):[]};
 });

 const diffInfo=isCross?crossCompareDifferences(recA,recB):{hard:[],soft:[],all:[]};
 const comparable=!isCross||diffInfo.hard.length===0;
 const softNote=diffInfo.soft.length?` · ${diffInfo.soft.join(' · ')}`:'';
 let bannerHtml='';
 if(isCross){
  if(diffInfo.hard.length){
   bannerHtml=`<div class="compare-progress-banner neutral"><span>ℹ️</span><span>${diffInfo.all.join(' · ')}${t(' · 供动作形态与速度参考',' · For form & velocity reference')}</span></div>`;
  }else if(speedPct!=null&&speedPct>=1.5){
   bannerHtml=`<div class="compare-progress-banner good"><span>🚀</span><span>${t(`比基准组快 <b>+${fmt(speedPct,1)}%</b>（+${fmt(speedDelta,2)} m/s）${softNote}`,`Faster than baseline by <b>+${fmt(speedPct,1)}%</b> (+${fmt(speedDelta,2)} m/s)${softNote}`)}</span></div>`;
  }else if(speedPct!=null&&speedPct<=-1.5){
   bannerHtml=`<div class="compare-progress-banner warm"><span>📊</span><span>${t(`较基准组慢 <b>${fmt(Math.abs(speedPct),1)}%</b>（${fmt(speedDelta,2)} m/s）${softNote}`,`Slower than baseline by <b>${fmt(Math.abs(speedPct),1)}%</b> (${fmt(speedDelta,2)} m/s)${softNote}`)}</span></div>`;
  }else{
   bannerHtml=`<div class="compare-progress-banner neutral"><span>⚖️</span><span>${t(`速度接近基准（${speedPct!=null?(speedPct>=0?'+':'')+fmt(speedPct,1)+'%':'0.0%'}）${softNote}`,`Matches baseline (${speedPct!=null?(speedPct>=0?'+':'')+fmt(speedPct,1)+'%':'0.0%'})${softNote}`)}</span></div>`;
  }
 }
 const velCls=comparable&&speedPct!=null?(speedPct>=1.5?'good':(speedPct<=-15?'warn':'')):'';
 const durCls=comparable?(durDiff<=-0.08?'good':(durDiff>=.25?'warn':'')):'';
 const deltaCards=`<div class="compare-delta-grid">
  <div class="cd-item"><span>${t('均速变化','Mean speed')}</span><strong class="${velCls}">${speedPct!=null?(speedPct>=0?'+':'')+fmt(speedPct,1)+'%':sign+fmt(speedDelta,2)+' m/s'}</strong><small>${sign}${fmt(speedDelta,2)} m/s</small></div>
  <div class="cd-item"><span>${t('行程差','ROM diff')}</span><strong>${romDiff>=0?'+':''}${fmt(romDiff,1)} cm</strong><small>${fmt(romA,0)} → ${fmt(romB,0)} cm</small></div>
  <div class="cd-item"><span>${t('举起耗时','Lift time')}</span><strong class="${durCls}">${durDiff>=0?'+':''}${fmt(durDiff,2)} s</strong><small>${fmt(durA,2)} → ${fmt(durB,2)} s</small></div>
 </div>`;

 const colLeft=isCross?`${t('基准','Base')} · #${first.rep_number}`:t(`第 ${first.rep_number} 次`,`Rep ${first.rep_number}`);
 const colRight=isCross?`${t('对比','Curr')} · #${last.rep_number}`:t(`第 ${last.rep_number} 次`,`Rep ${last.rep_number}`);
 window.OpenVBTMovement.dispose();
 $('main').innerHTML=`<div id="compare-page" class="${isCross?'is-cross':'is-intra'}">${modeBar}${topHtml}${presetsHtml}<div class="compare-grid">${pane(recA,repsA,idxA,first,0)}${pane(recB,repsB,idxB,last,1)}</div>${bothVideo?window.OpenVBTMovement.playbackControls():`<p class="quality-note">${t('视频未完整保留，仍可比较速度曲线与轨迹。','Video unavailable for one or both sets; curves and paths are still available.')}</p>`}${bannerHtml}${deltaCards}<details class="review-section compare-data"><summary>${t('详细速度曲线与轨迹叠图','Detailed velocity & path overlay')}</summary><div class="review-section-body"><table class="compare-metrics"><thead><tr><th scope="col">${t('指标','Metric')}</th><th scope="col">${colLeft}</th><th scope="col">${colRight}</th></tr></thead><tbody>${[[t('峰值速度','Peak vel.'),'peak_velocity','m/s'],[t('杠铃行程','Bar travel'),'range_of_motion','m'],[t('举起时间','Lift time'),'duration_ms','s']].map(([label,key,unit])=>`<tr><th scope="row">${label}</th>${[first,last].map(phase=>`<td>${fmt(key==='duration_ms'?phase[key]/1000:phase[key])} ${unit}</td>`).join('')}</tr>`).join('')}</tbody></table><div class="compare-chart-grid"><div class="panel"><h3>${t('向心速度曲线叠加','Velocity curve overlay')}</h3><p class="chart-caption">${t('按各自向心动作进度（0–100%）对齐叠加，方便对比发力曲线形态。','Aligned by concentric progress (0–100%) to compare force profiles.')}</p>${lineChart(speed,{xMin:0,xMax:100,yMin:0,yMax:Math.max(first.peak_velocity,last.peak_velocity)*1.15,xLabel:t('% 动作进度','% rep'),yLabel:'m/s',label:t('两次向心动作速度对比','Velocity comparison')})}<div class="legend"><span><i></i>${colLeft}</span><span><i class="orange"></i>${colRight}</span></div></div><div class="panel"><h3>${t('轨迹对比','Path comparison')}</h3>${pathChart(paths,t('两次动作从起点对齐的轨迹','Aligned bar paths'))}<p class="chart-caption">${t('仅起点对齐，未进行透视修正。','Start-aligned only; no perspective correction.')}</p></div></div></div></details>${!isCross&&bothVideo?window.OpenVBTMovement.controls():''}</div>`;
 if(replay)window.OpenVBTMovement.bind(pairRecs,pairReps,replay);
}
function saveSettingsNow(patch,{reload=false,rerender=false}={}){
 const next={...settings,...patch};
 let saved=true;
 try{localStorage.setItem('openvbt-preferences',JSON.stringify(next));}
 catch(_){
  saved=false;
  if(reload){toast(t('语言偏好未能保存。','Language could not be saved.'),'error');return;}
  toast(t('偏好只在本次会话生效。','Preferences apply to this session only.'),'error');
 }
 settings=next;
 if(patch.language)window.OpenVBTNative?.setLanguage?.(next.language);
 if(reload){location.reload();return;}
 if(rerender)renderSettings();
 const b=$('settings-saved-badge');
 if(b){b.textContent=saved?t('✓ 已保存','✓ Saved'):t('本次会话生效','Session only');b.classList.add('flash');}
}
function saveNumericSetting(input,key,error){
 if(!input.validity.valid||!Number.isFinite(input.valueAsNumber)){
  input.value=settings[key];
  toast(error,'error');
  return;
 }
 saveSettingsNow({[key]:input.valueAsNumber});
 if(key==='diameter'){
  document.querySelectorAll('[data-set-diam]').forEach(button=>{
   const active=Number(button.dataset.setDiam)===settings.diameter;
   button.classList.toggle('active',active);
   button.setAttribute('aria-pressed',String(active));
  });
 }
}
function renderSettings(){
 const doneCount=S.records.filter(r=>r.status==='done').length;
 const catalogSection=(kind,heading,addText)=>`<div class="s-catalog-group"><div class="s-catalog-label">${heading}</div><div class="s-catalog-chips">${(S.catalog?.[kind]||[]).map(x=>`<span class="s-cat-pill"><button type="button" class="s-cat-name" data-edit-catalog="${x.id}" data-kind="${kind}" ${defaultExerciseNames[x.id]===x.name?'':'translate="no"'}>${esc(defaultExerciseNames[x.id]===x.name?(window.OpenVBTI18n?.text(x.name)||x.name):x.name)}</button>${x.builtin?'':`<button type="button" class="s-cat-del" data-delete-catalog="${x.id}" data-kind="${kind}" aria-label="${t('删除','Delete')} ${esc(x.name)}">×</button>`}</span>`).join('')}<button type="button" class="s-cat-add" data-new-catalog="${kind}">+ ${addText}</button></div></div>`;
 $('main').innerHTML=`<div id="settings-page" translate="no">
  <header class="settings-top-row"><h1>${t("偏好设置","Preferences")}</h1><span class="settings-saved-badge" id="settings-saved-badge" role="status">${t("改完自动保存","Changes save automatically")}</span></header>
  <div class="settings-stack">
   <section class="panel s-card">
    <div class="s-card-head"><h2>${t("分析与提醒","Analysis and alerts")}</h2><small>${t("默认参数","Defaults")}</small></div>
    <div class="s-row s-row-wrap">
     <div class="s-row-info"><strong>${t("默认杠铃片直径","Default plate diameter")}</strong><span>${t("用于像素到厘米距离标定","Calibrates pixels to centimeters")}</span></div>
     <div class="s-diam-ctrl">
      <div class="s-seg" role="group" aria-label="${t("快捷片径","Diameter presets")}">${[45,35,25].map(v=>`<button type="button" class="${Number(settings.diameter)===v?'active':''}" data-set-diam="${v}" aria-pressed="${Number(settings.diameter)===v}">${v}</button>`).join('')}</div>
      <span class="s-num-chip"><input id="pref-diameter" type="number" min="5" max="200" step=".1" value="${settings.diameter}" required aria-label="${t("自定义片径","Custom diameter")}"> cm</span>
     </div>
    </div>
    <label class="s-row">
     <div class="s-row-info"><strong>${t("保留原视频","Keep original videos")}</strong><span>${t("关闭后仅存指标与轨迹，更省空间","Turn off to save metrics and paths only.")}</span></div>
     <input id="pref-video" type="checkbox" class="switch-input" ${settings.saveVideo?'checked':''}>
    </label>
    <label class="s-row">
     <div class="s-row-info"><strong>${t("速度下降提醒","Velocity drop reminder")}</strong><span>${t("达阈值时在结果页顶栏橙色标记","Marks the result header in orange when reached.")}</span></div>
     <input id="pref-loss-enabled" type="checkbox" class="switch-input" ${settings.lossEnabled?'checked':''}>
    </label>
    ${settings.lossEnabled?`<div class="s-sub-panel">
     <div class="s-row">
      <div class="s-row-info"><strong>${t("比较口径","Compare against")}</strong></div>
      <div class="s-seg" role="group" aria-label="${t("比较口径","Compare against")}">
       <button type="button" class="${settings.lossBasis==='first_last'?'active':''}" data-set-basis="first_last">${t("首次→末次","First → last")}</button>
       <button type="button" class="${settings.lossBasis==='fastest_last'?'active':''}" data-set-basis="fastest_last">${t("最快→末次","Fastest → last")}</button>
      </div>
     </div>
     <label class="s-row">
      <div class="s-row-info"><strong>${t("提醒阈值","Reminder threshold")}</strong><span>${t("仅个人参考线，非统一停组标准","Your personal reference. There is no default stopping rule.")}</span></div>
      <span class="s-num-chip"><input id="pref-loss" type="number" min="1" max="100" step="1" value="${settings.lossLimit}" required> %</span>
     </label>
    </div>`:''}
   </section>

   <section class="panel s-card">
    <div class="s-card-head"><h2>${t("显示与习惯","Display")}</h2></div>
    <div class="s-row">
     <div class="s-row-info"><strong>${t("重量单位","Weight units")}</strong><span>${t("CSV / JSON 导出仍保留 kg 原始值","CSV and JSON retain the original kg values.")}</span></div>
     <div class="s-seg" role="group" aria-label="${t("重量单位","Weight units")}">
      <button type="button" class="${settings.unit==='kg'?'active':''}" data-set-unit="kg">kg</button>
      <button type="button" class="${settings.unit==='lb'?'active':''}" data-set-unit="lb">lb</button>
     </div>
    </div>
    <div class="s-row">
     <div class="s-row-info"><strong>${t("界面语言","Language")}</strong></div>
     <div class="s-seg" role="group" aria-label="${t("界面语言","Language")}">
      <button type="button" class="${settings.language==='zh-CN'?'active':''}" data-set-lang="zh-CN">简体中文</button>
      <button type="button" class="${settings.language==='en'?'active':''}" data-set-lang="en">English</button>
     </div>
    </div>
   </section>

   <section class="panel s-card">
    <div class="s-card-head"><h2>${t("动作库与标签","Exercises and tags")}</h2><small>${t("点击可编辑","Tap to edit")}</small></div>
    ${catalogSection('exercise',t('训练动作','Exercises'),t('新建动作','New exercise'))}
    ${catalogSection('tag',t('训练标签','Tags'),t('新建标签','New tag'))}
   </section>

   <section class="panel cream s-card">
    <div class="s-card-head"><h2>${t("本机训练档案","Local training archive")}</h2></div>
    <div class="s-about-row"><span>${t("已保存训练","Saved sets")}</span><strong>${doneCount} ${t('组','sets')}</strong></div>
    <div class="s-about-row"><span>${t("隐私与存储","Privacy and storage")}</span><strong>${t("全部留在本机，离线可用","Stored on this device and available offline.")}</strong></div>
    <div class="s-about-row"><span>${t("数据导出","Data export")}</span><span>${t("每组详情内支持 CSV / JSON","Export CSV or JSON from each set.")}</span></div>
    ${installEvent?`<div class="s-about-row"><span>${t("快捷方式","Shortcut")}</span><button type="button" class="button small" data-action="install">${t("安装应用","Install app")}</button></div>`:''}
    <p class="s-precision-note">${t("数据精度说明：自动追踪受机位、遮挡、光线与片径标定影响；深蹲与硬拉已完成实拍回归验证，其他动作建议结合轨迹与视频复核。","Camera position, occlusion, lighting and plate calibration affect tracking. Squats and deadlifts were tested on real clips. Review the video and path for other exercises.")}</p>
   </section>
  </div>
 </div>`;
}
function renderJob(id){const r=S.records.find(x=>x.id===id);if(!r){$('main').innerHTML=empty(t('正在读取分析任务','Loading analysis job'),t('稍等片刻，正在同步任务状态。','Syncing job status…'),false);return;}if(r.status==='done'){location.hash='set/'+id;return;}if(r.status==='awaiting_confirmation'){location.hash='confirm/'+id;return;}$('main').innerHTML=title('ANALYZING YOUR SET',r.status==='error'?t('这次分析未完成。','Analysis did not finish.'):t('正在分析训练视频','Analyzing video'),t('确认杠铃片后，自动计算轨迹、速度和动作角度。','Velocity, bar path and joint angles are calculated automatically after plate confirmation.'))+jobCard(r)+`<a class="back-link" href="#home">${icon('back')}${t('返回训练首页','Back to home')}</a>`;}
async function route(){
 const token=++S.routeToken;window.OpenVBTTraining.dispose();window.OpenVBTPose.dispose();window.OpenVBTMovement.dispose();cancelAnimationFrame(animation);const old=$('review-video');if(old)old.pause();
 const [routeName,id]=location.hash.slice(1).split('/');const name=routeName||'home';const nav=['set','job','confirm'].includes(name)?'history':name;
 document.querySelectorAll('[data-nav]').forEach(a=>a.classList.toggle('active',a.dataset.nav===nav));
 $('breadcrumb').textContent=({home:t('训练首页','Home'),history:t('训练记录','Log'),set:t('训练详情','Set details'),job:t('分析进度','Progress'),confirm:t('确认训练目标','Confirm plate'),compare:t('动作对比','Compare'),report:t('训练战报','Report'),settings:t('偏好设置','Settings')})[name]||t('训练首页','Home');
 try {
  if(name==='home'||!name)renderHome();else if(name==='history')renderHistory();else if(name==='settings')renderSettings();else if(name==='job')renderJob(id);else if(name==='compare')await renderCompare(id,token);
  else if(name==='report')await window.OpenVBTTraining.renderReport(id,token);
  else if(name==='confirm'){$('main').innerHTML=`<div class="loading-empty">${t('正在读取选片预览…','Loading plate preview…')}</div>`;const r=await getRecord(id,true);if(token!==S.routeToken)return;if(r.status!=='awaiting_confirmation'){location.hash=(r.status==='done'?'set/':'job/')+id;return;}await window.OpenVBTPlateConfirm.render(r,{api,onStarted:async job=>{S.cache.delete(id);await refresh();location.hash='job/'+job.id;toast(t('目标与片径已确认，开始分析','Plate & diameter confirmed. Starting analysis.'));}});}
  else if(name==='set'){$('main').innerHTML=`<div class="loading-empty">${t('正在打开训练记录…','Opening training set…')}</div>`;const r=await getRecord(id);if(token!==S.routeToken)return;if(r.status!=='done'){location.hash='job/'+id;return;}renderDetail(r);}
  else {location.hash='home';}
 }catch(e){if(token===S.routeToken)$('main').innerHTML=empty(t('暂时无法打开','Unable to open'),esc(sysText(e.message)),false);}
}
async function openImport(){if(S.uploading)return;$('diameter').value=settings.diameter;$('save-video').checked=settings.saveVideo;$('import-error').hidden=true;syncCatalogControls();syncWeightInputs();const autoOpt=$('seed-mode')?.querySelector('option[value="auto"]');if(autoOpt)autoOpt.textContent=S.healthInfo?.detector_mode==='manual'?t('手动框选杠铃片','Draw plate box manually'):t('自动推荐目标，再由我确认','Suggest a target for me to confirm');window.OpenVBTTraining.fill('plan-');$('import-dialog').showModal();}

function selectFile(file){if(S.uploading)return;if(!file)return;S.file=file;$('file-title').setAttribute('translate','no');$('file-title').textContent=file.name;$('file-meta').textContent=fmt(file.size/1024/1024,1)+' MB · '+t('已就绪','Ready');$('record-title').value=file.name.replace(/\.[^.]+$/,'').slice(0,100);$('analyze-button').disabled=file.size>512*1024*1024;if(file.size>512*1024*1024){$('import-error').hidden=false;$('import-error').textContent=t('文件超过 512 MB，请先截取一组训练片段。','File exceeds 512 MB. Trim to a single set clip.');}else $('import-error').hidden=true;}
async function submitExample(id){if(S.exampleSubmitting)return;S.exampleSubmitting=true;document.querySelectorAll('[data-example]').forEach(b=>b.disabled=true);try{toast(t('正在从真实示例视频创建分析任务…','Creating analysis job from sample video…'));const r=await api('/api/examples/'+id,{method:'POST'});await refresh();location.hash='job/'+r.id;}catch(e){toast(e.message);}finally{S.exampleSubmitting=false;document.querySelectorAll('[data-example]').forEach(b=>b.disabled=false);}}
function upload(url,file){return new Promise((resolve,reject)=>{const xhr=new XMLHttpRequest();xhr.open('POST',url);xhr.setRequestHeader('Content-Type','application/octet-stream');xhr.upload.onprogress=e=>{if(e.lengthComputable){$('upload-progress').querySelector('progress').value=e.loaded/e.total*100;$('upload-progress').querySelector('span').textContent=t('正在上传 ','Uploading ')+Math.round(e.loaded/e.total*100)+'%';}};xhr.onload=()=>{try{const r=JSON.parse(xhr.responseText);if(xhr.status>=400||!r.ok)throw new Error(sysText(r.error||t('上传未完成','Upload incomplete')));resolve(r);}catch(e){reject(e);}};xhr.onerror=()=>reject(new Error(t('连接中断，请确认本机分析服务正在运行。','Connection lost. Check that the local analysis service is running.')));xhr.send(file);});}
$('import-form').onsubmit=async e=>{e.preventDefault();if(!S.file||S.uploading)return;S.uploading=true;$('analyze-button').disabled=true;$('upload-progress').hidden=false;$('import-error').hidden=true;
 const q=new URLSearchParams({name:S.file.name,title:$('record-title').value||EX[$('exercise').value]+' · 训练组',exercise:$('exercise').value,weight_kg:toKg($('weight').value),diameter:String(Number($('diameter').value)/100),order:$('order').value,save_video:String($('save-video').checked),tags:checkedTags('import-tags').join(',')});
 for(const [key,value] of Object.entries(window.OpenVBTTraining.values('plan-')))if(value!==null&&value!=='')q.set(key,String(value));
 if($('seed-mode').value==='reference')q.set('tracker','reference');
 try{const r=S.file.nativeToken?await api('/api/native-jobs?'+q,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token:S.file.nativeToken})}):await upload('/api/prepare?'+q,S.file);$('import-dialog').close();S.file=null;$('video-file').value='';$('file-title').removeAttribute('translate');$('file-title').textContent=t('拖入视频，或点击选择','Drop a video or select a file');$('file-meta').textContent=t('MP4 / MOV / WEBM · 最大 512 MB','MP4 / MOV / WEBM · Up to 512 MB');await refresh();location.hash='job/'+r.id;toast(t('正在准备选片预览，确认后才会开始分析','Preparing plate preview. Analysis starts after confirmation.'));}
 catch(error){$('import-error').textContent=sysText(error.message);$('import-error').hidden=false;}
 finally{S.uploading=false;$('analyze-button').disabled=!S.file;$('upload-progress').hidden=true;}
};
$('import-form').addEventListener('invalid',event=>{
 for(let field=event.target.parentElement;field&&field.id!=='import-form';field=field.parentElement){
  if(field.tagName==='DETAILS')field.open=true;
 }
},true);
$('video-file').onchange=e=>selectFile(e.target.files[0]);const drop=$('drop-zone');drop.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();$('video-file').click();}};drop.ondragover=e=>{e.preventDefault();drop.classList.add('over');};drop.ondragleave=()=>drop.classList.remove('over');drop.ondrop=e=>{e.preventDefault();drop.classList.remove('over');selectFile(e.dataTransfer.files[0]);};
function openEdit(){const m=S.current.metadata;syncCatalogControls();syncWeightInputs();for(const k of ['title','weight','rpe','notes','exercise'])$('edit-'+k).value=m[k==='weight'?'weight_kg':k]??'';$('edit-weight').value=m.weight_kg==null?'':fmt(fromKg(m.weight_kg),2);renderTagChoices('edit-tags',m.tags||[]);window.OpenVBTTraining.fill('edit-plan-',m);$('edit-error').hidden=true;$('edit-dialog').showModal();}
$('edit-form').onsubmit=async e=>{e.preventDefault();try{const r=await api('/api/sets/'+S.current.id,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({...window.OpenVBTTraining.values('edit-plan-'),title:$('edit-title').value,exercise:$('edit-exercise').value,weight_kg:weightFromInput('edit-weight',S.current.metadata.weight_kg),tags:checkedTags('edit-tags'),rpe:$('edit-rpe').value,notes:$('edit-notes').value})});S.cache.clear();S.cache.set(r.id,r);$('edit-dialog').close();await refresh();refreshDetail(r);toast(t('训练记录已保存','Record saved'),'success');}catch(error){$('edit-error').textContent=error.message;$('edit-error').hidden=false;}};
function openQuickWeight(){
 const r=S.current;if(!r)return;
 const unit=settings.unit,curW=r.metadata?.weight_kg;
 $('qw-heading').textContent=t('填写本组重量','Log set load');
 $('qw-label').textContent=t('本组重量','Set load');
 $('qw-hint').textContent=t('填写后自动解锁杠铃功率、战报 1RM 估算与跨组同重量匹配。','Unlocks power estimate, Report 1RM & same-load compare.');
 $('qw-clear').textContent=t('清除重量','Clear load');
 $('qw-submit').textContent=t('保存重量','Save load');
 const inp=$('qw-input');
 inp.max=fmt(fromKg(1500),2);
 inp.placeholder=t('例如 ','e.g. ')+(unit==='lb'?'225':'100');
 inp.value=curW!=null&&Number(curW)>0?String(Number(fromKg(curW).toFixed(1))):'';
 $('qw-clear').hidden=!(curW!=null&&Number(curW)>0);
 $('qw-error').hidden=true;
 const presets=[],seen=new Set();
 const addP=kg=>{
  if(!Number.isFinite(kg)||kg<=0)return;
  const u=Number(fromKg(kg).toFixed(1));
  const rounded=Math.abs(u-Math.round(u))<0.15?Math.round(u):u;
  if(seen.has(rounded))return;
  seen.add(rounded);presets.push(rounded);
 };
 for(const rec of S.records){if(rec.metadata?.exercise===r.metadata?.exercise&&rec.metadata?.weight_kg>0){addP(rec.metadata.weight_kg);if(presets.length>=5)break;}}
 if(presets.length<5){for(const rec of S.records){if(rec.metadata?.weight_kg>0){addP(rec.metadata.weight_kg);if(presets.length>=5)break;}}}
 for(const dVal of (unit==='lb'?[95,135,185,225,275]:[40,60,80,100,120])){
  if(presets.length>=5)break;
  if(!seen.has(dVal)){seen.add(dVal);presets.push(dVal);}
 }
 presets.sort((a,b)=>a-b);
 const curDisp=inp.value?Number(inp.value):null;
 $('qw-presets').innerHTML=presets.map(v=>`<button type="button" class="qw-chip${curDisp===v?' active':''}" data-qw-val="${v}">${v} ${esc(unit)}</button>`).join('');
 $('quick-weight-dialog').showModal();
 requestAnimationFrame(()=>inp.focus());
}
async function submitQuickWeight(weightKg){
 const r=S.current;if(!r)return;
 try{
  const updated=await api('/api/sets/'+r.id,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({weight_kg:weightKg})});
  S.cache.clear();S.cache.set(updated.id,updated);
  $('quick-weight-dialog').close();
  await refresh();refreshDetail(updated);
  if(weightKg!==''&&Number(weightKg)>0){
   toast(t(`已记录 ${weightLabel(updated.metadata.weight_kg,1)} · 功率与战报已更新`,`Saved ${weightLabel(updated.metadata.weight_kg,1)} · Power & LVP updated`),'success');
  }else{
   toast(t('已清除本组重量','Load cleared'),'success');
  }
 }catch(err){$('qw-error').textContent=sysText(err.message);$('qw-error').hidden=false;}
}
$('quick-weight-form').onsubmit=async e=>{
 e.preventDefault();
 const raw=$('qw-input').value.trim(),num=Number(raw);
 if(!raw||!Number.isFinite(num)||num<=0){
  $('qw-error').textContent=t('请输入大于 0 的有效重量，或点「清除重量」。','Enter a load > 0 or tap Clear load.');
  $('qw-error').hidden=false;return;
 }
 await submitQuickWeight(toKg(raw));
};
$('qw-clear').onclick=()=>submitQuickWeight('');
document.addEventListener('click',async e=>{
 const b=e.target.closest('[data-qw-val],[data-compare-mode],[data-compare-preset],[data-stick-seek],[data-select-rep],[data-rep-step],[data-trend-ex],[data-action],[data-filter],[data-example],[data-seek],[data-brief-pose],[data-phase],[data-delete]');if(!b)return;
 if(b.dataset.qwVal!=null){
  $('qw-input').value=b.dataset.qwVal;$('qw-error').hidden=true;
  document.querySelectorAll('.qw-chip').forEach(c=>c.classList.toggle('active',c===b));
  return;
 }
 if(b.dataset.compareMode){if(S.compareMode!==b.dataset.compareMode){S.compareMode=b.dataset.compareMode;renderCompare(null,S.routeToken);}return;}
 if(b.dataset.comparePreset){S.compareLeftId=b.dataset.comparePreset;S.compareLeftRep=0;renderCompare(null,S.routeToken);return;}
 if(b.dataset.stickSeek!=null){$('review-video')?.pause();seek(Number(b.dataset.stickSeek),b.dataset.stickRep?Number(b.dataset.stickRep):null,{scroll:true,focusVideo:true});return;}
 if(b.dataset.trendEx){S.trendFilter=b.dataset.trendEx;const el=$('home-trend');if(el)el.outerHTML=trendPanel();return;}
 if(b.dataset.selectRep!=null){selectRep(b.dataset.selectRep==='all'?'all':Number(b.dataset.selectRep),{seekVideo:true,scrollRail:true,scrollToVideo:false});return;}
 if(b.dataset.repStep!=null){
  const reps=S.current?conc(S.current):[];
  if(!reps.length)return;
  const delta=Number(b.dataset.repStep);
  if(S.selectedRep==='all'){selectRep(delta>0?reps[0].rep_number:reps.at(-1).rep_number,{seekVideo:true,scrollRail:true,scrollToVideo:false});return;}
  const idx=reps.findIndex(x=>x.rep_number===S.selectedRep);
  const nextIdx=Math.min(reps.length-1,Math.max(0,(idx<0?0:idx)+delta));
  selectRep(reps[nextIdx].rep_number,{seekVideo:true,scrollRail:true,scrollToVideo:false});
  return;
 }
 if(b.dataset.example){submitExample(b.dataset.example);return;}
 if(b.dataset.filter){S.filter=b.dataset.filter;renderHistory();return;}
 if(b.dataset.briefPose){const btn=$('pose-visible');if(btn&&!btn.disabled&&btn.getAttribute('aria-pressed')==='false')btn.click();$('review-video')?.pause();seek(Number(b.dataset.briefPose),b.dataset.briefRep?Number(b.dataset.briefRep):null,{scroll:true,focusVideo:true});return;}
 if(b.dataset.seek){seek(Number(b.dataset.seek),b.dataset.rep);return;}
 if(b.dataset.phase){S.phase=b.dataset.phase;document.querySelectorAll('[data-phase]').forEach(tab=>{const active=tab===b;tab.classList.toggle('active',active);tab.setAttribute('aria-pressed',String(active));});document.querySelector('.phase-list').innerHTML=phaseRows(S.current);return;}
 if(b.dataset.delete){openDelete([b.dataset.delete],b.dataset.mode||'record');return;}
 const action=b.dataset.action;
 if(action==='retry-compare'){renderCompare(null,S.routeToken);return;}
 if(action==='first-last'){S.compareA=0;S.compareB=null;}
 if(action==='insight-quality'){
  const quality=$('review-quality');
  if(!quality)return;
  $('review-record').open=true;
  quality.open=true;
  const evidence=quality.querySelector('.quality-evidence');
  if(evidence)evidence.open=true;
  const target=evidence||quality;
  const behavior=matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth';
  target.scrollIntoView({behavior,block:'start'});
  target.querySelector('summary')?.focus({preventScroll:true});
  return;
 }
 if(action==='toggle-bulk'){S.bulk=!S.bulk;S.selectedIds.clear();renderHistory();}
 if(action==='select-visible'){const ids=[...document.querySelectorAll('[data-select-record]')].map(x=>x.dataset.selectRecord);if(ids.length>100){toast(t('每次最多管理 100 条，请缩小筛选范围','Manage up to 100 records at once. Narrow your filters.'));return;}S.selectedIds=new Set(ids);renderHistory();}
 if(action==='bulk-delete')openDelete([...S.selectedIds]);
 if(action==='clear-failed'){
  e.preventDefault();
  const ids=[...b.closest('#history-failed').querySelectorAll('[data-delete]')].map(row=>row.dataset.delete);
  if(ids.length>100){toast(t('每次最多管理 100 条，请缩小筛选范围','Manage up to 100 records at once. Narrow your filters.'));return;}
  openDelete(ids,'record');
  return;
 }
 if(action==='import')openImport();if(action==='close-import')$('import-dialog').close();if(action==='edit')openEdit();if(action==='quick-weight')openQuickWeight();if(action==='close-edit')$('edit-dialog').close();if(action==='cancel-delete')$('delete-dialog').close();
 if(action==='confirm-delete')await confirmDelete(b);
 if(action==='install'&&installEvent){await installEvent.prompt();installEvent=null;}
});
document.addEventListener('change',e=>{
 if(e.target.dataset.selectRecord){if(e.target.checked&&S.selectedIds.size>=100){e.target.checked=false;toast(t('每次最多选择 100 条','Select up to 100 records.'));return;}if(e.target.checked)S.selectedIds.add(e.target.dataset.selectRecord);else S.selectedIds.delete(e.target.dataset.selectRecord);renderHistory();}
 if(e.target.id==='all-trajectories'&&!$('review-video')){S.trackScope=e.target.checked?'all':'cycle';updateTrajectory(S.current,S.motionFrame||0);}
 if(e.target.id==='compare-set'){S.compareMode='intra';S.compareA=0;S.compareB=null;location.hash='compare/'+e.target.value;}
 if(e.target.id==='compare-set-a'){S.compareLeftId=e.target.value;S.compareLeftRep=0;renderCompare(null,S.routeToken);}
 if(e.target.id==='compare-set-b'){
  S.compareRightId=e.target.value;S.compareRightRep=0;
  if(S.compareLeftId===S.compareRightId)S.compareLeftId=null;
  if(!S.compareLeftId)S.compareLeftRep=0;
  renderCompare(null,S.routeToken);
 }
 if(e.target.id==='compare-a'||e.target.id==='compare-b'){
  if(S.compareMode==='cross')S[e.target.id==='compare-a'?'compareLeftRep':'compareRightRep']=Number(e.target.value);
  else S[e.target.id==='compare-a'?'compareA':'compareB']=Number(e.target.value);
  renderCompare(null,S.routeToken);
 }
 if(e.target.id==='pref-video'){saveSettingsNow({saveVideo:e.target.checked});}
 if(e.target.id==='pref-loss-enabled'){saveSettingsNow({lossEnabled:e.target.checked},{rerender:true});}
 if(e.target.id==='pref-diameter')saveNumericSetting(e.target,'diameter',t('片径未保存。请输入 5–200 cm，最多一位小数。','Diameter was not saved. Enter 5–200 cm with up to one decimal place.'));
 if(e.target.id==='pref-loss')saveNumericSetting(e.target,'lossLimit',t('提醒阈值未保存。请输入 1–100 的整数。','Reminder was not saved. Enter a whole number from 1 to 100.'));
});
document.addEventListener('input',e=>{if(e.target.id==='history-search'&&!e.isComposing){S.search=e.target.value;const pos=e.target.selectionStart;renderHistory();$('history-search').focus();$('history-search').setSelectionRange(pos,pos);}});
async function refresh(){
 const data=await api('/api/sets'+(recordsRevision==null?'':'?revision='+recordsRevision));
 if(data.unchanged||(recordsRevision!=null&&data.revision<=recordsRevision))return false;
 recordsRevision=data.revision;
 S.records=data.sets;
 S.cache.clear();
 if(S.selectedIds.size){
  const ids=new Set(S.records.map(r=>r.id));
  for(const id of S.selectedIds)if(!ids.has(id))S.selectedIds.delete(id);
 }
 return true;
}
async function poll(){
 try{const changed=await refresh();const [name,id]=location.hash.slice(1).split('/');if(changed&&(name==='home'||name==='history'||name==='report'||!name))route();if(name==='job')renderJob(id);
 if(S.health===false)checkHealth();}
 catch(_){if(S.health!==false){S.health=false;updateHealth(false);}}
 setTimeout(poll,S.records.some(r=>['running','queued'].includes(r.status))?1000:6000);
}
function healthLabel(compact=false){
 if(S.health===false)return t('服务未连接','Offline');
 const info=S.healthInfo;
 if(info?.model_error)return compact?t('手动框选','Manual box'):t('自动检测不可用 · 手动框选','Auto-detect off · manual box');
 if(info?.detector_mode==='manual')return compact?t('就绪 · 手动框选','Ready · manual'):t('本机就绪 · 手动框选','Ready · manual box');
 return compact?t('本机就绪','Ready offline'):t('本机分析就绪','Local analysis ready');
}
function updateHealth(online){
 const h=$('health');
 if(h){h.classList.toggle('bad',!online);h.querySelector('span').textContent=healthLabel(false);}
 const hh=$('home-health');
 if(hh){hh.classList.toggle('bad',!online);hh.querySelector('span').textContent=healthLabel(true);}
}
async function checkHealth(){try{const r=await api('/api/health');S.health=true;S.healthInfo=r;updateHealth(true);}catch(_){S.health=false;S.healthInfo=null;updateHealth(false);}}
window.addEventListener('hashchange',()=>{window.scrollTo(0,0);route();});window.addEventListener('beforeinstallprompt',e=>{e.preventDefault();installEvent=e;});
async function init(){window.OpenVBTNative?.setLanguage?.(settings.language);checkHealth();try{await loadCatalog();await refresh();const x=await api('/api/examples');S.examples=x.examples;}catch(e){toast(t('未连接到本机服务。请先运行 Start OpenVBT.command 或 serve.py。','Local service is offline. Start OpenVBT first.'));}await route();poll();if('serviceWorker' in navigator)navigator.serviceWorker.register('/sw.js').catch(()=>{});}
// Review tools, editable catalogs and camera capture share the record APIs.
const fromKg = v => Number(v)*(settings.unit==='lb'?2.2046226218487757:1);
const toKg = v => v===''?'':Number(v)/(settings.unit==='lb'?2.2046226218487757:1);
const weightFromInput=(id,original)=>original!=null&&$(id).value===fmt(fromKg(original),2)?original:toKg($(id).value);
const weightLabel = (v,d=1) => fmt(fromKg(v),d)+' '+settings.unit;
const defaultExerciseNames={squat:'深蹲',deadlift:'硬拉',bench:'卧推',row:'划船',other:'其他动作'};
const exerciseLabel=id=>{const name=EX[id]||id;const builtin=defaultExerciseNames[id]===name;return `<span ${builtin?'':'translate="no"'}>${esc(builtin?sysText(name):name)}</span>`;};
const tagName = id => S.catalog?.tag.find(tg=>tg.id===id)?.name||id;
const checkedTags = id => Array.from($(id)?.querySelectorAll('input:checked')||[]).map(x=>x.value);
function renderTagChoices(id,selected){const target=$(id);if(!target)return;target.innerHTML=(S.catalog?.tag||[]).map(tg=>`<label class="tag-option" translate="no"><input type="checkbox" value="${tg.id}" ${selected.includes(tg.id)?'checked':''}>${esc(tg.name)}</label>`).join('')||`<small>${t('还没有标签','No tags yet')}</small>`;}
function syncCatalogControls(){for(const id of ['exercise','edit-exercise']){const el=$(id),value=el.value;el.innerHTML=(S.catalog?.exercise||[]).map(x=>{const builtin=defaultExerciseNames[x.id]===x.name;return `<option value="${x.id}" ${builtin?'':'translate="no"'}>${esc(builtin?sysText(x.name):x.name)}</option>`;}).join('');el.value=EX[value]?value:'other';}for(const id of ['import-tags','edit-tags'])renderTagChoices(id,checkedTags(id));}
function syncWeightInputs(){document.querySelectorAll('[data-weight-unit]').forEach(el=>el.textContent=settings.unit);for(const id of ['weight','edit-weight']){$(id).max=fmt(fromKg(1500),2);$(id).step='any';}}
async function loadCatalog(){S.catalog=await api('/api/catalog');for(const key of Object.keys(EX)){if(!S.catalog.exercise.some(x=>x.id===key))delete EX[key];}for(const x of S.catalog.exercise){EX[x.id]=x.name;ART[x.id]=({squat:'squat.svg',deadlift:'deadlift.svg',bench:'bench.svg',row:'row.svg',other:'weight-plates.svg'})[x.icon]||'weight-plates.svg';}syncCatalogControls();}
function catalogEditor(kind,id=null){S.editCatalog={kind,id};const item=S.catalog[kind].find(x=>x.id===id);$('catalog-heading').textContent=kind==='tag'?t('训练标签','Tag'):t('训练动作','Exercise');$('catalog-name').value=item?.name||'';$('catalog-icon').value=item?.icon||'other';$('catalog-icon-label').hidden=kind==='tag';$('catalog-error').hidden=true;$('catalog-dialog').showModal();}
function renderKeyframes(r,rep){const target=$('keyframe-gallery');if(!target)return;const names={bottom:t('向心起点','Start'),peak:t('峰值速度','Peak vel.'),top:t('向心终点','Lockout')};target.innerHTML=r.review.keyframes.filter(x=>x.rep_number===Number(rep)).map(k=>`<figure class="keyframe"><button type="button" data-seek="${k.frame}" data-rep="${k.rep_number}" aria-label="${t(`跳转到第 ${k.frame} 帧`,`Jump to frame ${k.frame}`)}"><img loading="lazy" src="/api/keyframe/${r.id}/${k.frame}.jpg" alt="${names[k.kind]} · F${k.frame}"></button><figcaption><span>${names[k.kind]}<small>F${k.frame} · ${fmt(k.frame/r.analysis.fps,2)} s</small></span><a download href="/api/keyframe/${r.id}/${k.frame}.jpg?download=1" aria-label="${t('下载关键帧','Download keyframe')}">${icon('download')}</a></figcaption></figure>`).join('');}
function addReviewTools(r){
 const rev=r.review||{pauses:[],keyframes:[],pause_total_ms:0};
 const keys=Array.from(new Set(rev.keyframes.map(x=>x.rep_number)));
 const pauseBlock=rev.pauses.length?`<section class="panel pause-panel"><div class="section-head"><h3>${t('阶段停顿','Pauses')}</h3><span class="badge neutral">${t('合计','Total')} ${fmt(rev.pause_total_ms/1000,2)} s</span></div><div class="pause-list">${rev.pauses.map(p=>`<button class="pause-row" data-seek="${p.start_frame}" data-rep="${p.rep_number}"><span>${p.position==='bottom'?t('底部停顿','Bottom pause'):t('顶部停顿','Top pause')} · ${t(`第 ${p.rep_number} 次`,`Rep ${p.rep_number}`)}<small>F${p.start_frame}–${p.end_frame}</small></span><strong>${fmt(p.duration_ms/1000,2)} s</strong></button>`).join('')}</div></section>`:'';
 const keyframeBlock=r.has_video&&keys.length?`<details class="quality-subdetails keyframe-subdetails"><summary>${t('查看每次关键帧截图','View rep keyframes')}</summary><div class="keyframe-panel-inner"><div class="section-head"><span class="chart-caption">${t('起杠 / 峰值 / 锁定帧，点击跳转','Start / peak / lockout — tap to seek')}</span><select id="keyframe-rep" aria-label="${t('选择动作','Choose rep')}">${keys.map(n=>`<option value="${n}">${t(`第 ${n} 次`,`Rep ${n}`)}</option>`).join('')}</select></div><div id="keyframe-gallery" class="keyframe-gallery"></div></div></details>`:'';
 $('review-extra-data').innerHTML=pauseBlock+keyframeBlock;
 if(r.has_video&&keys.length)renderKeyframes(r,keys[0]);restoreExportLink(r);
}
async function restoreExportLink(r){try{const scope=S.trackScope,state=await api(`/api/video-export/${r.id}?scope=${scope}`),target=S.current?.id===r.id&&location.hash==='#set/'+r.id?$('export-status'):null;if(state.status!=='idle'){if(target)watchExport(r.id,scope,false);}else if(target){target.hidden=true;target.innerHTML='';}}catch(_){}}
function stepFrame(delta){
 const video=$('review-video');
 if(!video?.readyState)return;
 const frame=video.seeking
  ?Math.floor(video.currentTime*S.current.analysis.fps+1e-4)
  :Number($('current-frame').textContent);
 video.pause();
 seek(Math.max(0,Math.min(S.current.seed.frames-1,frame+delta)),null,{scroll:false});
}
async function startVideoExport(){const r=S.current,scope=S.trackScope;try{await api(`/api/video-export/${r.id}?scope=${scope}`,{method:'POST'});toast(t('视频正在后台导出，可继续查看训练记录','Exporting overlay video in the background…'));watchExport(r.id,scope);}catch(e){toast(e.message);}}
async function shareOverlayVideo(id,scope){
 const path=`/api/video-export/${id}?scope=${scope}&download=1`;
 if(window.OpenVBTNative?.shareFile){window.OpenVBTNative.shareFile(location.origin+path);return;}
 const res=await fetch(path);
 if(!res.ok)throw new Error(t('轨迹视频尚未生成','Overlay video is not ready'));
 const file=new File([await res.blob()],`OpenVBT-${id}-${scope}.mp4`,{type:'video/mp4'});
 if(navigator.canShare?.({files:[file]})){await navigator.share({files:[file],title:'OpenVBT'});return;}
 const url=URL.createObjectURL(file),a=document.createElement('a');a.href=url;a.download=file.name;a.click();
 setTimeout(()=>URL.revokeObjectURL(url),10000);
}
async function watchExport(id,scope,notify=true){
 try{const state=await api(`/api/video-export/${id}?scope=${scope}`),target=S.current?.id===id&&location.hash==='#set/'+id&&scope===S.trackScope?$('export-status'):null;
 if(target){target.hidden=false;target.innerHTML=state.status==='done'?`<span>${t('轨迹视频已生成','Overlay video ready')}</span><div class="export-status-btns"><a class="button small" href="/api/video-export/${id}?scope=${scope}&download=1" download>${t('保存 MP4','Save MP4')}</a><button type="button" class="button small" data-action="share-video" data-id="${id}" data-scope="${scope}">${t('分享视频','Share video')}</button></div>`:state.status==='error'?`<span>${esc(sysText(state.error))}</span>`:`<span>${t('正在导出轨迹视频','Exporting overlay video')} ${Math.round(state.progress*100)}%</span>`;}
 if(state.status==='running'||state.status==='queued')setTimeout(()=>watchExport(id,scope,notify),1000);else if(state.status==='done'&&notify)toast(t('轨迹视频已生成，可保存或分享','Overlay video ready to save or share.'));
 }catch(e){toast(e.message);}
}
let captureStream=null,recorder=null,captureChunks=[],captureBytes=0,captureStarted=0,captureClock=null,captureDiscard=false,captureGeneration=0;
function closeCamera(){captureGeneration++;captureDiscard=true;if(recorder&&recorder.state!=='inactive')recorder.stop();captureStream?.getTracks().forEach(t=>t.stop());captureStream=null;clearInterval(captureClock);$('capture-preview').srcObject=null;$('camera-dialog').close();}
async function openCamera(){
 if(window.OpenVBTNative?.record){$('import-dialog').close();window.OpenVBTNative.record();return;}
 if(!navigator.mediaDevices?.getUserMedia||!window.MediaRecorder){toast(t('当前浏览器不支持相机录制，请使用本机 Chrome / Safari，或上传已拍视频。','Camera recording is unavailable in this browser. Upload a recorded video instead.'));return;}
 if(S.uploading)return;
 $('camera-dialog').showModal();$('capture-status').textContent=t('正在请求相机权限…','Requesting camera permission…');$('record-start').disabled=true;$('record-stop').disabled=true;$('capture-timer').textContent='00:00';const generation=++captureGeneration;
 try{const stream=await navigator.mediaDevices.getUserMedia({video:{facingMode:{ideal:'environment'},width:{ideal:720},height:{ideal:1280},frameRate:{ideal:30}},audio:false});
 if(generation!==captureGeneration||!$('camera-dialog').open){stream.getTracks().forEach(t=>t.stop());return;}
 captureStream=stream;$('capture-preview').srcObject=stream;await $('capture-preview').play();const opts=stream.getVideoTracks()[0].getSettings();$('capture-status').textContent=`${t('相机已就绪','Camera ready')} · ${opts.width||'—'} × ${opts.height||'—'} · ${fmt(opts.frameRate,0)} FPS`;$('record-start').disabled=false;
 stream.getVideoTracks()[0].onended=()=>{if(generation!==captureGeneration)return;if(recorder?.state==='recording')recorder.stop();$('capture-status').textContent=t('相机已断开，请重新打开录制。','Camera disconnected. Reopen recording.');$('record-start').disabled=true;};
 }catch(e){captureStream?.getTracks().forEach(t=>t.stop());captureStream=null;$('capture-status').textContent=e.name==='NotAllowedError'?t('相机权限未开启，请在浏览器设置允许相机，或改用上传视频。','Camera permission denied. Allow access or upload a video.'):e.name==='NotFoundError'?t('未找到可用相机，请连接相机或上传视频。','No camera found. Connect one or upload a video.'):t('无法打开相机，请检查设备是否被其他应用占用。','Cannot open camera. Check if another app is using it.');}
}
$('record-start').onclick=()=>{
 if(!captureStream)return;const mime=['video/mp4;codecs=avc1.42E01E','video/webm;codecs=vp8','video/webm'].find(m=>MediaRecorder.isTypeSupported(m));
 captureChunks=[];captureBytes=0;captureDiscard=false;
 try{const generation=captureGeneration;const active=new MediaRecorder(captureStream,mime?{mimeType:mime}:{});recorder=active;
 active.ondataavailable=e=>{if(generation!==captureGeneration)return;if(e.data.size){captureChunks.push(e.data);captureBytes+=e.data.size;if(captureBytes>510*1024*1024&&recorder.state==='recording')recorder.stop();}};
 active.onerror=()=>{if(generation!==captureGeneration)return;captureDiscard=true;closeCamera();toast(t('录制失败，请重新打开相机。','Recording failed. Reopen the camera.'));};
 active.onstop=()=>{if(generation!==captureGeneration||captureDiscard)return;clearInterval(captureClock);captureStream?.getTracks().forEach(t=>t.stop());captureStream=null;$('record-start').disabled=true;$('record-stop').disabled=true;if(captureDiscard)return;
 const type=active.mimeType||mime||'video/webm',blob=new Blob(captureChunks,{type});if(!blob.size||blob.size>512*1024*1024){toast(t('录制内容为空或超过 512 MB，请重新录制','Recording is empty or over 512 MB. Please record again.'));return;}
 $('camera-dialog').close();openImport();selectFile(new File([blob],`OpenVBT-${new Date().toISOString().slice(0,19).replace(/[:T]/g,'-')}.${type.includes('mp4')?'mp4':'webm'}`,{type}));toast(t('录制已完成，确认动作和片径后开始分析','Recording ready. Confirm exercise and plate diameter to start.'));};
 recorder.start(1000);captureStarted=Date.now();$('record-start').disabled=true;$('record-stop').disabled=false;$('capture-status').textContent=t('正在录制，请完成一组训练','Recording — complete your set');captureClock=setInterval(()=>{const sec=Math.floor((Date.now()-captureStarted)/1000);$('capture-timer').textContent=String(Math.floor(sec/60)).padStart(2,'0')+':'+String(sec%60).padStart(2,'0');if(sec>=180&&recorder.state==='recording')recorder.stop();},250);
 }catch(e){closeCamera();toast(t('当前浏览器无法启动录制，请上传已拍视频。','Recording could not start. Upload a recorded video.'));}
};
$('record-stop').onclick=()=>{if(recorder?.state==='recording'){recorder.stop();$('record-stop').disabled=true;$('capture-status').textContent=t('正在保存录像…','Saving recording…');}};
$('camera-dialog').addEventListener('cancel',e=>{e.preventDefault();closeCamera();});window.addEventListener('pagehide',closeCamera);
$('catalog-form').onsubmit=async e=>{e.preventDefault();const {kind,id}=S.editCatalog;try{await api('/api/catalog'+(id?'/'+kind+'/'+id:''),{method:id?'PATCH':'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({kind,name:$('catalog-name').value,icon:$('catalog-icon').value})});await loadCatalog();$('catalog-dialog').close();if(location.hash==='#settings')renderSettings();toast(t('已保存','Saved'),'success');}catch(err){$('catalog-error').textContent=err.message;$('catalog-error').hidden=false;}};
document.addEventListener('click',async e=>{
 const b=e.target.closest('[data-set-diam],[data-set-basis],[data-set-unit],[data-set-lang],[data-step],[data-new-catalog],[data-edit-catalog],[data-delete-catalog],[data-close-dialog],[data-action]');if(!b)return;
 if(b.dataset.setDiam){saveSettingsNow({diameter:Number(b.dataset.setDiam)},{rerender:true});return;}
 if(b.dataset.setBasis){saveSettingsNow({lossBasis:b.dataset.setBasis},{rerender:true});return;}
 if(b.dataset.setUnit){saveSettingsNow({unit:b.dataset.setUnit},{rerender:true});syncWeightInputs();return;}
 if(b.dataset.setLang){if(b.dataset.setLang!==settings.language)saveSettingsNow({language:b.dataset.setLang},{reload:true});return;}
 if(b.dataset.step){stepFrame(Number(b.dataset.step));return;}
 if(b.dataset.newCatalog){catalogEditor(b.dataset.newCatalog);return;}
 if(b.dataset.editCatalog){catalogEditor(b.dataset.kind,b.dataset.editCatalog);return;}
 if(b.dataset.deleteCatalog){try{await api(`/api/catalog/${b.dataset.kind}/${b.dataset.deleteCatalog}`,{method:'DELETE'});await loadCatalog();renderSettings();}catch(err){toast(err.message);}return;}
 if(b.dataset.closeDialog){$(b.dataset.closeDialog).close();return;}
 if(b.dataset.action==='export-video')startVideoExport();if(b.dataset.action==='share-video'){try{await shareOverlayVideo(b.dataset.id,b.dataset.scope);}catch(err){if(err.name!=='AbortError')toast(sysText(err.message));}}if(b.dataset.action==='camera')openCamera();if(b.dataset.action==='close-camera')closeCamera();if(b.dataset.action==='guidance'){e.preventDefault();$('guidance-dialog').showModal();}
});
document.addEventListener('change',e=>{if(e.target.id==='tag-filter'){S.tagFilter=e.target.value;renderHistory();}if(e.target.id==='keyframe-rep')renderKeyframes(S.current,e.target.value);});
document.addEventListener('input',e=>{if(e.target.id==='frame-range'){const v=$('review-video');v?.pause();seek(Number(e.target.value),null,{scroll:false});}});
document.addEventListener('keydown',event=>{
 const video=$('review-video');
 if(!video?.paused||event.defaultPrevented||event.altKey||event.ctrlKey||event.metaKey||event.shiftKey) return;
 if(event.key!=='ArrowLeft'&&event.key!=='ArrowRight')return;
 if(!event.target.closest('#review-frame-tools, #review-video')||event.target.matches('input'))return;
 if(document.querySelector('dialog[open]'))return;
 event.preventDefault();
 stepFrame(event.key==='ArrowLeft'?-1:1);
});
document.addEventListener('compositionend',e=>{if(e.target.id==='history-search'){S.search=e.target.value;renderHistory();$('history-search').focus();}});

window.receiveNativeRecording=async(token,size)=>{await openImport();selectFile({name:'OpenVBT-recording.mp4',size,nativeToken:token});toast(t('录制已完成，下一步确认目标与实际直径','Recording ready. Confirm the plate and diameter next.'));};
function openDelete(ids,mode='record'){
 if(!ids.length)return;S.deleteIds=ids;const rows=ids.map(id=>S.records.find(r=>r.id===id)).filter(Boolean),allowVideo=rows.length===ids.length&&rows.every(r=>r.status==='done'&&r.has_video);
 $('delete-heading').textContent=ids.length===1?t('删除这条训练数据？','Delete this training record?'):t(`删除所选 ${ids.length} 条数据？`,`Delete ${ids.length} selected records?`);
 $('delete-context').textContent=ids.length===1?displayTitle(rows[0]?.metadata.title||t('训练记录','Training set')):t(`请确认这 ${ids.length} 条记录的处理方式。`,`Choose how to delete these ${ids.length} records.`);
 if(ids.length===1)$('delete-context').setAttribute('translate','no');else $('delete-context').removeAttribute('translate');
 $('delete-video-choice').hidden=!allowVideo;document.querySelector('input[name="delete-mode"][value="video"]').disabled=!allowVideo;document.querySelector('input[name="delete-mode"][value="'+(mode==='video'&&allowVideo?'video':'record')+'"]').checked=true;$('delete-error').hidden=true;$('delete-dialog').showModal();
}
async function confirmDelete(button){
 const ids=[...S.deleteIds],mode=document.querySelector('input[name="delete-mode"]:checked').value;button.disabled=true;$('delete-error').hidden=true;
 try{await api('/api/sets/delete',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({ids,mode})});window.OpenVBTNative?.removeSharedFiles?.(ids.join(','));S.cache.clear();S.current=null;S.selectedIds.clear();$('delete-dialog').close();await refresh();
 const [name,id]=location.hash.slice(1).split('/');if(mode==='record'&&ids.includes(id)){location.hash='history';}else await route();toast(mode==='video'?t('视频已删除，分析结果已保留','Video deleted; analysis kept.'):t('所选训练记录已删除','Selected records deleted.'),'success');
 }catch(error){$('delete-error').textContent=error.message;$('delete-error').hidden=false;}finally{button.disabled=false;}
}
window.OpenVBTTraining.configure({api,toast,settings:()=>settings,records:()=>S.records,fromKg,toKg,weightLabel,exerciseLabel,displayTitle,current:()=>S.current,routeIsCurrent:token=>token===S.routeToken,openImport,
 patchCurrent:async value=>{const r=await api('/api/sets/'+S.current.id,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify(value)});S.cache.clear();S.cache.set(r.id,r);await refresh();refreshDetail(r);},
 compare:(r,first,last)=>{const reps=conc(r);S.compareId=r.id;S.compareA=reps.findIndex(x=>x.start_frame===first.start_frame);S.compareB=reps.findIndex(x=>x.start_frame===last.start_frame);location.hash='compare/'+r.id;}
});
window.OpenVBTPose.configure({api,seek:(frame,rep)=>seek(frame,rep,{focusVideo:true})});
document.addEventListener('openvbt-pose-loaded',e=>{if(S.current&&e.detail?.id===S.current.id)renderSpeedExtras(S.current);});
window.OpenVBTMovement.configure({api,toast,videoTrail,current:()=>S.current,invalidate:id=>S.cache.delete(id),compare:(r,first,last)=>{const reps=conc(r);S.compareId=r.id;S.compareA=reps.findIndex(x=>x.start_frame===first.start_frame);S.compareB=reps.findIndex(x=>x.start_frame===last.start_frame);location.hash='compare/'+r.id;}});
window.OpenVBTTraining.mountForms();
init();
})();
