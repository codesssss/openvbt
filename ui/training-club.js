/* Product guidance uses measured facts and an explicitly chosen personal plan. */
(() => {
'use strict';
const $=id=>document.getElementById(id);
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const num=(v,d=2)=>Number.isFinite(v)?v.toFixed(d):'—';
let C,reportToken=0;
const t=(zh,en)=>C?.settings?.()?.language==='en'?en:zh;
const localDay=(value=new Date())=>{const d=new Date(value);return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`;};
function configure(context){C=context;}
function form(prefix){
 const opts=(items)=>Object.entries(items).map(([v,n])=>`<option value="${v}">${n}</option>`).join('');
 return `<section class="training-form" translate="no"><div class="form-grid"><label>${t('向心发力方式','Lifting intent')}<select id="${prefix}concentric_intent">${opts({unknown:t('未记录','Not recorded'),fast:t('尽力快速举起','Lift as fast as intended'),controlled:t('刻意控制节奏','Deliberately controlled tempo')})}</select></label><label>${t('动作变式 · 选填','Variation · optional')}<input id="${prefix}variation" maxlength="60" placeholder="${t('如：暂停深蹲','e.g. paused squat')}"></label></div></section>`;
}
const keys=['concentric_intent','variation'];
function fill(prefix,m={}){for(const k of keys){const e=$(prefix+k);if(!e)continue;e.value=m[k]??(k==='concentric_intent'?'unknown':'');}}
function values(prefix){const out={};for(const k of keys){const e=$(prefix+k);if(e)out[k]=e.value;}return out;}
function mountForms(){
 $('import-form').querySelector('.tag-editor').insertAdjacentHTML('beforebegin',form('plan-'));
 $('edit-form').querySelector('.tag-editor').insertAdjacentHTML('beforebegin',form('edit-plan-'));
 fill('plan-');fill('edit-plan-');
}
async function afterDetail(r){if(!r.has_video||!r.analysis?.rep_count)return;try{const s=await C.api(`/api/video-export/${r.id}?scope=highlight`);if(s.status!=='idle')watchHighlight(r.id,false);}catch(_){}}
async function watchHighlight(id,notify=true){
 try{const s=await C.api(`/api/video-export/${id}?scope=highlight`),el=location.hash==='#set/'+id?$('highlight-status'):null;
 if(el){el.hidden=false;el.innerHTML=s.status==='done'?`<span>${t('精彩片段已生成','Highlight ready')}</span><div class="export-status-btns"><a class="button small" download href="/api/video-export/${id}?scope=highlight&download=1">${t('保存 MP4','Save MP4')}</a><button type="button" class="button small" data-training="share-highlight" data-id="${id}">${t('分享视频','Share video')}</button></div>`:s.status==='error'?`<span>${esc(s.error)}</span>`:`<span>${t('正在生成精彩片段','Creating highlight')} ${Math.round(s.progress*100)}%</span>`;}
 if(['running','queued'].includes(s.status))setTimeout(()=>watchHighlight(id,notify),1000);else if(s.status==='done'&&notify)C.toast(t('精彩片段已生成','Highlight ready'));
 }catch(e){C.toast(e.message);}
}
async function shareVideo(id){const path=`/api/video-export/${id}?scope=highlight&download=1`;if(window.OpenVBTNative?.shareFile){window.OpenVBTNative.shareFile(location.origin+path);return;}const r=await fetch(path);if(!r.ok)throw new Error(t('精彩片段尚未生成','Highlight is not ready'));const file=new File([await r.blob()],'OpenVBT-highlight.mp4',{type:'video/mp4'});if(navigator.canShare?.({files:[file]})){await navigator.share({files:[file],title:'OpenVBT'});}else download(file,file.name);}
function download(blob,name){const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),10000);}
function reportExtras(r,chosen){
 const allDone=(C.records?.()||[]).filter(x=>x.status==='done');
 const dayMap=new Map();
 const exCounts=new Map();
 const bestSet=allDone.find(item=>item.id===r.fastest?.record_id)?.metadata;
 let previousBest=0;
 for(const item of allDone){
  const d=localDay(item.created_at);
  dayMap.set(d,(dayMap.get(d)||0)+1);
  const ex=item.metadata?.exercise||'other';
  exCounts.set(ex,(exCounts.get(ex)||0)+1);
  const old=item.metadata, speed=item.summary?.fastest_rep_speed_m_s;
  if(bestSet?.weight_kg>0&&d<chosen&&item.summary?.quality==='ready'&&Number.isFinite(speed)
     &&old.exercise===bestSet.exercise&&old.weight_kg===bestSet.weight_kg
     &&(old.variation||'')===(bestSet.variation||'')
     &&(old.concentric_intent||'unknown')===(bestSet.concentric_intent||'unknown')){
   previousBest=Math.max(previousBest,speed);
  }
 }
 const activeDays=[...dayMap.keys()].sort();
 const prevDay=[...activeDays].reverse().find(d=>d<chosen)||null;
 const nextDay=activeDays.find(d=>d>chosen)||null;
 const validRecs=(r.records||[]).filter(x=>Number.isFinite(x.mean_velocity_m_s));
 const avgSpeed=validRecs.length?validRecs.reduce((s,x)=>s+x.mean_velocity_m_s,0)/validRecs.length:null;
 let badge=t('待开练','Ready');
 if(r.verified_sets>0){
  if(r.fastest&&previousBest>0&&r.fastest.speed_m_s>=previousBest*1.02)badge=t('★ 同条件新高','★ New best');
  else if(r.rep_count>=15)badge=t('🔥 扎实容量','🔥 Solid volume');
  else if(r.verified_sets>=3)badge=t('⚡ 稳定输出','⚡ Steady sets');
  else badge=t('✓ 今日打卡','✓ Checked in');
 }else if(r.review_sets)badge=t('待核对','Review needed');
 // 近 14 天本地日历热力数据（以今天为终点，若选了更早日期则仍以今天为基准方便纵览）
 const today=new Date();
 today.setHours(12,0,0,0);
 const heat=[];
 for(let i=13;i>=0;i--){
  const dt=new Date(today.getTime()-i*86400000);
  const ds=localDay(dt);
  const cnt=dayMap.get(ds)||0;
  heat.push({day:ds,count:cnt,lv:cnt>=3?3:cnt===2?2:cnt===1?1:0});
 }
 const mix=[...exCounts.entries()].sort((a,b)=>b[1]-a[1]).slice(0,4).map(([k,n])=>({key:k,count:n,pct:allDone.length?Math.round(n/allDone.length*100):0}));
 return {allDoneCount:allDone.length,activeDaysCount:activeDays.length,prevDay,nextDay,avgSpeed,badge,heat,mix};
}
const speedScale=['≤0.25','0.55','≥0.85'];
const speedPosition=speed=>Math.min(1,Math.max(0,(speed-0.25)/0.60));
const reportReviewNote=r=>r.review_sets?t(`${r.review_sets} 组待核对，未计入次数与总量`,
 `${r.review_sets} sets under review, excluded from reps and volume`):'';
function reportBarsSVG(records){
 const valid=(records||[]).filter(x=>Number.isFinite(x.mean_velocity_m_s)).slice(0,8);
 if(!valid.length)return '';
 const W=310,H=86,padL=10,padR=10,padT=18,padB=19;
 const bestV=Math.max(...valid.map(x=>x.mean_velocity_m_s));
 const maxV=Math.max(.65,bestV)*1.14;
 const gap=(W-padL-padR)/valid.length;
 const bw=Math.min(46,Math.max(18,Math.floor(gap)-12));
 let body=`<line x1="${padL}" x2="${W-padR}" y1="${H-padB}" y2="${H-padB}" stroke="#1414142e" stroke-width="1"/>`;
 valid.forEach((rec,i)=>{
  const v=rec.mean_velocity_m_s;
  const cx=padL+gap*(i+.5);
  const bh=Math.max(10,(v/maxV)*(H-padT-padB));
  const y=H-padB-bh;
  const isTop=v===bestV;
  const lbl=valid.length<=4?`${t('第','S')}${i+1}${t('组','')} (${rec.rep_count})`:`#${i+1}`;
  body+=`<rect x="${(cx-bw/2).toFixed(1)}" y="${y.toFixed(1)}" width="${bw}" height="${bh.toFixed(1)}" rx="5" fill="${isTop?'#ff6c02':'#74a6ff'}" stroke="#141414" stroke-width="1.5"/>`;
  body+=`<text x="${cx.toFixed(1)}" y="${(y-4).toFixed(1)}" text-anchor="middle" font-size="9.5" font-weight="700" font-family="Rubik" fill="${isTop?'#c74d00':'#141414'}">${num(v,2)}</text>`;
  body+=`<text x="${cx.toFixed(1)}" y="${H-4}" text-anchor="middle" font-size="8.5" font-weight="600" fill="#585f6d">${esc(lbl)}</text>`;
 });
 return `<div class="report-bars-box"><div class="report-bars-head"><strong>${t('本日各组均速对比','Set speed breakdown')}</strong><span>m/s · ${t('橙色为最佳组','Peak in orange')}</span></div><svg class="report-bar-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="${t('本日各组平均速度柱状图','Mean speed by set')}">${body}</svg></div>`;
}
let lvpExercise='squat';
const LVP_META={
 squat:{name:()=>t('深蹲','Squat'),mvt:0.30,speeds:[0.75,0.50,0.35]},
 bench:{name:()=>t('卧推','Bench'),mvt:0.17,speeds:[0.65,0.40,0.25]},
 deadlift:{name:()=>t('硬拉','Deadlift'),mvt:0.20,speeds:[0.65,0.45,0.30]}
};
function fitLvp(meta,variant,loads){
 const pts=[...loads].sort(([a],[b])=>a-b).map(([w,v])=>({w,v}));
 const pending={ready:false,pts,meta,variant};
 if(pts.length<2)return {...pending,reason:'need_weights'};
 const heavy=pts.at(-1).w,span=heavy-pts[0].w;
 if(span<Math.max(5,heavy*0.10))return {...pending,reason:'need_span'};
 const n=pts.length,mx=pts.reduce((s,p)=>s+p.w,0)/n,my=pts.reduce((s,p)=>s+p.v,0)/n;
 let numS=0,denS=0;
 for(const p of pts){numS+=(p.w-mx)*(p.v-my);denS+=(p.w-mx)**2;}
 const slope=denS>0?numS/denS:0;
 if(slope>=-0.0008)return {...pending,reason:'non_decreasing'};
 const inter=my-slope*mx;
 let ssRes=0,ssTot=0;
 for(const p of pts){const pred=slope*p.w+inter;ssRes+=(p.v-pred)**2;ssTot+=(p.v-my)**2;}
 const r2=n===2?null:Math.max(0,Math.min(1,1-ssRes/ssTot));
 if(r2!=null&&r2<0.75)return {...pending,reason:'weak_fit'};
 const e1rmKg=(meta.mvt-inter)/slope;
 if(!Number.isFinite(e1rmKg)||e1rmKg<heavy*0.95||e1rmKg>heavy*1.65)return {...pending,reason:'out_of_range'};
 const labels=[t('爆发力','Power'),t('肌肥大','Hypertrophy'),t('绝对力量','Max strength')];
 const zones=meta.speeds.map((v,i)=>({label:labels[i],v,wKg:(v-inter)/slope}))
  .filter(p=>Number.isFinite(p.wKg)&&p.wKg>=5&&p.wKg<=e1rmKg*1.02);
 return {...pending,ready:true,slope,inter,r2,e1rmKg,zones};
}
function computeLvp(exKey){
 const meta=LVP_META[exKey],groups=new Map();
 // Group by variation; include fast and unmarked intent, only exclude deliberately slow/controlled sets.
 for(const r of C.records?.()||[]){
  const m=r.metadata,s=r.summary;
  if(r.status!=='done'||m?.exercise!==exKey)continue;
  const w=m.weight_kg,v=s?.fastest_rep_speed_m_s??s?.mean_velocity_m_s;
  if(m.concentric_intent==='controlled'||!Number.isFinite(w)||w<=0||!Number.isFinite(v)||v<=0)continue;
  const variant=(m.variation||'').trim();
  if(!groups.has(variant))groups.set(variant,new Map());
  const loads=groups.get(variant);
  loads.set(w,Math.max(loads.get(w)??0,v));
 }
 let best=fitLvp(meta,'',new Map());
 for(const [variant,loads] of groups){
  const fit=fitLvp(meta,variant,loads);
  if(fit.ready&&(!best.ready||fit.pts.length>best.pts.length))best=fit;
  else if(!best.ready&&fit.pts.length>best.pts.length)best=fit;
 }
 return best;
}
function lvpSvg(fit){
 const unit=C.settings().unit,toU=kg=>C.fromKg(kg);
 const W=310,H=148,L=32,R=16,T=16,B=24,plotW=W-L-R,plotH=H-T-B;
 const ptsU=fit.pts.map(p=>({w:toU(p.w),v:p.v}));
 const e1rmU=toU(fit.e1rmKg);
 const minW=Math.max(0,Math.floor((ptsU[0].w-toU(12))/5)*5);
 const maxW=Math.ceil((Math.max(e1rmU,ptsU.at(-1).w)+toU(10))/5)*5;
 const minV=Math.max(0,Math.min(fit.meta.mvt,...ptsU.map(p=>p.v))-0.08);
 const maxV=Math.max(0.85,Math.max(...ptsU.map(p=>p.v))+0.12);
 const xx=w=>L+(w-minW)/Math.max(1,maxW-minW)*plotW;
 const yy=v=>T+(maxV-v)/Math.max(0.1,maxV-minV)*plotH;
 const vAtU=wU=>fit.slope*(wU/toU(1))+fit.inter;
 let s='';
 [0.8,0.6,0.4,0.2].forEach(v=>{
  if(v<minV||v>maxV)return;
  s+=`<line x1="${L}" x2="${W-R}" y1="${yy(v).toFixed(1)}" y2="${yy(v).toFixed(1)}" stroke="#14141414"/><text x="3" y="${(yy(v)+3).toFixed(1)}" font-size="8" font-weight="700" font-family="Rubik" fill="#70737a">${v.toFixed(1)}</text>`;
 });
 const mvtY=yy(fit.meta.mvt);
 s+=`<line x1="${L}" x2="${W-R}" y1="${mvtY.toFixed(1)}" y2="${mvtY.toFixed(1)}" stroke="#ff6c02" stroke-width="1.2" stroke-dasharray="3 3"/><text x="${L+4}" y="${(mvtY-4).toFixed(1)}" font-size="8" font-weight="700" fill="#d45400">${t('参考末速','Reference MVT')} ${fit.meta.mvt.toFixed(2)} m/s</text>`;
 const x1=ptsU[0].w,xLast=ptsU.at(-1).w;
 s+=`<line x1="${xx(x1).toFixed(1)}" y1="${yy(vAtU(x1)).toFixed(1)}" x2="${xx(xLast).toFixed(1)}" y2="${yy(vAtU(xLast)).toFixed(1)}" stroke="#141414" stroke-width="2.1"/>`;
 s+=`<line x1="${xx(xLast).toFixed(1)}" y1="${yy(vAtU(xLast)).toFixed(1)}" x2="${xx(e1rmU).toFixed(1)}" y2="${mvtY.toFixed(1)}" stroke="#141414" stroke-width="1.6" stroke-dasharray="4 3" opacity="0.7"/>`;
 ptsU.forEach(p=>{
  s+=`<circle cx="${xx(p.w).toFixed(1)}" cy="${yy(p.v).toFixed(1)}" r="4" fill="#2f66c7" stroke="#fff" stroke-width="1.4"/><text x="${xx(p.w).toFixed(1)}" y="${(yy(p.v)-7).toFixed(1)}" text-anchor="middle" font-size="8" font-weight="700" font-family="Rubik" fill="#1c3c78">${Math.round(p.w)}</text>`;
 });
 const rmX=xx(e1rmU),bx=Math.min(W-R-32,Math.max(L+32,rmX));
 s+=`<circle cx="${rmX.toFixed(1)}" cy="${mvtY.toFixed(1)}" r="5" fill="#ff6c02" stroke="#141414" stroke-width="1.5"/>`;
 s+=`<rect x="${(bx-32).toFixed(1)}" y="${Math.max(2,mvtY-22).toFixed(1)}" width="64" height="15" rx="4" fill="#141414"/><text x="${bx.toFixed(1)}" y="${Math.max(12,mvtY-11.5).toFixed(1)}" text-anchor="middle" font-size="8.5" font-weight="700" font-family="Rubik" fill="#ffe285">1RM ≈ ${Math.round(e1rmU)}${unit}</text>`;
 s+=`<text x="${L}" y="${H-5}" font-size="8" font-weight="700" font-family="Rubik" fill="#70737a">${minW} ${unit}</text><text x="${W-R}" y="${H-5}" text-anchor="end" font-size="8" font-weight="700" font-family="Rubik" fill="#70737a">${maxW} ${unit}</text>`;
 return `<svg class="lvp-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="${t('负荷速度回归曲线','Load-velocity profile')}">${s}</svg>`;
}
function renderLvpCard(exKey=lvpExercise){
 lvpExercise=LVP_META[exKey]?exKey:'squat';
 const fit=computeLvp(lvpExercise);
 const unit=C.settings().unit;
 const pills=['squat','bench','deadlift'].map(k=>`<button type="button" class="lvp-ex-btn${lvpExercise===k?' active':''}" data-lvp-ex="${k}">${LVP_META[k].name()}</button>`).join('');
 let body='';
 if(fit.ready){
  const e1rmStr=Math.round(C.fromKg(fit.e1rmKg));
  const fitLine=fit.r2==null?t('两点粗估','Two-point estimate'):`R² = ${fit.r2.toFixed(2)}`;
  const note=fit.variant?`${esc(fit.variant)} · ${t('基于各重量最快均速估算','Estimated from fastest rep at each load')}`:t('基于各重量最快均速估算，供训练参考','Estimated from fastest rep at each load');
  const zones=fit.zones.length?`<div class="lvp-zones">${fit.zones.map(z=>`<div class="lvp-z"><span>${z.label}</span><b>${Math.round(C.fromKg(z.wKg))} ${esc(unit)}</b><small>${z.v.toFixed(2)} m/s</small></div>`).join('')}</div>`:'';
  body=`<div class="lvp-hero"><div><span class="lvp-kicker">${fit.meta.name()} · ${t('速度估算 1RM','Velocity-based e1RM')}</span><b class="lvp-val">≈ ${e1rmStr}<small> ${esc(unit)}</small></b></div><div class="lvp-meta"><div><b>${fitLine}</b></div><div>${t(`${fit.pts.length} 个实测重量`,`${fit.pts.length} measured loads`)}</div></div></div><div class="lvp-svg-box">${lvpSvg(fit)}</div>${zones}<p class="chart-caption">${note}</p>`;
 }else{
  const count=fit.pts.length;
  const titles={
   need_weights:t(`记录 ${fit.meta.name()} 的不同重量`,`Log different loads for ${fit.meta.name()}`),
   need_span:t('重量跨度偏小','Load span is too narrow'),
   non_decreasing:t('速度未随加重下降','Speed has not slowed with load'),
   weak_fit:t('各档速度波动较大','Speeds vary too much across loads'),
   out_of_range:t('重量离极限偏远','Loads are too far from 1RM')
  };
  const descs={
   need_weights:t('填写 2 档以上不同重量，即可拟合负荷-速度曲线并估算 1RM。','Log at least 2 different loads to fit your load-velocity curve and estimate 1RM.'),
   need_span:t('建议记录轻载热身组与较重工作组（重量差至少 5 kg 且 ≥10%）。','Log a lighter warm-up and heavier working set (at least 5 kg and 10% apart).'),
   non_decreasing:t('较重组速度应低于轻载组，继续记录真实发力组即可自动校准。','Heavier loads should move slower than lighter ones; keep logging maximal-intent sets.'),
   weak_fit:t('再补录 1 组同动作有效重量即可稳定拟合曲线。','Log one more clean load to stabilize the curve.'),
   out_of_range:t('补录 1 组较重工作组，估算 1RM 会更稳。','Log one heavier working set for a steadier 1RM estimate.')
  };
  const desc=descs[fit.reason]||descs.need_weights;
  const chips=count===1
   ?`<span class="lvp-step done">✓ ${Math.round(C.fromKg(fit.pts[0].w))} ${esc(unit)}</span><span class="lvp-step">○ ${t('再记 1 个重量','1 more load')}</span>`
   :count>=2
    ?fit.pts.slice(0,3).map(p=>`<span class="lvp-step done">✓ ${Math.round(C.fromKg(p.w))} ${esc(unit)}</span>`).join('')
    :`<span class="lvp-step">○ ${t('轻载热身组','Light set')}</span><span class="lvp-step">○ ${t('较重工作组','Working set')}</span>`;
  body=`<div class="lvp-locked"><strong>${titles[fit.reason]||titles.need_weights}</strong><p>${desc}</p><div class="lvp-steps">${chips}</div></div>`;
 }
 return `<section class="lvp-card" id="report-lvp-card"><div class="lvp-head"><h3>${t('负荷-速度曲线 LVP','Load-Velocity Profile')}</h3><div class="lvp-pills">${pills}</div></div><div class="lvp-body">${body}</div></section>`;
}
async function renderReport(day,token){
 const mine=++reportToken;const chosen=/^\d{4}-\d{2}-\d{2}$/.test(day||'')?day:localDay();
 $('main').innerHTML=`<div class="loading-empty">${t('正在生成战报…','Building your card…')}</div>`;
 const r=await C.api(`/api/training-report?day=${chosen}&offset=${-new Date(chosen+'T12:00:00').getTimezoneOffset()}`);if(mine!==reportToken||!C.routeIsCurrent(token))return;
 const ex=reportExtras(r,chosen);
 const fastest=r.fastest;
 const hasVol=Number.isFinite(r.recorded_volume_kg)&&r.recorded_volume_kg>0;
 const kpi3=hasVol
  ?`<b>${num(C.fromKg(r.recorded_volume_kg),0)}<small> ${esc(C.settings().unit)}</small></b><span>${t('已记录总量','Volume')}</span>`
  :`<b>${ex.avgSpeed!=null?num(ex.avgSpeed,2):'—'}<small>${ex.avgSpeed!=null?' m/s':''}</small></b><span>${t('当日均速','Mean speed')}</span>`;
 let heroHighlight='';
 if(fastest){
  const pct=speedPosition(fastest.speed_m_s)*100;
  heroHighlight=`<div class="report-hero-hi"><div class="rhh-top"><div><span class="rhh-kicker">${t('当日最快单次','FASTEST LIFT')}</span><a class="rhh-link" href="#set/${fastest.record_id}">${C.exerciseLabel(fastest.exercise)} · ${t('第','Rep')} ${fastest.rep_number} ${t('次','')} ↗</a></div><div class="rhh-speed">${num(fastest.speed_m_s)}<small> m/s</small></div></div><div class="rhh-zone"><div class="rhh-track"><i class="rhh-dot" style="left:clamp(6px,${pct.toFixed(1)}%,calc(100% - 6px))"></i></div><div class="rhh-labels"><span>${speedScale[0]}</span><b>${speedScale[1]}</b><span>${speedScale[2]} m/s</span></div></div></div>`;
 }else if(!r.set_count){
  heroHighlight=`<div class="report-empty-hi"><strong>${t('留一张空白，等你开练。','Ready for your next session.')}</strong><p>${t('导入一段训练视频，自动生成今日速度高光与成就海报。','Import a set video to generate today’s highlight poster.')}</p><button type="button" class="button small orange" data-action="import">${t('导入训练视频','Import video')}</button></div>`;
 }
 const barsHtml=reportBarsSVG(r.records);
 const mixColors=['#346bd1','#ff6c02','#169c65','#8a5cf6'];
 const milestoneHtml=ex.allDoneCount?`<section class="report-milestone"><div class="rm-head"><h3>${t('近 14 天训练节奏','14-day rhythm')}</h3><span>${t(`累计 ${ex.allDoneCount} 组 · ${ex.activeDaysCount} 天打卡`,`${ex.allDoneCount} sets · ${ex.activeDaysCount} days`)}</span></div><div class="rm-heat">${ex.heat.map(h=>h.count?`<a class="rm-cell lv${h.lv}${h.day===chosen?' current':''}" href="#report/${h.day}" title="${h.day} · ${h.count} ${t('组','sets')}" aria-label="${h.day} ${h.count} ${t('组','sets')}"></a>`:`<span class="rm-cell${h.day===chosen?' current':''}" title="${h.day}"></span>`).join('')}</div><div class="rm-heat-cap"><span>${t('14 天前','14d ago')}</span><span>${t('点亮格可切当日战报','Tap lit square for that day')}</span><span>${t('今天','Today')}</span></div>${ex.mix.length?`<div class="rm-mix-bar">${ex.mix.map((m,i)=>`<i style="width:${Math.max(4,m.pct)}%;background:${mixColors[i%mixColors.length]}"></i>`).join('')}</div><div class="rm-mix-legend">${ex.mix.map((m,i)=>`<span><i style="background:${mixColors[i%mixColors.length]}"></i>${C.exerciseLabel(m.key)} ${m.count}${t('组','')} (${m.pct}%)</span>`).join('')}</div>`:''}</section>`:'';
 const listHtml=r.records.length?`<section class="panel report-records"><h3>${t(`当日训练明细（${r.set_count} 组）`,`Sets on this day (${r.set_count})`)}</h3>${r.records.map(x=>{
  const meta=[];
  if(x.weight_kg!=null)meta.push(C.weightLabel(x.weight_kg,0));
  meta.push(`${x.rep_count} ${t('次','reps')}`);
  if(x.quality==='review')meta.push(t('待核对','Review needed'));
  return `<a href="#set/${x.id}"><div><strong translate="no">${esc(C.displayTitle?C.displayTitle(x.title):x.title)}</strong><small>${meta.join(' · ')}</small></div><b>${num(x.mean_velocity_m_s)} <small>m/s</small></b></a>`;
 }).join('')}</section>`:'';
 $('main').innerHTML=`<div id="report-page" class="training-report" translate="no">
  <header class="report-top-row">
   <h1>${t('训练战报','Training Card')}</h1>
   <div class="report-date-nav">
    ${ex.prevDay?`<a class="rdn-btn" href="#report/${ex.prevDay}" aria-label="${t('上一个训练日','Previous training day')}">‹</a>`:`<span class="rdn-btn disabled">‹</span>`}
    <div class="rdn-date"><input id="report-day" type="date" value="${chosen}" aria-label="${t('选择日期','Choose date')}"></div>
    ${ex.nextDay?`<a class="rdn-btn" href="#report/${ex.nextDay}" aria-label="${t('下一个训练日','Next training day')}">›</a>`:`<span class="rdn-btn disabled">›</span>`}
   </div>
  </header>
  <article class="report-poster" id="report-card">
   <div class="rp-banner"><div class="rp-brand"><b>OPENVBT</b><span>TRAINING CLUB · ${chosen}</span></div><span class="rp-honor">${esc(ex.badge)}</span></div>
   <div class="rp-body">
    ${heroHighlight}
    <div class="rp-kpis">
     <div class="rp-kpi"><b>${r.set_count}</b><span>${t('记录组数','Sets logged')}</span></div>
     <div class="rp-kpi"><b>${r.rep_count}</b><span>${t('有效次数','Reps')}</span></div>
     <div class="rp-kpi">${kpi3}</div>
    </div>
    ${barsHtml}
    <div class="rp-foot"><b>MOVE WITH INTENT.</b><span>${reportReviewNote(r)||(hasVol&&ex.avgSpeed!=null?`${t('当日均速','Mean')} ${num(ex.avgSpeed,2)} m/s`:t('本机实测战报','Local training card'))}</span></div>
   </div>
  </article>
  ${r.set_count?`<div class="report-share-row"><button class="button orange" data-training="save-report">${t('保存战报海报','Save poster')}</button><button class="button" data-training="share-report">${t('分享战报','Share')}</button></div>`:''}
  ${milestoneHtml}
  ${renderLvpCard()}
  ${listHtml}
 </div>`;
 C.report={...r,_extras:ex};
}
async function cardImage(r){
 if(!r)throw new Error('Report unavailable');await document.fonts.ready;
 const ex=r._extras||{badge:t('今日打卡','Checked in'),avgSpeed:null};
 const c=document.createElement('canvas');c.width=1080;c.height=1380;const x=c.getContext('2d');
 x.fillStyle='#74a6ff';x.fillRect(0,0,c.width,c.height);
 const cardX=48,cardY=48,cardW=984,cardH=1284;
 x.fillStyle='#141414';x.fillRect(cardX+12,cardY+12,cardW,cardH);
 x.fillStyle='#fff9eb';x.fillRect(cardX,cardY,cardW,cardH);
 x.strokeStyle='#141414';x.lineWidth=6;x.strokeRect(cardX,cardY,cardW,cardH);
 // 深黑顶栏
 x.fillStyle='#141414';x.fillRect(cardX,cardY,cardW,124);
 x.fillStyle='#ffe285';x.font='700 54px Rubik, system-ui, sans-serif';x.fillText('OPENVBT',cardX+44,cardY+82);
 x.fillStyle='#cfd5df';x.font='600 24px Rubik, system-ui, sans-serif';x.fillText('TRAINING CLUB · '+r.day,cardX+210,cardY+78);
 // 荣誉徽章
 x.fillStyle='#ff6c02';x.fillRect(cardX+cardW-244,cardY+36,204,52);
 x.fillStyle='#fff';x.font='700 24px Rubik, system-ui, sans-serif';x.textAlign='center';x.fillText(ex.badge,cardX+cardW-142,cardY+70);x.textAlign='left';
 let y=cardY+166;
 // 当日最快高光卡
 if(r.fastest){
  x.fillStyle='#dbe9ff';x.fillRect(cardX+40,y,cardW-80,224);
  x.strokeStyle='#141414';x.lineWidth=4;x.strokeRect(cardX+40,y,cardW-80,224);
  x.fillStyle='#1c3c78';x.font='700 24px Rubik, system-ui, sans-serif';x.fillText(t('当日最快单次 · FASTEST LIFT','FASTEST LIFT TODAY'),cardX+72,y+52);
  x.fillStyle='#141414';x.font='700 84px Rubik, system-ui, sans-serif';x.fillText(num(r.fastest.speed_m_s)+' m/s',cardX+72,y+138);
  const pct=speedPosition(r.fastest.speed_m_s);
  const barX=cardX+72,barW=cardW-144,barY=y+172;
  const grad=x.createLinearGradient(barX,0,barX+barW,0);grad.addColorStop(0,'#ff7a45');grad.addColorStop(0.5,'#48c78e');grad.addColorStop(1,'#4b8bff');
  x.fillStyle=grad;x.fillRect(barX,barY,barW,20);x.strokeStyle='#141414';x.lineWidth=3;x.strokeRect(barX,barY,barW,20);
  x.beginPath();x.arc(barX+barW*pct,barY+10,16,0,Math.PI*2);x.fillStyle='#141414';x.fill();x.lineWidth=4;x.strokeStyle='#fff';x.stroke();
  x.fillStyle='#585f6d';x.font='600 16px Rubik, system-ui, sans-serif';
  x.fillText(speedScale[0],barX,barY+42);
  x.textAlign='center';x.fillText(speedScale[1],barX+barW/2,barY+42);
  x.textAlign='right';x.fillText(speedScale[2]+' m/s',barX+barW,barY+42);x.textAlign='left';
  y+=264;
 }
 // 3 格核心指标（避零）
 const hasVol=Number.isFinite(r.recorded_volume_kg)&&r.recorded_volume_kg>0;
 const kpis=[[String(r.set_count),t('记录组数','Sets logged')],[String(r.rep_count),t('有效次数','Reps')],hasVol?[num(C.fromKg(r.recorded_volume_kg),0)+' '+C.settings().unit,t('已记录总量','Volume')]:[ex.avgSpeed!=null?num(ex.avgSpeed,2)+' m/s':'—',t('当日均速','Mean speed')]];
 const kw=(cardW-80-40)/3;
 kpis.forEach(([val,lbl],i)=>{
  const bx=cardX+40+i*(kw+20);
  x.fillStyle='#fffef9';x.fillRect(bx,y,kw,156);x.strokeStyle='#141414';x.lineWidth=4;x.strokeRect(bx,y,kw,156);
  x.textAlign='center';x.fillStyle='#141414';x.font='700 50px Rubik, system-ui, sans-serif';x.fillText(val,bx+kw/2,y+76,kw-24);
  x.fillStyle='#585f6d';x.font='600 24px Rubik, system-ui, sans-serif';x.fillText(lbl,bx+kw/2,y+122);
 });
 x.textAlign='left';y+=196;
 // 各组柱状图
 const valid=(r.records||[]).filter(z=>Number.isFinite(z.mean_velocity_m_s)).slice(0,8);
 if(valid.length){
  const bhBox=360;
  x.fillStyle='#fffef9';x.fillRect(cardX+40,y,cardW-80,bhBox);x.strokeStyle='#141414';x.lineWidth=4;x.strokeRect(cardX+40,y,cardW-80,bhBox);
  x.fillStyle='#141414';x.font='700 26px Rubik, system-ui, sans-serif';x.fillText(t('本日各组均速对比 (m/s)','Set Speed Breakdown (m/s)'),cardX+72,y+52);
  const bestV=Math.max(...valid.map(z=>z.mean_velocity_m_s)),maxV=Math.max(0.65,bestV)*1.16;
  const plotX=cardX+80,plotW=cardW-160,plotBot=y+bhBox-64,plotH=200;
  const gap=plotW/valid.length,bw=Math.min(110,Math.max(44,gap-36));
  valid.forEach((rec,i)=>{
   const v=rec.mean_velocity_m_s,cx=plotX+gap*(i+.5),h=Math.max(24,(v/maxV)*plotH),top=plotBot-h;
   const isTop=v===bestV;
   x.fillStyle=isTop?'#ff6c02':'#74a6ff';x.fillRect(cx-bw/2,top,bw,h);
   x.strokeStyle='#141414';x.lineWidth=4;x.strokeRect(cx-bw/2,top,bw,h);
   x.textAlign='center';x.fillStyle=isTop?'#c74d00':'#141414';x.font='700 26px Rubik, system-ui, sans-serif';x.fillText(num(v,2),cx,top-14);
   x.fillStyle='#585f6d';x.font='600 22px Rubik, system-ui, sans-serif';x.fillText(`#${i+1} (${rec.rep_count})`,cx,plotBot+34);
  });
  x.textAlign='left';
 }
 // 底部落款
 x.strokeStyle='#141414';x.lineWidth=3;x.beginPath();x.moveTo(cardX+40,cardY+cardH-96);x.lineTo(cardX+cardW-40,cardY+cardH-96);x.stroke();
 x.fillStyle='#141414';x.font='700 30px Rubik, system-ui, sans-serif';x.fillText('MOVE WITH INTENT.',cardX+44,cardY+cardH-38);
 x.fillStyle='#585f6d';x.font='600 24px Rubik, system-ui, sans-serif';x.textAlign='right';x.fillText(reportReviewNote(r)||('OpenVBT · '+t('本机实测战报','Local VBT')),cardX+cardW-44,cardY+cardH-38,530);
 x.textAlign='left';
 return new Promise((resolve,reject)=>c.toBlob(b=>b?resolve(b):reject(new Error('Image export failed')),'image/png'));
}
async function shareCard(save=false){const report=C.report,blob=await cardImage(report),name=`OpenVBT-${report.day}.png`;if(window.OpenVBTNative?.shareImage){const data=await new Promise((resolve,reject)=>{const fr=new FileReader();fr.onload=()=>resolve(fr.result.split(',')[1]);fr.onerror=reject;fr.readAsDataURL(blob);});if(save&&window.OpenVBTNative.saveImage)window.OpenVBTNative.saveImage(data);else window.OpenVBTNative.shareImage(data);return;}const file=new File([blob],name,{type:'image/png'});if(!save&&navigator.canShare?.({files:[file]}))await navigator.share({files:[file],title:'OpenVBT'});else download(blob,name);}
document.addEventListener('change',e=>{if(e.target.id==='report-day')location.hash='report/'+e.target.value;});
document.addEventListener('click',async e=>{
 const lvpBtn=e.target.closest('[data-lvp-ex]');
 if(lvpBtn&&C){const card=$('report-lvp-card');if(card)card.outerHTML=renderLvpCard(lvpBtn.dataset.lvpEx);return;}
 const b=e.target.closest('[data-training]');if(!b||!C)return;const action=b.dataset.training,r=C.current();b.disabled=true;
 try{
 if(action==='highlight'){await C.api(`/api/video-export/${r.id}?scope=highlight`,{method:'POST'});watchHighlight(r.id);}
 if(action==='share-highlight')await shareVideo(b.dataset.id);
 if(action==='save-report')await shareCard(true);
 if(action==='share-report')await shareCard(false);
 }catch(err){if(err.name!=='AbortError')C.toast(err.message);}finally{if(b.isConnected)b.disabled=false;}
});
window.OpenVBTTraining={configure,mountForms,fill,values,afterDetail,localDay,renderReport,dispose:()=>{reportToken++;}};
})();
