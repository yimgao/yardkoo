(() => {
'use strict';
const $=id=>document.getElementById(id), app=$('app'), manager=app.dataset.manager==='true', zh=document.documentElement.lang==='zh', t=en=>en;
if(manager)return; // The manager-side context lives in the schedule grid (app.js).
const panel=$('availability-panel'), empty=t('Not provided');
const typeLabels={early:t('Morning'),late:t('Night'),full:t('Double'),custom:t('Custom')};
const errors={invalid_time:t('Enter both times, with the end after the start on the same day.'),invalid_date:t('Choose a date in next week.'),invalid_rows:t('Use at most one interval per date.'),multiple_segments_pending:t('Multiple daily intervals are not supported yet.'),ambiguous_time:t('Choose times outside the daylight-saving clock change.'),stale_version:t('This availability changed elsewhere. Input retained. Reload to resolve; this discards local changes.'),availability_locked:t('This week is already submitted and locked. Ask a manager to reset it if something changes.'),forbidden:t('You cannot access this availability.'),authentication_required:t('Sign in again. Keep this tab to retain your input.'),next_week_only:t('The week has changed. Reload for the new next week.')};
let data=null, types=[], dirty=false, busy=false, serial=0;
const days=()=>Array.from({length:7},(_,n)=>plus(data.week,n));
function el(tag,cls,text){const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined)n.textContent=text;return n;}
function plus(s,n){const d=new Date(s+'T12:00:00Z');d.setUTCDate(d.getUTCDate()+n);return d.toISOString().slice(0,10);}
function weekday(s){return new Date(s+'T12:00:00Z').toLocaleDateString('en-US',{weekday:'short',timeZone:'UTC'});}
function dateLabel(s){return new Date(s+'T12:00:00Z').toLocaleDateString('en-US',{month:'numeric',day:'numeric',timeZone:'UTC'});}
function note(text,error=false){const n=$('availability-notice');n.hidden=!text;if(!text)return;n.textContent=text;n.classList.toggle('error',error);n.setAttribute('role',error?'alert':'status');}
function status(text){$('availability-status').textContent=text||'';}
async function api(path,payload){const token=document.cookie.split('; ').find(r=>r.startsWith('csrftoken='))?.split('=')[1];const r=await fetch(path,{method:payload?'POST':'GET',headers:payload?{'Content-Type':'application/json','X-CSRFToken':token}:{},body:payload?JSON.stringify(payload):undefined,signal:AbortSignal.timeout(15000)});const d=await r.json();if(!r.ok)throw new Error(d.error);return d;}
function failure(e){return errors[e.message]||t('The server could not confirm this operation. Input retained; retry or reload to check the saved data.');}
// Friday and Saturday use the shift type's fri_sat times when set.
const weekendDay=s=>[5,6].includes(new Date(s+'T12:00:00Z').getUTCDay());
function timesFor(kind,day){const cfg=types.find(x=>x.kind===kind);if(!cfg||!cfg.start)return null;if(cfg.fri_sat&&weekendDay(day))return{start:cfg.fri_sat.start,end:cfg.fri_sat.end};return{start:cfg.start,end:cfg.end};}
function kindAt(day,start,end){return ['early','late','full'].find(k=>{const t=timesFor(k,day);return t&&t.start===start&&t.end===end;});}
function stateOf(day){
 const row=data?.rows.find(r=>r.date===day);
 if(!row)return{type:null,start:'',end:''};
 const match=kindAt(day,row.start,row.end);
 return{type:match||'custom',start:row.start,end:row.end};
}
function lock(value){busy=value;const freeze=!!(data&&data.locked);panel.querySelectorAll('input,button').forEach(n=>{n.disabled=value||(freeze&&n.id!=='availability-reload');});$('availability-save').disabled=value||!data||freeze;}
function summaryText(st){return st.start?`${typeLabels[st.type]||''} ${st.start} – ${st.end}`:empty;}
function markDirty(){dirty=true;$('availability-save').disabled=false;status(t('Unsaved changes'));}
let selectedDay=null;
const customOpen=new Set();
const dayNumber=s=>new Date(s+'T12:00:00Z').getUTCDate();
const tileLabel=day=>`${weekday(day)} ${dateLabel(day)} · ${summaryText(stateOf(day))}`;
function setRow(day,start,end){data.rows=data.rows.filter(r=>r.date!==day);if(start&&end)data.rows.push({date:day,start,end});}
function field(label,input){const f=el('label','avail-field');f.append(el('span','',label),input);return f;}
function render(){
 const locked=!!data.locked;
 $('availability-range').textContent=`${data.week} – ${plus(data.week,6)}`+(locked?t(' · submitted'):'');
 status(locked?t('Submitted. Ask a manager to reset it if something changes.'):dirty?t('Unsaved changes'):'');
 const all=days();
 if(!all.includes(selectedDay))selectedDay=all[0];
 const week=$('availability-days');week.replaceChildren();
 all.forEach(day=>{
  const st=stateOf(day);
  const tile=el('button','avail-day-tile');
  tile.type='button';tile.dataset.day=day;
  tile.classList.toggle('selected',day===selectedDay);
  tile.classList.toggle('has-time',!!st.start);
  tile.setAttribute('aria-pressed',String(day===selectedDay));
  tile.setAttribute('aria-label',tileLabel(day));
  tile.append(el('span','avail-dow',weekday(day)),el('span','avail-dom',String(dayNumber(day))),el('span','avail-tile-time',st.start?`${st.start}–${st.end}`:''));
  tile.onclick=()=>{selectedDay=day;render();$('availability-editor').querySelector('button')?.focus();};
  week.append(tile);
 });
 renderEditor(selectedDay,all.indexOf(selectedDay));
 // One submission per week: after saving the week is read-only until a manager resets it.
 if(locked)panel.querySelectorAll('#availability-form button, #availability-form input').forEach(n=>{if(n.id!=='availability-reload')n.disabled=true;});
}
function refreshDay(day){
 const st=stateOf(day);
 const times=$('availability-editor').querySelector('.avail-times');
 if(times)times.textContent=summaryText(st);
 const tile=document.querySelector(`.avail-day-tile[data-day="${day}"]`);
 if(tile){
  tile.classList.toggle('has-time',!!st.start);
  tile.querySelector('.avail-tile-time').textContent=st.start?`${st.start}–${st.end}`:'';
  tile.setAttribute('aria-label',tileLabel(day));
 }
}
function renderEditor(day,index){
 const host=$('availability-editor');host.replaceChildren();
 const st=stateOf(day), showCustom=customOpen.has(day)||(st.type==='custom'&&!!st.start);
 const head=el('div','avail-editor-head');
 head.append(el('strong','',`${weekday(day)} ${dateLabel(day)}`),el('span','avail-times',summaryText(st)));
 const chips=el('div','avail-chips');
 for(const kind of ['early','late','full']){
  const tt=timesFor(kind,day);
  const b=el('button','avail-chip'+(st.type===kind&&st.start?' selected':''),typeLabels[kind]+(tt?` ${tt.start}–${tt.end}`:''));
  b.type='button';
  if(!tt){b.disabled=true;b.title=t('Not configured yet. Use Custom.');}
  else b.onclick=()=>{customOpen.delete(day);setRow(day,tt.start,tt.end);markDirty();render();};
  chips.append(b);
 }
 const custom=el('button','avail-chip'+(showCustom?' selected':''),typeLabels.custom);custom.type='button';custom.setAttribute('aria-expanded',String(showCustom));
 custom.onclick=()=>{if(customOpen.has(day))customOpen.delete(day);else customOpen.add(day);render();if(customOpen.has(day))$(`availability-start-${index}`)?.focus();};
 const clear=el('button','avail-chip avail-clear',t('Clear'));clear.type='button';
 clear.onclick=()=>{customOpen.delete(day);setRow(day);markDirty();render();};
 chips.append(custom,clear);
 host.append(head,chips);
 if(showCustom){
  const start=el('input');start.type='time';start.id=`availability-start-${index}`;start.value=st.start;
  const end=el('input');end.type='time';end.id=`availability-end-${index}`;end.value=st.end;
  const sync=()=>{
   if(!start.value&&!end.value){setRow(day);markDirty();refreshDay(day);return;}
   if(!start.value||!end.value||end.value<=start.value){note(errors.invalid_time,true);return;}
   setRow(day,start.value,end.value);markDirty();note('');refreshDay(day);
  };
  start.addEventListener('change',sync);end.addEventListener('change',sync);
  const box=el('div','avail-custom');
  box.append(field(t('Start'),start),field(t('End'),end));
  host.append(box);
 }
}
async function load(){if(busy)return;if(dirty&&!window.confirm(t('Discard local availability changes and reload?')))return;lock(true);try{data=await api('/api/availability');dirty=false;render();}catch(e){note(failure(e),true);}finally{lock(false);}}
$('availability-reload').onclick=load;
$('availability-form').onsubmit=async e=>{
 e.preventDefault();if(busy||!data)return;
 if(data.locked){note(errors.availability_locked,true);return;}
 // The open day's inputs are the source of truth while the editor shows them.
 const byDay=new Map(data.rows.map(r=>[r.date,{start:r.start,end:r.end}]));
 const inputs=$('availability-editor').querySelectorAll('input[type="time"]');
 if(inputs.length){
  const [s,en]=inputs;
  if(s.value||en.value)byDay.set(selectedDay,{start:s.value,end:en.value});else byDay.delete(selectedDay);
 }
 const rows=[...byDay].filter(([,v])=>v.start||v.end).sort(([x],[y])=>x<y?-1:1).map(([date,v])=>({date,start:v.start,end:v.end}));
 lock(true);
 try{
  data=await api('/api/availability',{week:data.week,version:data.version,rows});
  dirty=false;render();
  note(t('Availability saved.'));
  setTimeout(()=>{if(!$('availability-notice').classList.contains('error'))note('');},4000);
 }catch(e){note(t('Save failed. ')+failure(e),true);}
 finally{lock(false);}
};
window.addEventListener('beforeunload',e=>{if(dirty){e.preventDefault();e.returnValue='';}});
(async()=>{try{const cfg=await api('/api/shift-types');types=cfg.types;}catch(e){types=[];}load();})();
})();
