/* Shared controls for the local web app and the Android WebView. */
(()=>{
'use strict';
const t=(zh,en)=>document.documentElement.lang.startsWith('en')?en:zh;
const node=(tag,cls,text)=>{const el=document.createElement(tag);if(cls)el.className=cls;if(text)el.textContent=text;return el;};
function button(cls,text){const el=node('button',cls,text);el.type='button';return el;}
function text(el,value){if(el.textContent!==value)el.textContent=value;}
const controls=new WeakMap();
let active=null,serial=0;

function closeChoice(restore=false){
 if(!active)return false;
 const {trigger,panel}=active;active=null;
 if(restore&&trigger.isConnected)trigger.focus({preventScroll:true});
 trigger.setAttribute('aria-expanded','false');panel.hidden=true;
 return true;
}
function changed(source,value){
 if(source.value===value)return;
 source.value=value;
 source.dispatchEvent(new Event('input',{bubbles:true}));
 source.dispatchEvent(new Event('change',{bubbles:true}));
}
function caption(source){
 const label=source.labels?.[0];
 if(!label)return t('选择','Choose');
 const copy=label.cloneNode(true);
 copy.querySelectorAll('select,input,button,.qw-choice').forEach(el=>el.remove());
 return copy.textContent.trim().replace(/\s+/g,' ')||t('选择','Choose');
}
function choice(source,calendar){
 const wrap=node('span','qw-choice'),trigger=button('qw-choice-toggle'),value=node('span','qw-choice-value'),panel=node('span','qw-choice-panel');
 const arrow=node('span','qw-choice-arrow');arrow.setAttribute('aria-hidden','true');trigger.append(value,arrow);
 panel.id='qw-pick-'+(++serial);panel.hidden=true;trigger.setAttribute('aria-controls',panel.id);trigger.setAttribute('aria-expanded','false');
 if(!calendar)trigger.setAttribute('aria-haspopup','listbox');
 wrap.dataset.for=source.id;wrap.append(trigger,panel);source.after(wrap);source.dataset.qwSource='';source.hidden=true;
 const state={wrap,trigger,panel};
 const label=()=>source.getAttribute('aria-label')||caption(source);
 function sync(){
  const selected=calendar?source.value:source.selectedOptions[0]?.textContent.trim();
  const shown=selected||t('请选择','Choose an option');
  text(value,shown);
  trigger.setAttribute('aria-label',label()+' · '+shown);
  trigger.disabled=source.matches(':disabled')||(!calendar&&!source.length);
  if(active===state&&trigger.disabled)closeChoice();
 }
 state.sync=sync;controls.set(source,state);
 // Keep programmatic changes from the existing forms reflected in their visible controls.
 const prototype=calendar?HTMLInputElement.prototype:HTMLSelectElement.prototype;
 for(const property of calendar?['value']:['value','selectedIndex']){
  const {get,set}=Object.getOwnPropertyDescriptor(prototype,property);
  Object.defineProperty(source,property,{configurable:true,get,set(next){set.call(this,next);sync();}});
 }
 source.addEventListener('change',sync);
 const selectValue=newValue=>{closeChoice(true);changed(source,newValue);};
 const options=()=>[...source.options];
 const unavailable=o=>o.disabled||Boolean(o.closest('optgroup')?.disabled);
 function drawOptions(focus=false){
  panel.setAttribute('role','listbox');panel.setAttribute('aria-label',label());
  const entries=options().map((o,index)=>{
   const item=button('qw-choice-option',o.textContent.trim());item.tabIndex=-1;
   item.disabled=unavailable(o);item.dataset.index=index;
   item.setAttribute('role','option');item.setAttribute('aria-selected',String(o.selected));
   item.onclick=()=>selectValue(o.value);
   return item;
  });
  panel.replaceChildren(...entries);
  const current=entries[source.selectedIndex];
  if(current&&!current.disabled){
   // Scroll the option list itself, without jumping the underlying page.
   panel.scrollTop=Math.max(0,current.offsetTop-(panel.clientHeight-current.offsetHeight)/2);
   if(focus)current.focus({preventScroll:true});
  }else if(focus)entries.find(el=>!el.disabled)?.focus({preventScroll:true});
 }
 const dateString=date=>[date.getFullYear(),date.getMonth()+1,date.getDate()].map((v,i)=>i?String(v).padStart(2,'0'):v).join('-');
 let month=null;
 function drawCalendar(focus=false){
  panel.setAttribute('role','group');panel.setAttribute('aria-label',label());
  const locale=t('zh-CN','en'),year=month.getFullYear(),index=month.getMonth();
  const header=node('span','qw-calendar-head');
  const prev=button('qw-calendar-nav','‹'),next=button('qw-calendar-nav','›');
  prev.setAttribute('aria-label',t('上个月','Previous month'));next.setAttribute('aria-label',t('下个月','Next month'));
  for(const [el,delta] of [[prev,-1],[next,1]])el.onclick=()=>{month=new Date(year,index+delta,1,12);drawCalendar();panel.querySelector(delta<0?'.qw-calendar-nav:first-child':'.qw-calendar-nav:last-child')?.focus({preventScroll:true});};
  header.append(prev,node('strong','',new Intl.DateTimeFormat(locale,{month:'long',year:'numeric'}).format(month)),next);
  const grid=node('span','qw-calendar-grid'),today=dateString(new Date());
  for(const day of t('一 二 三 四 五 六 日','Mo Tu We Th Fr Sa Su').split(' '))grid.append(node('span','qw-weekday',day));
  for(let i=0;i<(month.getDay()+6)%7;i++)grid.append(node('span',''));
  for(let day=1;day<=new Date(year,index+1,0,12).getDate();day++){
   const date=dateString(new Date(year,index,day,12)),item=button('qw-calendar-day',String(day));
   item.setAttribute('aria-label',date);item.setAttribute('aria-pressed',String(date===source.value));
   if(date===today)item.setAttribute('aria-current','date');
   item.onclick=()=>selectValue(date);grid.append(item);
  }
  const toToday=button('qw-calendar-today',t('今天','Today'));toToday.onclick=()=>selectValue(today);
  panel.replaceChildren(header,grid,toToday);
  if(focus)(panel.querySelector('[aria-pressed=true]')||prev).focus({preventScroll:true});
 }
 function open(focus=false){
  closeChoice();sync();if(trigger.disabled)return;
  active=state;panel.hidden=false;trigger.setAttribute('aria-expanded','true');
  if(calendar){const when=new Date(source.value+'T12:00:00');const date=Number.isNaN(+when)?new Date():when;month=new Date(date.getFullYear(),date.getMonth(),1,12);drawCalendar(focus);}
  else drawOptions(focus);
 }
 trigger.onclick=e=>{if(active===state)closeChoice(true);else open(e.detail===0);};
 wrap.addEventListener('keydown',e=>{
  if(calendar||!['ArrowUp','ArrowDown','Home','End'].includes(e.key))return;
  e.preventDefault();
  if(active!==state){open(true);return;}
  const items=[...panel.querySelectorAll('button:not(:disabled)')];
  const focused=items.indexOf(document.activeElement);
  const i=e.key==='Home'?0:e.key==='End'?items.length-1:Math.max(0,Math.min(items.length-1,focused+(e.key==='ArrowDown'?1:-1)));
  items[i]?.focus();
 });
 wrap.addEventListener('focusout',e=>{if(active===state&&e.relatedTarget&&!wrap.contains(e.relatedTarget))closeChoice();});
 state.refresh=()=>{sync();if(active===state&&!calendar)drawOptions(document.activeElement?.getAttribute('role')==='option');};
 sync();
}
document.addEventListener('pointerdown',e=>{if(active&&!active.wrap.contains(e.target))closeChoice();},true);
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&closeChoice(true)){e.preventDefault();e.stopPropagation();}},true);
document.addEventListener('reset',e=>queueMicrotask(()=>e.target.querySelectorAll('[data-qw-source]').forEach(el=>controls.get(el)?.sync())));
let invalidFieldPending=false;
document.addEventListener('invalid',e=>{
 e.preventDefault();
 if(invalidFieldPending)return;
 invalidFieldPending=true;queueMicrotask(()=>{invalidFieldPending=false;});
 const field=e.target,validity=field.validity;
 const message=validity.valueMissing?t('请填写这一项。','Fill in this field.'):
  validity.rangeUnderflow?t('最小值为 ','Minimum: ')+field.min:
  validity.rangeOverflow?t('最大值为 ','Maximum: ')+field.max:
  validity.stepMismatch?t('请按允许的步长填写。','Enter a value in the allowed increments.'):
  t('请检查这一项的格式。','Check the field format.');
 field.setAttribute('aria-invalid','true');
 (controls.get(field)?.trigger||field).focus();
 notify(caption(field)+' · '+message,'error');
},true);
document.addEventListener('input',e=>{if(e.target.validity?.valid)e.target.removeAttribute('aria-invalid');});

