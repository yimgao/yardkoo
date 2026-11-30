(() => {
'use strict';
const root=document.getElementById('overview-app');
if(!root)return;
const zh=document.documentElement.lang==='zh';
const $=id=>document.getElementById(id), t=en=>en;
const slotLabel={opening:t('Opening'),midshift:t('Midshift'),closing:t('Closing')};
const kindLabel={early:t('Early'),late:t('Late'),full:t('Full day'),custom:t('Custom')};
const statusLabel={unassigned:t('Unassigned · needs manual assignment'),failed:t('Assignment failed'),submitted:t('Submitted · pending manager review'),returned:t('Returned · redo needed')};
const groupLabel={unassigned:t('Unassigned'),failed:t('Failed runs'),submitted:t('Pending reviews'),returned:t('Returned redos')};
const errors={invalid_range:t('The start date must be on or before the end date.'),range_too_long:t('Keep the range within 31 days.'),invalid_date:t('Choose valid dates.'),invalid_manager:t('Choose an active manager.'),invalid_item:t('This item no longer exists. Reload latest.'),invalid_actor:t('Choose a valid actor.'),invalid_action:t('Choose a valid action.'),invalid_page:t('Choose a valid page.'),forbidden:t('You do not have permission for this action.'),authentication_required:t('Your session expired. Sign in again.')};
let summary=null,audit=null,auditPage=1,busy=false,auditBusy=false;
const pageParams=new URLSearchParams(location.search);
const paramFrom=/^\d{4}-\d{2}-\d{2}$/.test(pageParams.get('from')||'')?pageParams.get('from'):null;
const paramTo=/^\d{4}-\d{2}-\d{2}$/.test(pageParams.get('to')||'')?pageParams.get('to'):null;
const paramAction=/^[a-z0-9_]{1,32}$/.test(pageParams.get('action')||'')?pageParams.get('action'):null;
const csrf=()=>document.cookie.split('; ').find(r=>r.startsWith('csrftoken='))?.split('=')[1]||'';
async function api(path,payload){const r=await fetch(path,{method:payload?'POST':'GET',headers:payload?{'Content-Type':'application/json','X-CSRFToken':csrf()}:{},body:payload?JSON.stringify(payload):undefined,signal:AbortSignal.timeout(15000)});let d;try{d=await r.json();}catch{throw new Error('network');}if(!r.ok)throw new Error(d.error||'network');return d;}
function el(tag,cls,text){const e=document.createElement(tag);if(cls)e.className=cls;if(text!==undefined)e.textContent=text;return e;}
function note(text,error=false){const n=$('notice');n.hidden=false;n.textContent=text;n.classList.toggle('error',error);n.setAttribute('role',error?'alert':'status');}
function errorText(e){return errors[e.message]||t('The server could not confirm this operation. Reload and retry.');}
function when(iso){return new Date(iso).toLocaleString('en-US',{dateStyle:'medium',timeStyle:'short'});}
function hoursText(minutes){const h=Math.floor(minutes/60),m=minutes%60;return `${h}h ${m}m`;}
function lock(value){['from','to','apply','reset'].forEach(id=>$(id).disabled=value);}
async function loadSummary(from,to){
 if(busy)return;busy=true;lock(true);
 try{
  const query=from&&to?`?from=${from}&to=${to}`:'';
  summary=await api('/api/overview/summary'+query);
  $('from').value=summary.from;$('to').value=summary.to;
  renderSummary();
 }catch(e){note(errorText(e),true);}
 finally{busy=false;lock(false);}
}
function renderSummary(){
 const groups=summary.todo;
 const total=['unassigned','failed','submitted','returned'].reduce((n,k)=>n+groups[k].total,0);
 $('status').textContent=t(`${total} to review`);
 $('range-note').textContent=t(`Range ${summary.from} to ${summary.to} (inclusive) · ${summary.range_days} days · store time ${summary.time_zone}`);
 renderTodo();renderHours();renderOperations();
}
function todoItem(item){
 const card=el('article','todo-item');
 const main=el('div','todo-main');
 main.append(el('span','status-pill '+(item.status==='returned'?'returned':item.status==='unassigned'?'unassigned':''),
                statusLabel[item.status]||item.status));
 const label=item.slot?`${item.date} · ${item.section} · ${slotLabel[item.slot]} · ${item.title}${item.employee_name?' · '+item.employee_name:''}`:item.label;
 main.append(el('div','todo-label',label));
 const open=el('a','todo-link',t('Open record'));open.href=item.link;open.textContent=t('Open record');
 main.append(open);
 card.append(main);
 const row=el('div','remind-row');
 if(summary.managers.length){
  const select=el('select');
  summary.managers.forEach(m=>{const o=el('option','',m.name);o.value=m.id;select.append(o);});
  select.setAttribute('aria-label',t('Manager to remind'));
  const btn=el('button','primary',t('Remind manager'));btn.type='button';
  btn.onclick=async()=>{
   if(busy)return;busy=true;btn.disabled=true;
   try{
    const payload={manager_id:Number(select.value),item_type:item.type,
                   item_id:item.type==='assignment'?item.id:item.date};
    const r=await api('/api/overview/remind',payload);
    if(r.result==='sent'){item.reminded.push({manager:r.manager.id,name:r.manager.name,read:false});
     note(t(`Reminder sent to ${r.manager.name}.`));}
    else note(t(`${r.manager.name} was already reminded; no duplicate created.`));
    renderTodo();
   }catch(e){note(errorText(e),true);}
   finally{busy=false;btn.disabled=false;}
  };
  row.append(select,btn);
 }else row.append(el('p','muted',t('No active managers to remind.')));
 if(item.reminded.length)
  row.append(el('span','muted',t('Reminded: ')+item.reminded.map(r=>r.name).join(', ')));
 card.append(row);
 return card;
}
function renderTodo(){
 const box=$('todo');box.replaceChildren();box.setAttribute('aria-busy','false');
 const groups=summary.todo;
 const total=['unassigned','failed','submitted','returned'].reduce((n,k)=>n+groups[k].total,0);
 if(!total){box.append(el('div','empty-card',t('Nothing needs attention in this range.')));return;}
 for(const key of ['unassigned','failed','submitted','returned']){
  const group=groups[key];
  const section=el('section','todo-group');
  section.id='todo-'+key;
  section.append(el('h3','',`${groupLabel[key]} · ${group.total}`));
  if(!group.total)section.append(el('p','muted',t('None in this range.')));
  group.items.forEach(item=>section.append(todoItem(item)));
  if(group.total>group.items.length)
   section.append(el('p','muted',t(`Showing first ${group.items.length} of ${group.total}.`)));
  box.append(section);
 }
}
function renderHours(){
 const box=$('hours');box.replaceChildren();box.setAttribute('aria-busy','false');
 const data=summary.hours;
 if(!data.employees.length){box.append(el('div','empty-card',t('No employees yet.')));return;}
 data.employees.forEach(person=>{
  const row=el('article','hours-row');
  const head=el('div','hours-head');
  head.append(el('strong','',person.name+(person.active?'':t(' · inactive'))));
  head.append(el('span','status-pill',hoursText(person.minutes)));
  row.append(head);
  if(person.shifts.length){
   const details=el('details','hours-details');
   details.append(el('summary','',t(`Show ${person.shifts.length} shifts`)));
   const list=el('div','hours-shifts');
   person.shifts.forEach(s=>list.append(el('div','hours-shift',
    `${s.date} · ${s.start}–${s.end} · ${kindLabel[s.kind]||s.kind} · ${hoursText(s.minutes)}`)));
   details.append(list);row.append(details);
  }else row.append(el('p','muted',t('No published shifts in range.')));
  box.append(row);
 });
 box.append(el('p','muted',t(`Total ${hoursText(data.total_minutes)} across all employees.`)));
}
function renderOperations(){
 const box=$('operations');box.replaceChildren();box.setAttribute('aria-busy','false');
 const ops=summary.operations;
 if(!ops){box.append(el('p','muted',t('Summary unavailable.')));return;}
 box.append(el('div','ops-range',t(`Statistics window ${ops.from} to ${ops.to} (inclusive) · ${ops.range_days} days · store time ${ops.time_zone} · source: system summary`)));
 if(ops.empty)box.append(el('div','empty-card',t('Nothing to summarize in this range: no pending items, published shifts or recorded operations.')));
 const list=el('ul','ops-list');
 ops.entries.forEach(entry=>{
  const row=el('li','ops-line');
  if(entry.type==='todo'){
   const link=el('a','todo-link',t('Open'));link.href=entry.link;
   row.append(el('span','',`${groupLabel[entry.key]} · ${entry.count}`),link);
  }else if(entry.type==='hours'){
   const link=el('a','todo-link',t('Open'));link.href='#hours';
   row.append(el('span','',t(`Published scheduled hours total ${hoursText(entry.total_minutes)} (${entry.employees} employees · ${entry.shifts} shifts · drafts excluded)`)),link);
  }else{
   const link=el('a','todo-link',t('Open'));link.href='#audit-list';
   const detail=el('span','ops-audit');
   detail.append(el('span','',t(`Recorded operations ${entry.total}`)));
   const actions={publish:t('Publish'),sidework_submit:t('Employee submissions'),
                  sidework_review:t('Reviews'),reminder_send:t('Reminders')};
   for(const [action,count] of Object.entries(entry.counts)){
    const a=el('a','ops-action-link',`${actions[action]||action} ${count}`);
    a.href=`/overview/?from=${summary.from}&to=${summary.to}&action=${action}#audit-list`;
    detail.append(a);
   }
   row.append(detail,link);
  }
  list.append(row);
 });
 box.append(list);
}
function recordLink(object){
 if(/^\d{4}-\d{2}-\d{2}$/.test(object))return '/?week='+object;
 if(object.startsWith('day:'))return '/sidework/?date='+object.slice(4);
 if(object.startsWith('assignment:'))return '/reviews/?assignment='+object.slice(11);
 return null;
}
function pagerState(){
 if(!audit)return;
 $('audit-prev').disabled=audit.page<=1;
 $('audit-next').disabled=audit.page>=audit.pages;
}
function renderAudit(pendingAction){
 const box=$('audit-list');box.replaceChildren();box.setAttribute('aria-busy','false');
 if(audit.filters){
  const actor=$('audit-actor'),action=$('audit-action');
  const currentActor=actor.value,currentAction=action.value;
  actor.replaceChildren();
  const anyActor=el('option','',t('All actors'));anyActor.value='';actor.append(anyActor);
  audit.filters.actors.forEach(a=>{const o=el('option','',
   a.name+(a.active?'':t(' · inactive'))+` (${a.role})`);o.value=a.id;actor.append(o);});
  if(currentActor)actor.value=currentActor;
  action.replaceChildren();
  const anyAction=el('option','',t('All actions'));anyAction.value='';action.append(anyAction);
  audit.filters.actions.forEach(item=>{const o=el('option','',item.label);o.value=item.value;action.append(o);});
  if(currentAction)action.value=currentAction;
  if(pendingAction&&[...action.options].some(o=>o.value===pendingAction))action.value=pendingAction;
 }
 renderPeople();
 $('audit-page').textContent=t(`Page ${audit.page} of ${audit.pages} · ${audit.total} entries`);
 pagerState();
 if(!audit.entries.length){box.append(el('div','empty-card',t('No records match these filters.')));return;}
 audit.entries.forEach(entry=>{
  const row=el('article','audit-row');
  const who=entry.actor_id?`${entry.actor} (${entry.role})`:t('System');
  row.append(el('div','audit-when',when(entry.at)));
  row.append(el('div','audit-main',`${who} ${entry.summary}`));
  const link=recordLink(entry.object);
  if(link){const open=el('a','todo-link',t('Open record'));open.href=link;row.append(open);}
  const details=el('details','audit-details');
  details.append(el('summary','',t('Recorded details')));
  const pre=el('pre');pre.textContent=JSON.stringify(entry.details,null,1);
  details.append(pre);row.append(details);
  box.append(row);
 });
}
function renderPeople(){
 const box=$('audit-people');if(!box)return;box.replaceChildren();
 (audit.people||[]).forEach(p=>{
  const b=el('button','people-card');b.type='button';
  b.append(el('strong','',p.name),el('span','muted',`${p.role} · ${p.count} ${p.count===1?t('action'):t('actions')} · ${t('last')} ${when(p.last)}`));
  b.onclick=()=>{$('audit-actor').value=String(p.id);loadAudit(1);};
  box.append(b);
 });
}
async function loadAudit(page,action){
 if(auditBusy)return;auditBusy=true;
 ['audit-apply','audit-prev','audit-next'].forEach(id=>$(id).disabled=true);
 try{
  const chosen=action||$('audit-action').value;
  const params=new URLSearchParams({from:$('from').value,to:$('to').value});
  if($('audit-actor').value)params.set('actor',$('audit-actor').value);
  if(chosen)params.set('action',chosen);
  if(page>1)params.set('page',String(page));
  audit=await api('/api/overview/audit?'+params.toString());
  auditPage=audit.page;
  renderAudit(action);
 }catch(e){note(errorText(e),true);}
 finally{auditBusy=false;['audit-apply','audit-prev','audit-next'].forEach(id=>$(id).disabled=false);pagerState();}
}
$('apply').onclick=async()=>{
 const from=$('from').value,to=$('to').value;
 if(!from||!to){note(t('Choose both dates.'),true);return;}
 await loadSummary(from,to);await loadAudit(1);
};
$('reset').onclick=async()=>{await loadSummary();await loadAudit(1);};
$('audit-apply').onclick=()=>loadAudit(1);
$('audit-prev').onclick=()=>loadAudit(Math.max(1,auditPage-1));
$('audit-next').onclick=()=>loadAudit(auditPage+1);
loadSummary(paramFrom,paramTo).then(()=>loadAudit(1,paramAction));
})();
