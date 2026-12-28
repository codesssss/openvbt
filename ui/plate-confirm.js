/* A proposed detection is never a confirmed training target. */
(() => {
'use strict';
const $=id=>document.getElementById(id);
const t=(zh,en)=>document.documentElement.lang.startsWith('en')?en:zh;
let generation=0;
async function render(record,{api,onStarted}){
 const run=++generation,p=record.seed_preview;
 let box=p.box?.slice()||null,ready=false,busy=false,manual=false,gesture=null;
 const current=()=>run===generation&&$('plate-confirm-form')?.dataset.record===record.id;
 $('main').innerHTML=`<form id="plate-confirm-form" data-record="${record.id}" class="plate-confirm-grid">
 <header class="review-heading plate-heading"><a class="review-back" href="#home" aria-label="${t('返回首页','Back to home')}"><svg aria-hidden="true"><use href="#i-back"/></svg></a><h1>${t('确认杠铃片','Confirm plate')}</h1><span class="badge neutral">F${p.frame}</span></header>
 <section class="panel plate-preview-panel">
 <div class="plate-preview-stage"><canvas id="plate-canvas" width="${p.width}" height="${p.height}" aria-label="${t('选片预览','Plate preview')}"></canvas></div>
 <p id="plate-selection-status" class="chart-caption" role="status">${t('正在加载预览…','Loading preview…')}</p>
 <div class="plate-candidates" role="group" aria-label="${t('目标片候选','Plate candidates')}">${p.candidates.map((_,i)=>`<button class="chip" type="button" data-plate-candidate="${i}" aria-pressed="false" disabled>${t(`候选 ${i+1}`,`Option ${i+1}`)}</button>`).join('')}<button class="button small" id="plate-manual" type="button" disabled>${p.candidates.length?t('重新框选','Draw box'):t('手动框选','Draw box')}</button></div>
 </section>
 <section class="panel cream plate-confirm-controls">
 <div class="plate-diameter-row">
  <label class="plate-diameter-label" for="plate-diameter">${t('片径','Diameter')} <span>cm</span></label>
  <input id="plate-diameter" type="number" min="5" max="200" step=".1" value="${p.diameter_m===null?'':Number((p.diameter_m??.45)*100).toFixed(1)}" required>
  <div class="plate-presets" role="group" aria-label="${t('常用片径','Common diameters')}">${[45,35,25].map(v=>`<button type="button" class="chip small" data-plate-preset="${v}">${v}</button>`).join('')}</div>
 </div>
 <p id="plate-confirm-error" class="error-box" role="alert" hidden></p>
 <button id="plate-start" class="button orange wide" type="submit" disabled>${t('确认并开始分析','Confirm & analyze')}</button>
 <p id="plate-gate-status" class="chart-caption" role="status">${t('请选定训练中的杠铃片。','Select the plate used in the lift.')}</p>
 <details class="plate-adjust"><summary>${t('高级选项：换一帧或播放核对','More: change frame or play clip')}</summary>
 ${p.tracker==='reference'?`<p class="chart-caption">${t('从视频开头跟踪，请确认首帧中的目标。','Tracking from the start: confirm the target in frame 0.')}</p>`:`<div class="plate-frame-tools"><label for="plate-frame">${t('换一帧看清楚','Pick another frame')}</label><input id="plate-frame" type="number" min="0" max="${p.frames-1}" step="1" value="${p.frame}"><button class="button small" id="plate-load-frame" type="button">${t('读取此帧','Load frame')}</button></div>`}
 <details class="plate-video-check"><summary>${t('播放原视频，核对哪块片在运动','Play video to verify the moving plate')}</summary><video controls playsinline preload="none" src="${record.media_url}"></video></details></details>
 <div class="plate-footer-links"><a href="#home" class="back-link">${t('稍后确认','Later')}</a><button type="button" class="danger-link" data-delete="${record.id}">${t('取消并删除导入','Cancel & delete')}</button></div></section></form>`;
 const canvas=$('plate-canvas'),ctx=canvas.getContext('2d'),image=new Image();
 const diameter=$('plate-diameter'),manualButton=$('plate-manual'),startButton=$('plate-start');
 const candidates=[...document.querySelectorAll('[data-plate-candidate]')];
 const validBox=b=>b&&b[2]-b[0]>=4&&b[3]-b[1]>=4;
 const span=(a,b)=>[Math.min(a[0],b[0]),Math.min(a[1],b[1]),Math.max(a[0],b[0]),Math.max(a[1],b[1])];
 function gate(){
  if(!current())return;
  const diameterValid=diameter.validity.valid;
  const cm=diameterValid?diameter.valueAsNumber.toFixed(1)+' cm':'';
  startButton.disabled=!ready||busy||manual||!validBox(box)||!diameterValid;
  startButton.textContent=cm?t(`确认此片 · ${cm}`,`Confirm plate · ${cm}`):t('确认并开始分析','Confirm and start');
  for(const button of [...candidates,manualButton])button.disabled=!ready||busy;
  document.querySelectorAll('[data-plate-preset]').forEach(b=>{
   const active=diameterValid&&Math.abs(diameter.valueAsNumber-Number(b.dataset.platePreset))<.05;
   b.classList.toggle('active',active);
   b.setAttribute('aria-pressed',String(active));
  });
  $('plate-selection-status').textContent=manual?t('拖出杠铃片完整外缘，松手采用新框。','Drag around the entire plate and release.')
   :!ready?t('正在加载预览…','Loading preview…'):!validBox(box)?(p.candidates.length?t('请点选候选片或重新框选。','Select a candidate or draw a box.'):t('请点击「手动框选」并拖出杠铃片外缘。','Click “Draw box” and drag around the plate.'))
   :cm?t(`已选橙框内的片 · 填写片径 ${cm}`,`Orange box selected · Entered diameter ${cm}`):t('已选橙框内的片，请填写实际外径。','Orange box selected. Enter its actual diameter.');
  $('plate-gate-status').textContent=busy?t('正在提交，请稍候…','Submitting…'):!ready?t('请等待预览加载完成。','Wait for the preview.')
   :manual?t('请完成或取消框选。','Finish drawing or cancel.'):!validBox(box)?t('请选定训练中的杠铃片。','Select the plate used in the lift.')
   :!diameterValid?t('请填写 5–200 cm 的实际外径。','Enter the actual diameter between 5 and 200 cm.')
   :t('请核对橙框和片径，确认后开始分析。','Check the orange box and diameter before starting.');
 }
 function draw(draft=null){
  if(!ready||!current())return;
  ctx.drawImage(image,0,0,p.width,p.height);const lw=Math.max(3,p.width/180);
  const same=c=>box&&c.box.every((v,i)=>Math.abs(v-box[i])<.01);
  for(let i=0;i<p.candidates.length;i++){
   const c=p.candidates[i],selected=!draft&&same(c);ctx.lineWidth=lw;ctx.strokeStyle=selected?'#ff6c02':'#fff';ctx.setLineDash(selected?[]:[lw*2,lw]);ctx.strokeRect(c.box[0],c.box[1],c.box[2]-c.box[0],c.box[3]-c.box[1]);
   ctx.setLineDash([]);ctx.fillStyle=selected?'#ff6c02':'#141414';const text=''+(i+1),font=Math.max(18,p.width/32);ctx.font=`bold ${font}px sans-serif`;ctx.fillRect(c.box[0],c.box[1],font*1.5,font*1.5);ctx.fillStyle='#fff';ctx.fillText(text,c.box[0]+font*.3,c.box[1]+font*1.1);
   candidates[i].classList.toggle('active',Boolean(same(c)));
   candidates[i].setAttribute('aria-pressed',String(Boolean(same(c))));
  }
  const visible=draft||box;
  if(validBox(visible)){ctx.strokeStyle='#ff6c02';ctx.lineWidth=lw*1.4;ctx.setLineDash([]);ctx.strokeRect(visible[0],visible[1],visible[2]-visible[0],visible[3]-visible[1]);}
  canvas.dataset.selectedBox=validBox(box)?box.map(Math.round).join(','):'';
 }
 function setManual(enabled){
  manual=enabled;gesture=null;
  canvas.classList.toggle('drawing',enabled);
  manualButton.textContent=enabled?t('取消框选','Cancel drawing'):(p.candidates.length?t('重新框选','Draw a new box'):t('手动框选','Draw box'));
  draw();gate();
 }
 function choose(next){box=next.slice();setManual(false);}
 function point(e){const b=canvas.getBoundingClientRect();return [Math.max(0,Math.min(p.width,Math.round((e.clientX-b.left)/b.width*p.width))),Math.max(0,Math.min(p.height,Math.round((e.clientY-b.top)/b.height*p.height)))];}
 const moved=(e,g)=>Math.max(Math.abs(e.clientX-g.x),Math.abs(e.clientY-g.y))>=10;
 canvas.onpointerdown=e=>{
  if(!ready||busy||!e.isPrimary||e.button!==0)return;
  gesture={id:e.pointerId,x:e.clientX,y:e.clientY,origin:point(e),moved:false};
  if(manual)canvas.setPointerCapture(e.pointerId);
 };
 canvas.onpointermove=e=>{
  if(busy||gesture?.id!==e.pointerId)return;
  gesture.moved ||= moved(e,gesture);
  if(manual&&gesture.moved)draw(span(gesture.origin,point(e)));
 };
 canvas.onpointerup=e=>{
  if(busy||gesture?.id!==e.pointerId)return;
  const g=gesture,q=point(e),drag=g.moved||moved(e,g);
  gesture=null;
  if(manual){
   const next=span(g.origin,q);
   if(drag&&validBox(next))choose(next);
   else draw();
  }else if(!drag){
   const matches=p.candidates.filter(c=>q[0]>=c.box[0]&&q[0]<=c.box[2]&&q[1]>=c.box[1]&&q[1]<=c.box[3]);
   if(matches.length){
    matches.sort((a,b)=>(a.box[2]-a.box[0])*(a.box[3]-a.box[1])-(b.box[2]-b.box[0])*(b.box[3]-b.box[1]));
    choose(matches[0].box);
   }
  }
 };
 canvas.onpointercancel=canvas.onlostpointercapture=e=>{
  if(gesture?.id!==e.pointerId)return;
  gesture=null;draw();
 };
 candidates.forEach((button,i)=>{button.onclick=()=>choose(p.candidates[i].box);});
 document.querySelectorAll('[data-plate-preset]').forEach(b=>{b.onclick=()=>{if(busy)return;diameter.value=Number(b.dataset.platePreset).toFixed(1);gate();};});
 manualButton.onclick=()=>setManual(!manual);
 diameter.oninput=gate;
 if($('plate-load-frame'))$('plate-load-frame').onclick=async()=>{
  if(busy)return;const input=$('plate-frame');if(!input.reportValidity())return;
  const frame=Number(input.value);busy=true;setManual(false);$('plate-confirm-error').hidden=true;
  try{const fresh=await api(`/api/jobs/${record.id}/preview`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({frame})});if(!current())return;fresh.seed_preview.diameter_m=diameter.validity.valid?diameter.valueAsNumber/100:null;await render(fresh,{api,onStarted});}
  catch(e){if(current()){$('plate-confirm-error').textContent=e.message;$('plate-confirm-error').hidden=false;busy=false;gate();}}
 };
 $('plate-confirm-form').onsubmit=async e=>{
  e.preventDefault();gate();if(startButton.disabled)return;busy=true;gesture=null;gate();$('plate-confirm-error').hidden=true;
  try{const result=await api(`/api/jobs/${record.id}/confirm`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({revision:p.revision,box,diameter_m:diameter.valueAsNumber/100,target_confirmed:true,diameter_confirmed:true})});if(current())await onStarted(result);}
  catch(err){if(current()){$('plate-confirm-error').textContent=err.message;$('plate-confirm-error').hidden=false;busy=false;gate();}}
 };
 image.onload=()=>{if(current()){ready=true;setManual(p.selection==='manual_required'||!validBox(box));}};
 image.onerror=()=>{if(current()){gate();$('plate-selection-status').textContent=t('预览加载失败，请刷新页面或换一帧。','Preview failed to load. Refresh or try another frame.');$('plate-confirm-form')?.querySelector('.plate-adjust')?.setAttribute('open','');}};
 image.src=record.poster_url+'?preview='+encodeURIComponent(p.revision);gate();
}
window.OpenVBTPlateConfirm={render};
})();