let noticeTimer,toast;
function notify(message,kind='info'){
 toast??=document.getElementById('toast');
 const parent=topDialog()||document.body;if(toast.parentNode!==parent)parent.append(toast);
 toast.dataset.kind=kind;text(toast.querySelector('.qw-toast-text'),String(message));
 toast.classList.add('show');clearTimeout(noticeTimer);
 noticeTimer=setTimeout(()=>toast.classList.remove('show'),kind==='error'?6500:4200);
}
function topDialog(){
 return document.activeElement?.closest('dialog[open]')||[...document.querySelectorAll('dialog[open]')].at(-1);
}
function confirm({title,message,accept=t('确认','Confirm'),cancel=t('取消','Cancel'),danger=false}){
 const dialog=node('dialog','qw-confirm');
 const heading=node('h2','',title),copy=node('p','',message);
 heading.id='qw-confirm-'+(++serial);dialog.setAttribute('aria-labelledby',heading.id);
 copy.id=heading.id+'-copy';dialog.setAttribute('aria-describedby',copy.id);
 const actions=node('div','action-row'),back=button('button',cancel),go=button('button '+(danger?'danger':'orange'),accept);
 actions.append(back,go);dialog.append(heading,copy,actions);document.body.append(dialog);
 return new Promise(resolve=>{
  back.onclick=()=>dialog.close();
  go.onclick=()=>dialog.close('yes');
  dialog.addEventListener('close',()=>{dialog.remove();resolve(dialog.returnValue==='yes');},{once:true});
  dialog.showModal();back.focus({preventScroll:true});
 });
}
let leaving=false;
async function confirmExit(){
 if(leaving)return;
 leaving=true;
 try{
  if(await confirm({title:t('退出 OpenVBT？','Exit OpenVBT?'),message:t('正在进行的分析会在后台继续。','Analysis in progress will continue in the background.'),accept:t('退出','Exit'),cancel:t('继续使用','Stay')}))window.OpenVBTNative?.closeApp();
 }finally{leaving=false;}
}
function back(){
 if(closeChoice(true))return;
 const dialog=topDialog();
 if(dialog){
  if(dialog.dispatchEvent(new Event('cancel',{cancelable:true})))dialog.close();
  return;
 }
 const expanded=document.querySelector('.qw-video-expanded');if(expanded){expanded.querySelector('[data-qw-expand]').click();return;}
 if(location.hash!=='#home'){location.hash='home';return;}
 if(window.OpenVBTNative)confirmExit();
}
window.OpenVBTUI={notify,confirm,back};

