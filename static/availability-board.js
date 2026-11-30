(() => {
'use strict';
// Standalone everyone-week availability page for managers and owners.
const $=id=>document.getElementById(id), app=$('app'), t=en=>en;
if(!app||app.dataset.weekCalendar!=='true')return;
let week=app.dataset.week, board=null, busy=false;
const csrf=()=>document.cookie.split('; ').find(r=>r.startsWith('csrftoken='))?.split('=')[1]||'';
async function api(path){const r=await fetch(path,{headers:{},signal:AbortSignal.timeout(15000)});let d;try{d=await r.json();}catch{throw new Error('network');}if(!r.ok)throw new Error(d.error||'network');return d;}
function el(tag,cls,text){const e=document.createElement(tag);if(cls)e.className=cls;if(text!==undefined)e.textContent=text;return e;}
function note(text,error=false){const n=$('notice');n.hidden=!text;n.textContent=text||'';n.classList.toggle('error',error);n.setAttribute('role',error?'alert':'status');}
function errorText(e){return t('The server could not confirm this. Retry or reload the page.');}
async function post(path,payload){const r=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json','X-CSRFToken':csrf()},body:JSON.stringify(payload),signal:AbortSignal.timeout(15000)});let d;try{d=await r.json();}catch{throw new Error('network');}if(!r.ok)throw new Error(d.error||'network');return d;}
function date(s){return new Date(s+'T12:00:00Z');}
function plus(s,n){const d=date(s);d.setUTCDate(d.getUTCDate()+n);return d.toISOString().slice(0,10);}
function fmt(s,o={month:'short',day:'numeric'}){return date(s).toLocaleDateString('en-US',{...o,timeZone:'UTC'});}
function range(){return fmt(week,{year:'numeric',month:'short',day:'numeric'})+' – '+fmt(plus(week,6),{month:'short',day:'numeric'});}
function name(id){const p=board&&board.employees.find(x=>x.id===id);return p?p.name:t(`Employee ${id}`);}
function lock(v){busy=v;['previous','next','week','reload'].forEach(id=>{const n=$(id);if(n)n.disabled=v;});}
let queuedWeek=null;
async function load(){
 // A week change racing an in-flight load is queued, never silently dropped.
 if(busy){queuedWeek=week;return;}
 lock(true);$('availability-board').setAttribute('aria-busy','true');
 try{
  board=await api(`/api/availability/board?week=${week}`);
  render();
  const filled=board.employees.filter(e=>e.rows.length).length;
  $('status').textContent=t(`${filled} of ${board.employees.length} provided`);
 }catch(e){note(errorText(e),true);}
 finally{
  lock(false);$('availability-board').setAttribute('aria-busy','false');
  if(queuedWeek){const next=queuedWeek;queuedWeek=null;load();}
 }
}
function render(){
 $('range').textContent=range();$('week').value=week;
 const box=$('availability-board');box.replaceChildren();
 if(!board.employees.length){box.append(el('div','day-empty',t('No employees yet.')));return;}
 const table=el('table','board-table');
 table.append(el('caption','sr-only',t(`Everyone's availability for the week of ${fmt(week)}`)));
 const head=el('thead'),htr=el('tr');htr.append(el('th','head-corner',t('Team member')));
 for(let n=0;n<7;n++){const d=plus(week,n),th=el('th','',fmt(d,{weekday:'short'}));th.scope='col';th.append(el('span','',fmt(d,{month:'numeric',day:'numeric'})));htr.append(th);}
 head.append(htr);table.append(head);
 const body=el('tbody');
 board.employees.forEach(e=>{
  const tr=el('tr'),th=el('th');th.scope='row';
  const btn=el('button','emp-name',e.name);btn.type='button';
  btn.setAttribute('aria-label',t(`Show availability for ${e.name}`));
  btn.onclick=()=>openEmployeeWeek(e.id);
  th.append(btn);
  const tools=el('div','board-tools');
  tools.append(el('span','lock-pill '+(e.locked?'locked':'open'),e.locked?t('Locked'):t('Open')));
  if(e.locked){
   const reset=el('button','small-btn',t('Reset'));reset.type='button';
   reset.onclick=async()=>{
    if(busy)return;
    if(!window.confirm(t(`Unlock ${e.name}'s week so they can edit and resubmit?`)))return;
    lock(true);
    try{await post('/api/availability/reset',{employee:e.id,week:week});note(t(`Unlocked for ${e.name}. They can edit and resubmit.`));}
    catch(err){note(errorText(err),true);}
    finally{lock(false);load();}
   };
   tools.append(reset);
  }
  th.append(tools);tr.append(th);
  for(let n=0;n<7;n++){
   const day=plus(week,n),row=e.rows.find(r=>r.date===day),td=el('td');
   if(row){td.className='board-free';td.textContent=`${row.start} – ${row.end}`;}
   else{td.className='board-none';td.textContent=t('Cannot work');}
   tr.append(td);
  }
  body.append(tr);
 });
 table.append(body);box.append(table);
}
async function openEmployeeWeek(id){
 if(busy)return;
 const person=board&&board.employees.find(e=>e.id===id);
 let rows=person?person.rows:null;
 if(rows===null){try{rows=(await api(`/api/availability?week=${week}&employee=${id}`)).rows||[];}catch(e){note(errorText(e),true);return;}}
 const body=$('employee-week-body');body.replaceChildren();
 for(let n=0;n<7;n++){
  const day=plus(week,n),row=rows.find(r=>r.date===day),line=el('div','week-day');
  line.append(el('span','',fmt(day,{weekday:'short',month:'short',day:'numeric'})),
             row?el('strong','board-free',`${row.start} – ${row.end}`):el('strong','board-none',t('Cannot work')));
  body.append(line);
 }
 $('employee-week-title').textContent=`${name(id)} · ${range()}`;
 $('employee-week').showModal();
}
$('employee-week-close').onclick=()=>$('employee-week').close();
function move(target){week=target;load();}
$('previous').onclick=()=>move(plus(week,-7));
$('next').onclick=()=>move(plus(week,7));
$('reload').onclick=()=>load();
$('week').onchange=()=>{
 if(!$('week').value){$('week').value=week;return;}
 const d=date($('week').value),start=Number(app.dataset.weekStart||0);
 d.setUTCDate(d.getUTCDate()-((d.getUTCDay()+6)%7-start+7)%7);
 move(d.toISOString().slice(0,10));
};
load();
})();
