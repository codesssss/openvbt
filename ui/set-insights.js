/* Explain measured facts; the speed-drop reminder remains a user preference. */
(() => {
'use strict';
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const num=(v,d=1)=>Number.isFinite(v)?v.toFixed(d):'—';
function trajectoryStats(r){
 const a=r?.analysis,frames=a?.frame_indices||[],path=a?.bar_path||[];
 const all=a?.repetitions||[],reps=all.filter(x=>x.kind==='concentric');
 if(!frames.length||!path.length||!reps.length)return null;
 const pointsIn=(s,e)=>{
  const pts=[];
  for(let i=0;i<frames.length;i++){
   const f=frames[i];
   if(f<s||f>e)continue;
   const pt=path[i];
   if(pt&&Number.isFinite(pt[0])&&Number.isFinite(pt[1]))pts.push(pt);
  }
  return pts;
 };
 const perRep=[];
 for(const rep of reps){
  const up=pointsIn(rep.start_frame,rep.end_frame);
  if(up.length<2)continue;
  let minX=Infinity,maxX=-Infinity,minY=Infinity,maxY=-Infinity;
  for(const [x,y] of up){if(x<minX)minX=x;if(x>maxX)maxX=x;if(y<minY)minY=y;if(y>maxY)maxY=y;}
  const spanCm=(maxX-minX)*100;
  let loopGapCm=null;
  const downPhase=all.find(p=>p.kind==='eccentric'&&p.rep_number===rep.rep_number);
  if(downPhase){
   const dn=pointsIn(downPhase.start_frame,downPhase.end_frame);
   const h=maxY-minY;
   if(dn.length>=2&&h>0.05){
    const lo=minY+h*.2,hi=maxY-h*.2;
    const upMid=up.filter(p=>p[1]>=lo&&p[1]<=hi),dnMid=dn.filter(p=>p[1]>=lo&&p[1]<=hi);
    if(upMid.length&&dnMid.length){
     const mxU=upMid.reduce((s,p)=>s+p[0],0)/upMid.length;
     const mxD=dnMid.reduce((s,p)=>s+p[0],0)/dnMid.length;
     loopGapCm=Math.abs(mxU-mxD)*100;
    }
   }
  }
  perRep.push({rep:rep.rep_number,spanCm,loopGapCm,romCm:Math.abs(rep.range_of_motion)*100});
 }
 if(!perRep.length)return null;
 const avgSpanCm=perRep.reduce((s,x)=>s+x.spanCm,0)/perRep.length;
 const worst=perRep.reduce((b,x)=>x.spanCm>b.spanCm?x:b,perRep[0]);
 const gaps=perRep.map(x=>x.loopGapCm).filter(Number.isFinite);
 const avgLoopGapCm=gaps.length?gaps.reduce((s,v)=>s+v,0)/gaps.length:null;
 const roms=perRep.map(x=>x.romCm);
 return {
  count:perRep.length,
  perRep,
  avgSpanCm,
  maxSpanCm:worst.spanCm,
  worstRep:worst.rep,
  firstSpanCm:perRep[0].spanCm,
  lastSpanCm:perRep.at(-1).spanCm,
  avgLoopGapCm,
  minRomCm:Math.min(...roms),
  maxRomCm:Math.max(...roms)
 };
}
function intensityInfo(ex,meanV,t){
 if(!Number.isFinite(meanV))return null;
 const table={
  squat:[
   [.75,t('爆发力 / 轻载热身区','Power / light warm-up'),t('爆发轻载','Power'),'cool',t('轻载高速，侧重神经激活与速度输出','High speed; emphasizes neural drive')],
   [.50,t('速度力量 / 肌肥大甜区','Strength-speed / hypertrophy'),t('力量甜区','Sweet spot'),'good',t('兼顾机械张力与动作质量，属高质量有效组','Balances tension and crisp movement quality')],
   [.35,t('最大力量攻坚区','Maximal strength zone'),t('最大力量','Heavy'),'warm',t('高负荷慢速区，接近深蹲粘滞速度','Heavy load approaching squat sticking speed')],
   [0,t('极限力竭区间','Near-maximal grind'),t('极限强度','Max effort'),'warn',t('接近深蹲粘滞极限（~0.30 m/s），余量极小','Near squat failure speed (~0.30 m/s)')]
  ],
  deadlift:[
   [.65,t('速度拉 / 爆发区','Speed pull / power'),t('速度爆发','Power'),'cool',t('启动干脆、速度偏快，偏爆发或热身负荷','Fast break off the floor; speed or warm-up load')],
   [.45,t('力量 / 肌肥大甜区','Strength / hypertrophy'),t('力量甜区','Sweet spot'),'good',t('硬拉有效刺激区间，发力连贯','Productive deadlift training zone')],
   [.30,t('最大力量攻坚区','Maximal strength zone'),t('最大力量','Heavy'),'warm',t('高重量硬拉区间，离地发力考验核心','Heavy deadlift load demanding tight bracing')],
   [0,t('极限锁定区间','Near-maximal grind'),t('极限强度','Max effort'),'warn',t('接近硬拉粘滞极限（~0.20 m/s），注意护腰','Near deadlift failure speed (~0.20 m/s)')]
  ],
  bench:[
   [.65,t('爆发 / 轻载区','Power / light load'),t('爆发轻载','Power'),'cool',t('推起轻快，侧重爆发或技术热身','Crisp speed; power or technical warm-up')],
   [.40,t('速度力量 / 肌肥大甜区','Strength-speed / hypertrophy'),t('力量甜区','Sweet spot'),'good',t('卧推高效增力与肌肥大区间','Productive strength and hypertrophy zone')],
   [.25,t('最大力量攻坚区','Maximal strength zone'),t('最大力量','Heavy'),'warm',t('大重量攻坚区，注意控制落杠与胸口粘滞点','Heavy zone; watch the sticking point off chest')],
   [0,t('极限力竭区间','Near-maximal grind'),t('极限强度','Max effort'),'warn',t('接近卧推极限速度（~0.17 m/s），建议保护','Near bench failure speed (~0.17 m/s)')]
  ],
  row:[
   [.80,t('爆发力 / 轻载区','Power / light load'),t('爆发轻载','Power'),'cool',t('拉起轻快干脆，偏爆发或技术热身','Crisp bar speed; power or warm-up load')],
   [.55,t('力量 / 肌肥大甜区','Strength / hypertrophy'),t('力量甜区','Sweet spot'),'good',t('兼顾背部张力与控制质量的高性价比区间','Productive rowing zone balancing tension and control')],
   [.40,t('大重量攻坚区','Heavy strength zone'),t('大重量','Heavy'),'warm',t('负荷偏重，注意锁定躯干避免猛力甩背','Heavy row load; lock torso to avoid excessive swing')],
   [0,t('极慢易借力区间','Grinding — high swing risk'),t('极慢注意','Grind'),'warn',t('速度过慢易靠惯性甩背借力，可微调减重保质量','Very slow speed invites hip heave; consider lighter load')]
  ]
 };
 const bands=table[ex];
 if(!bands)return {title:t(`均速 ${num(meanV,2)} m/s`,`Mean ${num(meanV,2)} m/s`),badge:t('已分析','Analyzed'),tone:'cool',note:t('非标准动作，建议纵向对比同动作历史均速','Compare longitudinally against your own history')};
 for(const [min,title,badge,tone,note] of bands){
  if(meanV>=min)return {title,badge,tone,note};
 }
 return null;
}
let lastBriefCtx=null;
function brief(r,poseResult,reminder,language='zh-CN'){
 lastBriefCtx={r,reminder,language};
 const t=(zh,en)=>language==='en'?en:zh,f=r.review?.insights,a=r.analysis;
 if(!f||!a)return '';
 const pref=typeof reminder==='object'&&reminder?reminder:{enabled:false,limit:20,basis:'first_last'};
 const limit=Number.isFinite(pref.limit)&&pref.limit>0&&pref.limit<=100?pref.limit:20;
 const enabled=pref.enabled===true,basis=pref.basis==='fastest_last'?'fastest_last':'first_last';
 const ex=r.metadata?.exercise||'other';
 const hardLimits=(f.limitations||[]).filter(x=>x!=='unvalidated_exercise');
 const supportedRef=['squat','deadlift','bench','row'].includes(ex);
 const referenceOnly=(f.limitations||[]).includes('unvalidated_exercise')&&supportedRef&&!hardLimits.length;
 const limited=hardLimits.length>0||((f.limitations||[]).includes('unvalidated_exercise')&&!supportedRef);
 const single=f.status==='single'||(!limited&&f.rep_count===1);
 if(limited){
  return `<section class="panel set-brief warn" id="set-brief" aria-label="${t('本组解读','Set takeaways')}">
   <div class="brief-head"><h2>${t('本组解读','Set takeaways')}</h2><span class="brief-badge warn">${t('先核对数据','Verify first')}</span></div>
   <p class="brief-limited">${t('部分帧跟踪或标定尚未确认，暂缓给出训练强度与代偿结论。','Tracking or calibration needs verification before interpreting load or form.')}</p>
   <div class="brief-actions"><button type="button" class="button small" data-action="insight-quality">${t('核对选片与标定','Check plate & calibration')} ›</button></div>
  </section>`;
 }
 const reps=(a.repetitions||[]).filter(x=>x.kind==='concentric');
 const zone=intensityInfo(ex,a.mean_velocity,t);
 const s=f.speed;
 const items=[];
 let badgeText=zone?.badge||t('已完成','Ready'),badgeTone=zone?.tone||'good';

 // 1. Intensity / VBT Zone
 if(zone){
  const detail=single
   ?t(`均速 ${num(a.mean_velocity,2)} m/s · 峰值 ${num(a.peak_velocity,2)} m/s，${zone.note}`,`Mean ${num(a.mean_velocity,2)} · peak ${num(a.peak_velocity,2)} m/s. ${zone.note}`)
   :t(`均速 ${num(a.mean_velocity,2)} m/s · 末次 ${num(s?.last?.speed_m_s,2)} m/s，${zone.note}`,`Mean ${num(a.mean_velocity,2)} · last ${num(s?.last?.speed_m_s,2)} m/s. ${zone.note}`);
  items.push({tag:t('强度','LOAD'),tone:zone.tone,title:zone.title,detail});
 }

 // 2. Fatigue Rhythm & Inflection
 let fastestRep=null,lastRep=reps.at(-1)||null,peakDrop=null;
 if(single&&reps[0]){
  const rep=reps[0],romCm=Math.abs(rep.range_of_motion)*100,dur=rep.duration_ms/1000;
  items.push({
   tag:t('发力','EFFORT'),tone:'cool',
   title:t(`单次完成 · 举起耗时 ${num(dur,2)} s`,`Single lift · ${num(dur,2)} s ascent`),
   detail:t(`杠铃竖直行程 ${num(romCm,0)} cm；录满 2 次及以上可自动评估疲劳拐点`,`Vertical travel ${num(romCm,0)} cm. Record 2+ reps for fatigue pacing.`)
  });
 }else if(reps.length>=2&&s){
  fastestRep=reps.reduce((best,x)=>x.average_velocity>best.average_velocity?x:best,reps[0]);
  const peakV=fastestRep.average_velocity,lastV=lastRep.average_velocity;
  peakDrop=peakV>0?(peakV-lastV)/peakV*100:0;
  const firstLast=Number.isFinite(s.loss_pct)?s.loss_pct:(s.first?.speed_m_s>0?(s.first.speed_m_s-lastV)/s.first.speed_m_s*100:0);
  const remVal=basis==='fastest_last'?peakDrop:firstLast;
  const reached=enabled&&Number.isFinite(remVal)&&remVal>=limit;
  const inflection=reps.find(x=>x.rep_number>fastestRep.rep_number&&peakV>0&&(peakV-x.average_velocity)/peakV*100>=15);
  let fTitle,fDetail,fTone='good';
  if(firstLast<-2){
   fTitle=t('后程提速，前程偏保守','Finished faster than the start');
   fDetail=t(`首次 ${num(s.first.speed_m_s,2)} → 末次 ${num(lastV,2)} m/s，可核对起手节奏与发力意图`,`${num(s.first.speed_m_s,2)} → ${num(lastV,2)} m/s. Check opening tempo and intent.`);
   fTone='cool';
  }else if(peakDrop<10){
   fTitle=t('全程输出平稳，疲劳很轻','Steady speed with minimal fatigue');
   fDetail=t(`峰值→末次仅掉速 ${num(peakDrop,1)}%，偏高质量/爆发刺激，下组可维持或微加重`,`Peak-to-last drop ${num(peakDrop,1)}%. High quality; hold or nudge load up.`);
   fTone='cool';
  }else if(peakDrop<20){
   fTitle=t('掉速适中，力量增长性价比高','Optimal strength-efficiency drop');
   fDetail=t(`第 ${fastestRep.rep_number} 次最快（${num(peakV,2)}），末次较峰值掉速 ${num(peakDrop,1)}%，下组按原计划继续`,`Rep ${fastestRep.rep_number} fastest (${num(peakV,2)}), ${num(peakDrop,1)}% drop to last. Stay on plan.`);
   fTone='good';
  }else if(peakDrop<30){
   fTitle=inflection&&inflection.rep_number>2
    ?t(`前 ${inflection.rep_number-1} 次稳，第 ${inflection.rep_number} 次出现疲劳拐点`,`Steady for ${inflection.rep_number-1} reps; drop hits on rep ${inflection.rep_number}`)
    :t('已踩到力量 / 肌肥大疲劳临界线','At the strength-hypertrophy fatigue threshold');
   fDetail=t(`第 ${fastestRep.rep_number} 次最快（${num(peakV,2)}），末次较峰值掉速 ${num(peakDrop,1)}%，下组维持重量、留足组休`,`Rep ${fastestRep.rep_number} fastest (${num(peakV,2)}), ${num(peakDrop,1)}% peak drop. Hold load and rest well.`);
   fTone='warm';
  }else{
   fTitle=t('高疲劳区，末次掉速明显','High fatigue — steep late speed drop');
   fDetail=t(`末次较峰值掉速 ${num(peakDrop,1)}%，代谢压力大且易变形，不建议继续硬加次数`,`${num(peakDrop,1)}% drop from peak. High fatigue; avoid grinding extra reps.`);
   fTone='warn';badgeTone='warn';badgeText=t('高疲劳注意','High fatigue');
  }
  if(reached){badgeTone='warn';badgeText=t('已达提醒线','Limit reached');fTone='warn';}
  items.push({tag:t('疲劳','PACING'),tone:fTone,title:fTitle,detail:fDetail});
 }

 // 3. Bar Path Trajectory Conclusion (Horizontal Sway + Up/Down Separation + Travel)
 const traj=trajectoryStats(r);
 if(traj){
  const isBench=ex==='bench';
  const span=traj.avgSpanCm,maxS=traj.maxSpanCm,gap=traj.avgLoopGapCm;
  const romDiff=traj.maxRomCm-traj.minRomCm;
  const romText=traj.count>1
   ?t(`行程 ${num(traj.minRomCm,0)}–${num(traj.maxRomCm,0)} cm`,`Travel ${num(traj.minRomCm,0)}–${num(traj.maxRomCm,0)} cm`)
   :t(`行程 ${num(traj.minRomCm,0)} cm`,`Travel ${num(traj.minRomCm,0)} cm`);
  const gapText=Number.isFinite(gap)
   ?(gap<=3.5?t(` · 上下行贴合（间距 ${num(gap,1)} cm）`,` · tight up/down path (${num(gap,1)} cm)`):t(` · 上下行间距 ${num(gap,1)} cm`,` · up/down gap ${num(gap,1)} cm`))
   :'';
  const lateWorse=traj.count>1&&traj.lastSpanCm-traj.firstSpanCm>=3;
  let tTitle,tTone='good';
  if(isBench){
   if(span<=12){tTitle=t('推起斜线平稳，符合卧推轨迹特征','Smooth angled bench path');tTone='good';}
   else{tTitle=t(`水平跨度偏大（均 ${num(span,1)} cm），可核对落点`,`Wide horizontal bar span (${num(span,1)} cm)`);tTone='warm';}
  }else if(span<=4.5&&(!Number.isFinite(gap)||gap<=3.5)){
   tTitle=t('杠铃垂直贴线，足中重心极稳','Vertical bar path — rock-solid balance');tTone='good';
  }else if(span<=8){
   tTitle=lateWorse
    ?t('前稳后散，末次轨迹横向偏移增大','Bar path widened on the last rep')
    :Number.isFinite(gap)&&gap>4
     ?t('上行与下放略有错位，整体可控','Slight up/down path separation; controlled overall')
     :t('轨迹略带横向偏移，整体接近垂直','Slight horizontal sway; mostly vertical');
   tTone=lateWorse?'warm':'good';
  }else{
   tTitle=t(`杠铃横向偏移偏大（最大 ${num(maxS,1)} cm），注意控稳足中重心`,`Noticeable horizontal drift (max ${num(maxS,1)} cm) — check mid-foot balance`);
   tTone='warm';
  }
  const romWarn=traj.count>1&&romDiff>6?t(` · 幅度差 ${num(romDiff,0)} cm`,` · ${num(romDiff,0)} cm ROM spread`):'';
  const tDetail=t(`上行横向偏移均 ${num(span,1)} cm${traj.count>1?`（第 ${traj.worstRep} 次最大 ${num(maxS,1)} cm）`:''}${gapText} · ${romText}${romWarn}`,
   `Avg horizontal sway ${num(span,1)} cm${traj.count>1?` (max ${num(maxS,1)} cm on rep ${traj.worstRep})`:''}${gapText} · ${romText}${romWarn}`);
  items.push({tag:t('轨迹','PATH'),tone:tTone,title:tTitle,detail:tDetail});
 }

 // 4. Joint Posture Conclusion (Coupled Mechanics preferred, raw-angle fallback)
 const mech=poseResult?.mechanics;
 const poseRows=poseResult?.summary?.repetitions||[];
 const firstPose=poseRows.length>1&&poseRows[0]?.angles?poseRows[0]:null;
 const lastPose=poseRows.length>1&&poseRows.at(-1)?.angles?poseRows.at(-1):null;
 let jumpPoseFrame=lastPose?.frame??null;
 let jumpPoseRep=lastPose?.rep_number??null;
 if(mech?.status==='ready'&&mech.takeaway){
  const tk=mech.takeaway;
  if(Number.isInteger(tk.jump_frame))jumpPoseFrame=tk.jump_frame;
  if(Number.isInteger(tk.jump_rep))jumpPoseRep=tk.jump_rep;
  let formTitle=t(tk.title_zh,tk.title_en);
  let formDetail=t(tk.detail_zh,tk.detail_en);
  let formTone=tk.tone||'good';
  if(reps.length>=2&&Number.isFinite(peakDrop)){
   if(peakDrop<15&&tk.late_compensation===true){
    formTitle=t('看似稳速，实为代偿保速（接近技术力竭）','Speed held steady via technical compensation');
    formDetail=`${t(`速度仅降 ${num(peakDrop,1)}%`,`Speed dropped only ${num(peakDrop,1)}%`)} · ${t(tk.title_zh,tk.title_en)}`;
    formTone='warn';
   }else if(peakDrop>=20&&tk.compensation===false){
    formTitle=t('高疲劳下动作极稳，属扎实肌肉刺激','Solid form maintained under heavy fatigue');
    formDetail=`${t(`掉速 ${num(peakDrop,1)}% 未出现动作变形`,`${num(peakDrop,1)}% speed drop without form breakdown`)} · ${t(tk.detail_zh,tk.detail_en)}`;
    formTone='good';
   }
  }
  items.push({tag:t('技术','FORM'),tone:formTone,title:formTitle,detail:formDetail});
 }else if(firstPose&&lastPose){
  const k1=Math.round(firstPose.angles.knee_flexion),kn=Math.round(lastPose.angles.knee_flexion),kd=kn-k1;
  const t1=Math.round(firstPose.angles.torso_inclination),tn=Math.round(lastPose.angles.torso_inclination),td=tn-t1;
  const kSign=kd>0?'+'+kd:String(kd),tSign=td>0?'+'+td:String(td);
  let formTitle,formDetail,formTone='good';
  if(ex==='squat'){
   if(kd<=-8&&td>=7){
    formTitle=t('末次蹲浅且前倾增大，出现疲劳代偿','Shallower depth & more forward lean late');
    formDetail=t(`膝屈曲 ${k1}°→${kn}°（${kSign}°），躯干倾角 ${t1}°→${tn}°（${tSign}°）`,`Knee ${k1}°→${kn}° (${kSign}°), torso ${t1}°→${tn}° (${tSign}°)`);
    formTone='warn';
   }else if(kd<=-8){
    formTitle=t('末次蹲深变浅，但躯干稳住了','Depth shortened on last rep; torso stayed solid');
    formDetail=t(`膝屈曲 ${k1}°→${kn}°（${kSign}°），疲惫时略早起身；躯干仅变化 ${tSign}°`,`Knee ${k1}°→${kn}° (${kSign}°); torso changed only ${tSign}°`);
    formTone='warm';
   }else if(td>=7){
    formTitle=t('末次躯干前倾增大，注意防早安深蹲','More torso lean on the last rep');
    formDetail=t(`躯干倾角 ${t1}°→${tn}°（${tSign}°），膝屈曲 ${k1}°→${kn}°`,`Torso ${t1}°→${tn}° (${tSign}°), knee ${k1}°→${kn}°`);
    formTone='warm';
   }else{
    formTitle=t('首末次动作姿态一致，控制扎实','Consistent posture from first to last rep');
    formDetail=t(`膝屈曲 ${k1}°→${kn}°，躯干 ${t1}°→${tn}°，疲劳下未见明显代偿`,`Knee ${k1}°→${kn}°, torso ${t1}°→${tn}° with minimal shift`);
    formTone='good';
   }
  }else{
   const bigShift=Math.abs(td)>=8||Math.abs(kd)>=10;
   formTitle=bigShift?t('首末次姿态有变化，建议对照画面','Posture shifted between first and last rep'):t('首末次姿态基本稳定','Stable posture from first to last');
   formDetail=t(`膝屈曲 ${k1}°→${kn}°，躯干 ${t1}°→${tn}°`,`Knee ${k1}°→${kn}°, torso ${t1}°→${tn}°`);
   formTone=bigShift?'warm':'good';
  }
  items.push({tag:t('姿态','POSE'),tone:formTone,title:formTitle,detail:formDetail});
 }

 const hist=r.review?.history;
 if(hist?.status==='ready'&&Number.isFinite(hist.delta_m_s)){
  const up=hist.delta_m_s>=0,sign=up?'+':'';
  items.push({
   tag:t('对比','TREND'),tone:up?'good':'cool',
   title:hist.is_record?t('刷新同重量速度新高','New personal speed best at this load'):up?t(`同重量比上次快 ${sign}${num(hist.delta_m_s,2)} m/s`,`${sign}${num(hist.delta_m_s,2)} m/s faster than last time`):t(`同重量比上次慢 ${num(Math.abs(hist.delta_m_s),2)} m/s`,`${num(Math.abs(hist.delta_m_s),2)} m/s slower than last time`),
   detail:t(`对比上次同条件训练（${sign}${num(hist.delta_pct,1)}%），平均行程 ${num(hist.previous.mean_travel_m*100,0)} → ${num(hist.mean_travel_m*100,0)} cm`,`Vs previous matching set (${sign}${num(hist.delta_pct,1)}%), travel ${num(hist.previous.mean_travel_m*100,0)} → ${num(hist.mean_travel_m*100,0)} cm.`)
  });
 }

 const actions=[];
 if(reps.length>=2){
  actions.push(`<a href="#compare/${esc(r.id)}" class="button small" data-action="first-last">${t('首末次并排对比','Compare first & last')} ›</a>`);
 }
 if(r.has_video&&Number.isInteger(jumpPoseFrame)&&jumpPoseRep!=null){
  actions.push(`<button type="button" class="button small" data-brief-pose="${jumpPoseFrame}" data-brief-rep="${jumpPoseRep}">${t(`看第 ${jumpPoseRep} 次关键帧`,`Rep ${jumpPoseRep} pose`)} ›</button>`);
 }else if(r.has_video&&lastRep){
  actions.push(`<button type="button" class="button small" data-seek="${lastRep.start_frame}" data-rep="${lastRep.rep_number}">${t(`看第 ${lastRep.rep_number} 次画面`,`View rep ${lastRep.rep_number}`)} ›</button>`);
 }

 const refNote=referenceOnly?`<small class="brief-ref-note"> · ${t('参考基准','Reference thresholds')}</small>`:'';
 return `<section class="panel set-brief" id="set-brief" aria-label="${t('本组解读','Set takeaways')}">
  <div class="brief-head"><h2>${t('本组解读','Set takeaways')}${refNote}</h2><span class="brief-badge ${badgeTone}">${esc(badgeText)}</span></div>
  <ul class="brief-list">${items.map(it=>`<li class="brief-item ${it.tone}"><span class="brief-tag">${esc(it.tag)}</span><div><strong>${esc(it.title)}</strong><p>${esc(it.detail)}</p></div></li>`).join('')}</ul>
  ${actions.length?`<div class="brief-actions">${actions.join('')}</div>`:''}
 </section>`;
}
function updateBrief(r,poseResult){
 const slot=document.getElementById('set-brief-slot');
 if(!slot||!lastBriefCtx||lastBriefCtx.r?.id!==r?.id)return;
 slot.innerHTML=brief(r,poseResult,lastBriefCtx.reminder,lastBriefCtx.language);
}
window.OpenVBTInsights={brief,updateBrief,trajectoryStats};
})();