function player(video){
 const stage=video.closest('.video-stage')||video;
 const host=video.closest('.player-panel,.plate-video-check');
 if(!host)return;
 const bar=node('div','qw-video-bar'),row=node('div','qw-video-actions');
 const play=button('button small orange'),mute=button('button small qw-video-mute'),expand=button('button small'),time=node('span','qw-video-time');
 const isReview=video.id==='review-video';
 const rate=isReview?document.getElementById('playback-rate'):null;
 const slow=rate?button('button small qw-video-slow','0.5×'):null;
 const stepPrev=isReview?button('button small qw-video-step','−1'):null;
 const stepNext=isReview?button('button small qw-video-step','+1'):null;
 if(stepPrev){stepPrev.dataset.step='-1';stepPrev.setAttribute('aria-label',t('后退一帧','Previous frame'));}
 if(stepNext){stepNext.dataset.step='1';stepNext.setAttribute('aria-label',t('前进一帧','Next frame'));}
 const seek=node('input','qw-video-seek');
 seek.type='range';seek.min=0;seek.max=1000;seek.value=0;seek.setAttribute('aria-label',t('视频进度','Video progress'));
 expand.dataset.qwExpand='';
 const clock=seconds=>{const s=Math.max(0,Math.floor(seconds)||0);return Math.floor(s/60)+':'+String(s%60).padStart(2,'0');};
 function sync(){
  const duration=Number.isFinite(video.duration)?video.duration:0;
  seek.disabled=!duration;play.disabled=Boolean(video.error);
  seek.value=duration?Math.round(video.currentTime/duration*1000):0;
  text(play,video.paused?t('播放','Play'):t('暂停','Pause'));
  text(time,clock(video.currentTime)+' / '+clock(duration));
  text(mute,video.muted?t('开启声音','Unmute'):t('静音','Mute'));
  mute.setAttribute('aria-pressed',String(video.muted));
  if(slow)slow.setAttribute('aria-pressed',String(video.playbackRate===.5));
 }
 function setExpanded(expanded){
  host.classList.toggle('qw-video-expanded',expanded);
  text(expand,expanded?t('退出放大','Exit expanded view'):t('放大','Expand'));
  expand.setAttribute('aria-pressed',String(expanded));
 }
 play.onclick=()=>{
  if(!video.paused){video.pause();return;}
  video.play().catch(e=>{if(e.name!=='AbortError'&&video.isConnected)notify(t('视频暂时无法播放。','The video could not start.'),'error');});
 };
 mute.onclick=()=>{video.muted=!video.muted;};
 if(slow){
  slow.setAttribute('aria-label',t('0.5 倍慢放','Half-speed playback'));
  slow.onclick=()=>{
   rate.value=video.playbackRate===.5?'1':'.5';
   rate.dispatchEvent(new Event('change',{bubbles:true}));
  };
 }
 seek.oninput=()=>{if(!seek.disabled)video.currentTime=Number(seek.value)/1000*video.duration;};
 expand.onclick=()=>setExpanded(!host.classList.contains('qw-video-expanded'));
 video.addEventListener('click',()=>{if(!video.controls&&!play.disabled)play.click();});
 for(const event of ['play','pause','ended','timeupdate','seeking','loadedmetadata','durationchange','volumechange','ratechange','error'])video.addEventListener(event,sync);
 row.append(play,time);
 if(stepPrev&&stepNext)row.append(stepPrev,stepNext);
 if(slow)row.append(slow);
 row.append(mute,expand);bar.append(seek,row);stage.after(bar);video.controls=false;
 sync();setExpanded(false);
}
function install(root){
 if(!(root instanceof Element))return;
 const selector='select:not([multiple]),#report-day[type=date],video[controls]';
 for(const el of [root,...root.querySelectorAll(selector)]){
  if(!el.matches(selector)||controls.has(el))continue;
  if(el instanceof HTMLVideoElement)player(el);
  else choice(el,el instanceof HTMLInputElement);
 }
}
function init(){
 install(document.body);
 new MutationObserver(records=>{
  const refresh=new Set();
  for(const entry of records){
   const target=entry.target instanceof Element?entry.target:entry.target.parentElement;
   const source=target?.closest('select');
   if(source)refresh.add(source);
   if(target?.matches('#report-day'))refresh.add(target);
   if(entry.type==='childList')entry.addedNodes.forEach(install);
  }
  if(active&&!active.wrap.isConnected)closeChoice();
  refresh.forEach(el=>controls.get(el)?.refresh());
 }).observe(document.body,{childList:true,subtree:true,characterData:true,attributes:true,attributeFilter:['disabled','selected','label','aria-label','value']});
 toast=document.getElementById('toast');
 toast.querySelector('.qw-toast-close').onclick=()=>toast.classList.remove('show');
 document.addEventListener('keydown',e=>{
  if(e.key!=='Escape'||e.defaultPrevented||topDialog())return;
  document.querySelector('.qw-video-expanded [data-qw-expand]')?.click();
 });
}
document.addEventListener('DOMContentLoaded',init,{once:true});
})();
