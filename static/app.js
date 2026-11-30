(() => {
'use strict';
const app=document.getElementById('app'), manager=app.dataset.manager==='true', locale='en-US';
const $=id=>document.getElementById(id), t=en=>en;
const labels={early:t('Early'),late:t('Late'),full:t('Full day'),custom:t('Custom')};
const errors={
 authentication_required:t('Your session expired. Sign in again; keep this tab to retain your unsaved work.'),
 forbidden:t('You do not have permission for this action.'),
 invalid_week:t('Choose a valid date.'),
 invalid_date:t('Every shift must be inside this week.'),
 invalid_time:t('Use valid times with the end after the start on the same day.'),
 invalid_employee:t('An employee is no longer available. Reload latest and select an active employee.'),
 invalid_kind:t('Choose a valid shift type.'),
 invalid_name:t('Enter a name of up to 80 characters.'),
 duplicate_name:t('A template with this name already exists.'),
 empty_week:t('Save the source week with at least one shift first.'),
 invalid_rows:t('The draft is invalid or exceeds 500 shifts.'),
 stale_version:t('This draft changed in another session. Reload latest to resolve the conflict; this discards local changes.'),
 published_locked:t('This week is published and locked.'),
 empty_draft:t('Add and save at least one shift before publishing.'),
 multiple_segments_pending:t('That day already has a shift for this employee.'),
 ambiguous_time:t('This time falls in a daylight-saving clock change. Choose an unambiguous time.'),
 confirmation_required:t('Explicit confirmation is required.'),
 invalid_id:t('This template no longer exists. Reload latest.'),
 network:t('The server could not confirm the operation. Your input is retained. Retry; publishing the same version is safe.')
};
let week=(()=>{const p=new URLSearchParams(location.search).get('week');return /^\d{4}-\d{2}-\d{2}$/.test(p||'')?p:app.dataset.week})(), state=null, employees=[], rows=[], dirty=false, busy=false, reviewVersion=null;
let types=[], shiftTemplates=[], weekTemplates=[], availCache={}, pending=null, menuOpen=null, dragging=null;
const date=s=>new Date(s+'T12:00:00Z');
const iso=d=>d.toISOString().slice(0,10);
function plus(s,n){const d=date(s);d.setUTCDate(d.getUTCDate()+n);return iso(d);}
function fmt(s, options={month:'short',day:'numeric',weekday:'short'}){return date(s).toLocaleDateString(locale,{...options,timeZone:'UTC'});}
function range(){return fmt(week,{year:'numeric',month:'short',day:'numeric'})+' – '+fmt(plus(week,6),{month:'short',day:'numeric'});}
function el(tag,cls,text){const e=document.createElement(tag);if(cls)e.className=cls;if(text!==undefined)e.textContent=text;return e;}
function name(id){const u=employees.find(e=>e.id===id);return u?`${u.first_name} ${u.last_name}`:t('Unavailable employee');}
function csrf(){return document.cookie.split('; ').find(r=>r.startsWith('csrftoken='))?.split('=')[1]||'';}
async function api(path,payload){
 try{const r=await fetch(path,{method:payload?'POST':'GET',headers:payload?{'Content-Type':'application/json','X-CSRFToken':csrf()}:{},body:payload?JSON.stringify(payload):undefined,signal:AbortSignal.timeout(15000)});let data;try{data=await r.json();}catch{throw new Error('network');}if(!r.ok)throw new Error(data.error||'network');return data;}catch(e){if(!errors[e.message])throw new Error('network');throw e;}
}
function notify(text,error=false){$('notice').textContent=text;$('notice').classList.toggle('error',error);$('notice').setAttribute('role',error?'alert':'status');$('notice').hidden=false;}
function errorText(e){return errors[e.message]||errors.network;}
function hint(text){const h=$('grid-hint');if(!h)return;if(!text){h.hidden=true;return;}h.hidden=false;h.textContent=text;}
function typeFor(kind){return types.find(x=>x.kind===kind);}
// Friday and Saturday use the shift type's fri_sat times when set.
const weekendDay=s=>[5,6].includes(new Date(s+'T12:00:00Z').getUTCDay());
function timesFor(kind,day){const cfg=typeFor(kind);if(!cfg||!cfg.start)return null;if(cfg.fri_sat&&weekendDay(day))return{start:cfg.fri_sat.start,end:cfg.fri_sat.end};return{start:cfg.start,end:cfg.end};}
function closeMenu(){const m=$('cell-menu');if(m)m.hidden=true;menuOpen=null;}
function lock(value){busy=value;['previous','next','week','reload','save','check','publish'].forEach(id=>{if($(id))$(id).disabled=value;});if(manager){$('save').disabled=value||!state||state.status==='published';$('check').disabled=value||!state||dirty||state.status!=='draft';}}
// ---------------------------------------------------------------- availability context
async function ensureAvail(emp){
 if(availCache[emp])return availCache[emp];
 const data=await api(`/api/availability?week=${week}&employee=${emp}`);
 availCache[emp]=data.rows||[];
 return availCache[emp];
}
function availText(rows,day,shift){
 const row=rows.find(r=>r.date===day);
 if(!row)return t('Cannot work (no availability set)');
 if(!shift)return t(`Provided ${row.start} – ${row.end}`);
 const inside=row.start<=shift.start&&shift.end<=row.end;
 return inside?t(`Provided ${row.start} – ${row.end} · matches this shift`)
             :t(`Provided ${row.start} – ${row.end} · outside provided times`);
}
async function showContext(emp,day,shift){
 try{
  const rows=await ensureAvail(emp);
  const text=availText(rows,day,shift);
  if($('availability-reference'))$('availability-reference').textContent=`${name(emp)} · ${fmt(day)} · ${text}`;
 }catch(e){if($('availability-reference'))$('availability-reference').textContent=errorText(e);}
}
// ---------------------------------------------------------------- menus
function openMenu(anchor,build){
 const menu=$('cell-menu');menu.replaceChildren();build(menu);
 menu.hidden=false;menuOpen=true;
 const r=anchor.getBoundingClientRect(), w=menu.offsetWidth||240, h=menu.offsetHeight||200;
 let left=Math.min(Math.max(8,r.left),window.innerWidth-w-8);
 let top=r.bottom+6; if(top+h>window.innerHeight-8) top=Math.max(8,r.top-h-6);
 menu.style.left=left+'px';menu.style.top=top+'px';
 menu.querySelector('button,input,a')?.focus();
}
function menuHead(menu,emp,day,extra){
 const head=el('div','cell-menu-head');
 head.append(el('strong','',`${name(emp)} · ${fmt(day)}`));
 if(extra!==undefined)head.append(el('span','',extra));
 menu.append(head);
}
function menuClose(menu,label){
 const b=el('button','cell-close',label||t('Close'));b.type='button';b.onclick=closeMenu;menu.append(b);
}
function addRowFrom(emp,day,kind,start,end){
 if(rows.some(r=>r.employee===emp&&r.date===day)){notify(errors.multiple_segments_pending,true);return false;}
 if(['early','late','full'].includes(kind)){const tt=timesFor(kind,day);if(tt){start=tt.start;end=tt.end;}}
 rows.push({employee:emp,date:day,kind,start,end});dirty=true;render();
 hint(t(`Added ${labels[kind]||kind} ${start} – ${end} for ${name(emp)} on ${fmt(day)}. Unsaved.`));
 return true;
}
function buildCellMenu(menu,emp,day){
 showContext(emp,day);
 menuHead(menu,emp,day,t('Empty cell'));
 const row=el('div','cell-menu-row');
 for(const kind of ['early','late','full']){
  const cfg=typeFor(kind), tt=timesFor(kind,day), b=el('button','',`${labels[kind]}${tt?` ${tt.start}–${tt.end}`:''}`);
  if(!cfg){b.disabled=true;b.title=t('Shift-type times are not configured. Custom still works, or ask a manager to set times.');}
  else b.onclick=()=>{closeMenu();addRowFrom(emp,day,kind,tt.start,tt.end);};
  row.append(b);
 }
 menu.append(row);
 const custom=el('button','',t('Custom times…'));custom.type='button';custom.onclick=()=>{menu.replaceChildren();buildCustomMenu(menu,emp,day);};menu.append(custom);
 if(shiftTemplates.length){
  menu.append(el('div','cell-menu-sep',t('Shift templates')));
  const list=el('div','cell-menu-row');
  shiftTemplates.forEach(tp=>{const b=el('button','',`${tp.name} ${tp.start}–${tp.end}`);b.type='button';b.onclick=()=>{closeMenu();addRowFrom(emp,day,'custom',tp.start,tp.end);};list.append(b);});
  menu.append(list);
 }
 menuClose(menu);
}
function buildCustomMenu(menu,emp,day){
 menuHead(menu,emp,day,t('Custom shift'));
 const form=el('form','cell-menu-form');
 const start=el('input');start.type='time';start.required=true;
 const end=el('input');end.type='time';end.required=true;
 const wrapS=el('div');wrapS.append(el('label','',t('Start')),start);
 const wrapE=el('div');wrapE.append(el('label','',t('End')),end);
 const submit=el('button','primary',t('Add to draft'));submit.type='submit';
 form.append(wrapS,wrapE,submit);
 form.onsubmit=e=>{e.preventDefault();if(!start.value||!end.value||end.value<=start.value){notify(errors.invalid_time,true);return;}closeMenu();addRowFrom(emp,day,'custom',start.value,end.value);};
 menu.append(form);menuClose(menu);start.focus();
}
function buildShiftMenu(menu,index){
 const r=rows[index];showContext(r.employee,r.date,r);
 menuHead(menu,r.employee,r.date,`${labels[r.kind]||r.kind} ${r.start} – ${r.end}`);
 const edit=el('button','',t('Edit times'));edit.type='button';edit.onclick=()=>{menu.replaceChildren();buildEditMenu(menu,index);};menu.append(edit);
 const move=el('button','',t('Move to…'));move.type='button';move.onclick=()=>{closeMenu();startTarget('move',index);};menu.append(move);
 const copy=el('button','',t('Copy to…'));copy.type='button';copy.onclick=()=>{closeMenu();startTarget('copy',index);};menu.append(copy);
 const del=el('button','danger',t('Remove'));del.type='button';del.onclick=()=>{rows.splice(index,1);dirty=true;closeMenu();render();hint(t('Removed. Unsaved.'));};menu.append(del);
 menuClose(menu);
}
function buildEditMenu(menu,index){
 const r=rows[index];menuHead(menu,r.employee,r.date,t('Edit times'));
 const form=el('form','cell-menu-form');
 const start=el('input');start.type='time';start.value=r.start;start.required=true;
 const end=el('input');end.type='time';end.value=r.end;end.required=true;
 const wrapS=el('div');wrapS.append(el('label','',t('Start')),start);
 const wrapE=el('div');wrapE.append(el('label','',t('End')),end);
 const submit=el('button','primary',t('Update'));submit.type='submit';
 form.append(wrapS,wrapE,submit);
 form.onsubmit=e=>{e.preventDefault();if(end.value<=start.value){notify(errors.invalid_time,true);return;}rows[index]={...r,start:start.value,end:end.value};dirty=true;closeMenu();render();hint(t('Shift updated. Unsaved.'));};
 menu.append(form);menuClose(menu);start.focus();
}
// ---------------------------------------------------------------- targeting (touch + keyboard path)
function startTarget(mode,index){
 if(dirty===false&&state&&state.status==='published')return;
 pending={mode,index};
 const r=rows[index];
 document.body.classList.add('targeting');
 hint(t(`${mode==='move'?'Move':'Copy'} ${labels[r.kind]||r.kind} ${r.start} – ${r.end} (${name(r.employee)}, ${fmt(r.date)}): choose an empty cell. Esc cancels.`));
}
function startTemplateTarget(template){
 pending={mode:'add',template};
 document.body.classList.add('targeting');
 hint(t(`Choose an empty cell for ${template.label}. Esc cancels.`));
}
function cancelTarget(){pending=null;document.body.classList.remove('targeting');hint('');}
function completeTarget(emp,day){
 if(!pending)return;
 const r=pending.mode==='add'?pending.template:rows[pending.index];
 const occupied=rows.some((v,i)=>v.employee===emp&&v.date===day&&i!==(pending.mode==='move'?pending.index:-1));
 const same=pending.mode!=='add'&&rows[pending.index].employee===emp&&rows[pending.index].date===day;
 if(same){cancelTarget();hint(t('Same cell chosen; nothing changed.'));return;}
 if(occupied){hint(t('That cell already has a shift; the original shift is kept.'),false);return;}
 if(pending.mode==='move'){rows[pending.index]={...rows[pending.index],employee:emp,date:day};dirty=true;render();hint(t(`Moved to ${name(emp)} on ${fmt(day)}. Unsaved.`));}
 else if(pending.mode==='copy'){rows.push({employee:emp,date:day,kind:rows[pending.index].kind,start:rows[pending.index].start,end:rows[pending.index].end});dirty=true;render();hint(t(`Copied to ${name(emp)} on ${fmt(day)}; source kept. Unsaved.`));}
 else{const kind=pending.template.kind||'custom';addRowFrom(emp,day,kind,pending.template.start,pending.template.end);}
 cancelTarget();
}
// ---------------------------------------------------------------- rendering
function render(){
 $('range').textContent=range();$('week').value=week;
 const published=state?.status==='published';
 if(manager){
  $('status').textContent=dirty?t('Unsaved changes'):published?t('Published'):state?.status==='draft'?t('Draft saved'):t('No draft');
  $('status').classList.toggle('draft',!published);
  $('summary').textContent=t(`${rows.length} shifts · ${new Set(rows.map(r=>r.employee)).size} employees`)+(state?.version?` · ${t('Version')} ${state.version}`:'');
  $('published-info').textContent=published?t(`Published by ${state.published_by} · ${new Date(state.published_at).toLocaleString(locale,{timeZone:app.dataset.zone})}. This week is locked.`):t('Drafts stay private until you publish.');
 }else{
  $('status').textContent=t('Published only');
  $('summary').textContent=rows.length===1?t('1 shift this week'):t(`${rows.length} shifts this week`);
 }
 const view=$('schedule-view');view.replaceChildren();view.setAttribute('aria-busy','false');
 if(manager){renderMatrix(view);renderList(view,true);}
 else{renderToday(view);renderList(view,false);}
 if(manager)renderTemplates();
 lock(busy);
 window.dispatchEvent(new CustomEvent('schedule-rendered',{detail:{week,employees}}));
}
function cellButton(emp,day){
 const b=el('button','cell-add','+');
 b.type='button';b.setAttribute('aria-label',t(`Add shift for ${name(emp)} on ${fmt(day)}`));
 b.onclick=()=>{if(pending){completeTarget(emp,day);return;}if(state.status==='published')return;openMenu(b,menu=>buildCellMenu(menu,emp,day));};
 return b;
}
function shiftItem(r,i){
 const published=state?.status==='published';
 const item=el('button','shift');
 item.type='button';
 item.setAttribute('aria-label',t(`${name(r.employee)} ${fmt(r.date)} ${r.start} to ${r.end}`));
 item.append(el('strong','',`${r.start} – ${r.end}`),el('span','',labels[r.kind]||r.kind),el('small','',published?t('Published'):t('Draft')));
 if(!published){
  item.addEventListener('click',()=>{if(pending){completeTarget(r.employee,r.date);return;}openMenu(item,menu=>buildShiftMenu(menu,i));});
  item.draggable=true;
  item.addEventListener('dragstart',e=>{dragging={index:i,mode:(e.altKey||e.metaKey)?'copy':'move'};e.dataTransfer.effectAllowed='move';});
  item.addEventListener('dragend',()=>{dragging=null;document.querySelectorAll('.drop-target,.drop-invalid').forEach(n=>n.classList.remove('drop-target','drop-invalid'));document.querySelectorAll('tr.drop-hover').forEach(n=>n.classList.remove('drop-hover'));});
 }
 return item;
}
function handleDrop(emp,day){
 if(!dragging)return;
 if(rows.some((v,i)=>v.employee===emp&&v.date===day&&i!==dragging.index)){
  hint(t('That cell already has a shift; the original shift is kept.'));dragging=null;return;
 }
 if(dragging.index!=null&&rows[dragging.index].employee===emp&&rows[dragging.index].date===day){dragging=null;return;}
 if(dragging.index!=null){
  if(dragging.mode==='move'){rows[dragging.index]={...rows[dragging.index],employee:emp,date:day};dirty=true;render();hint(t(`Moved to ${name(emp)} on ${fmt(day)}. Unsaved.`));}
  else{rows.push({employee:emp,date:day,kind:rows[dragging.index].kind,start:rows[dragging.index].start,end:rows[dragging.index].end});dirty=true;render();hint(t(`Copied to ${name(emp)} on ${fmt(day)}; source kept. Unsaved.`));}
 }else if(dragging.template){
  addRowFrom(emp,day,dragging.template.kind||'custom',dragging.template.start,dragging.template.end);
 }
 dragging=null;
}
function renderMatrix(view){
 const wrap=el('div','table-wrap desktop-schedule');
 wrap.tabIndex=0;wrap.setAttribute('aria-label',t('Weekly schedule. Scroll inside the table for all employees and dates.'));
 const table=el('table');table.append(el('caption','sr-only',range()));
 const head=el('thead'),tr=el('tr');tr.append(el('th','head-corner',t('Team member')));
 for(let n=0;n<7;n++){const d=plus(week,n),th=el('th','',fmt(d,{weekday:'short'}));th.scope='col';th.append(el('span','',fmt(d,{month:'numeric',day:'numeric'})));tr.append(th);}
 head.append(tr);table.append(head);
 const body=el('tbody');
 const ids=[...new Set([...employees.map(e=>e.id),...rows.map(r=>r.employee)])];
 ids.forEach(id=>{
  const tr=el('tr'),th=el('th');th.scope='row';
  const nameBtn=el('button','emp-name',name(id));nameBtn.type='button';
  nameBtn.setAttribute('aria-label',t(`Show availability for ${name(id)}`));
  nameBtn.onclick=()=>openEmployeeWeek(id);
  th.append(nameBtn);tr.append(th);
  for(let n=0;n<7;n++){
   const day=plus(week,n),td=el('td');td.dataset.emp=id;td.dataset.day=day;
   const index=rows.findIndex(r=>r.employee===id&&r.date===day);
   if(index>=0)td.append(shiftItem(rows[index],index));
   else td.append(cellButton(id,day));
   // Drag & drop is handled at the cell level so occupied targets explain too.
   td.addEventListener('dragover',e=>{
    if(!dragging)return;
    e.preventDefault();
    const taken=rows.some((v,i)=>v.employee===id&&v.date===day&&!(dragging.index!=null&&i===dragging.index));
    td.classList.toggle('drop-target',!taken);
    td.classList.toggle('drop-invalid',taken);
    tr.classList.add('drop-hover');
   });
   td.addEventListener('dragleave',()=>{td.classList.remove('drop-target','drop-invalid');tr.classList.remove('drop-hover');});
   td.addEventListener('drop',e=>{
    e.preventDefault();
    td.classList.remove('drop-target','drop-invalid');tr.classList.remove('drop-hover');
    handleDrop(id,day);
   });
   tr.append(td);
  }
  body.append(tr);
 });
 table.append(body);wrap.append(table);view.append(wrap);
}
function renderList(view,isManager){
 const list=el('div',isManager?'date-list mobile-schedule':'date-list');
 for(let n=0;n<7;n++){
  const d=plus(week,n);
  const dayRows=rows.map((r,i)=>[r,i]).filter(([r])=>r.date===d);
  // Employees see only the days they work; managers keep every day for coverage.
  if(!isManager&&!dayRows.length)continue;
  const section=el('section');
  section.append(el('h3','day-heading',fmt(d)));
  dayRows.forEach(([r,i])=>{
   if(isManager){const shift=shiftItem(r,i);shift.prepend(el('strong','shift-owner',name(r.employee)));section.append(shift);}
   else{const card=el('div','shift-card'),info=el('div');info.append(el('strong','',`${r.start} – ${r.end}`),el('div','muted',labels[r.kind]||r.kind));card.append(info,el('span','badge',t('Published')));section.append(card);}
  });
  if(isManager&&!dayRows.length)section.append(el('div','day-empty',t('No shifts')));
  list.append(section);
 }
 if(!isManager&&!rows.length)list.append(el('div','day-empty',t('No published shift this week.')));
 view.append(list);
}
// ---------------------------------------------------------------- employee today card
async function renderToday(view){
 const today=iso(new Date());
 const card=el('section','panel today-card');
 card.append(el('h2','',t('Today')));
 const todayRows=rows.filter(r=>r.date===today);
 const shiftBox=el('div','today-block');
 shiftBox.append(el('h3','',t('Your shifts')));
 if(todayRows.length)todayRows.forEach(r=>{const line=el('div','today-shift');line.append(el('strong','',`${r.start} – ${r.end}`),el('span','muted',labels[r.kind]||r.kind));shiftBox.append(line);});
 else shiftBox.append(el('p','muted',t('No published shift today.')));
 card.append(shiftBox);
 const taskBox=el('div','today-block');taskBox.append(el('h3','',t('Your checklists')));
 card.append(taskBox);view.append(card);
 try{
  const data=await api(`/api/sidework/mine?date=${today}`);
  const items=data.assignments||[];
  if(!items.length)taskBox.append(el('p','muted',t('No checklists assigned for today.')));
  const statusText={assigned:t('To do'),submitted:t('Submitted · pending manager review'),returned:t('Returned · redo needed'),approved:t('Approved'),unassigned:''};
  items.forEach(item=>{
   const line=el('div','today-task');
   line.append(el('strong','',`${item.section} · ${item.title}`),el('span','muted',statusText[item.status]||item.status));
   taskBox.append(line);
  });
  const next=items.find(item=>['assigned','returned','submitted'].includes(item.status));
  if(next)card.append(el('p','today-next',t(`Next: ${next.section} · ${next.title} (${statusText[next.status]})`)));
 }catch(e){taskBox.append(el('p','muted',errorText(e)));}
}
// ---------------------------------------------------------------- templates
function renderTemplates(){
 const note=$('shift-template-config-note');
 const missing=types.filter(x=>!x.start).length;
 note.textContent=missing?t('Some shift-type times are not configured. Custom always works.'):'';
 const chips=$('shift-type-chips');chips.replaceChildren();
 types.forEach(cfg=>{
  const chip=el('div','chip');
  const b=el('button','',`${labels[cfg.kind]} ${cfg.start?cfg.start+'–'+cfg.end:''}`);
  b.type='button';b.disabled=!cfg.start;
  const template={kind:cfg.kind,start:cfg.start,end:cfg.end,label:labels[cfg.kind]};
  b.onclick=()=>startTemplateTarget(template);
  b.draggable=true;
  b.addEventListener('dragstart',e=>{dragging={template};e.dataTransfer.effectAllowed='copy';});
  b.addEventListener('dragend',()=>{dragging=null;});
  chip.append(b);
  if(cfg.start&&cfg.is_demo)chip.append(el('span','chip-tag',t('demo')));
  chips.append(chip);
 });
 const list=$('shift-templates');list.replaceChildren();
 shiftTemplates.forEach(tp=>{
  if(!tp.active)return;
  const chip=el('div','chip');
  const b=el('button','',`${tp.name} ${tp.start}–${tp.end}`);b.type='button';
  b.onclick=()=>startTemplateTarget({kind:'custom',start:tp.start,end:tp.end,label:tp.name});
  b.draggable=true;
  b.addEventListener('dragstart',e=>{dragging={template:{kind:'custom',start:tp.start,end:tp.end}};e.dataTransfer.effectAllowed='copy';});
  b.addEventListener('dragend',()=>{dragging=null;});
  const off=el('button','chip-off','×');off.type='button';off.setAttribute('aria-label',t(`Deactivate ${tp.name}`));
  off.onclick=async()=>{try{await api('/api/shift-templates',{action:'deactivate',id:tp.id});await loadTemplates();render();}catch(e){notify(errorText(e),true);}};
  chip.append(b,off);list.append(chip);
 });
 const wt=$('week-templates');wt.replaceChildren();
 if(!weekTemplates.length)wt.append(el('p','muted',t('No week templates yet.')));
 weekTemplates.forEach(tp=>{
  const row=el('div','week-template-row');
  row.append(el('strong','',`${tp.name} · ${tp.rows} ${t('shifts')}`));
  const use=el('button','primary',t('Preview & apply'));use.type='button';
  use.onclick=()=>previewWeekTemplate(tp);
  row.append(use);wt.append(row);
 });
}
async function loadTemplates(){
 const [typeData,shiftData,weekData]=await Promise.all([api('/api/shift-types'),manager?api('/api/shift-templates'):Promise.resolve(null),manager?api('/api/week-templates'):Promise.resolve(null)]);
 types=typeData.types;
 if(shiftData)shiftTemplates=shiftData.items;
 if(weekData)weekTemplates=weekData.items;
}
async function previewWeekTemplate(tp){
 if(dirty){notify(t('Save or discard your local changes before applying a week template.'),true);return;}
 try{
  const data=await api('/api/week-templates',{action:'preview',id:tp.id,week});
  openWeekPreview(tp,data);
 }catch(e){notify(errorText(e),true);}
}
function openWeekPreview(tp,data){
 $('week-preview-meta').textContent=`${tp.name} → ${range()} · ${t('Version')} ${data.version}`;
 const body=$('week-preview-body');body.replaceChildren();
 const add=el('div','preview-group');add.append(el('h3','',t(`Will be added (${data.additions.length})`)));
 data.additions.forEach(r=>add.append(el('div','preview-row',`${r.employee_name} · ${fmt(r.date)} · ${r.start} – ${r.end}`)));
 body.append(add);
 if(data.occupied.length){const g=el('div','preview-group');g.append(el('h3','',t(`Cells already filled — kept (${data.occupied.length})`)));data.occupied.forEach(r=>g.append(el('div','preview-row',`${r.employee_name} · ${fmt(r.date)}`)));body.append(g);}
 if(data.unavailable.length){const g=el('div','preview-group');g.append(el('h3','',t(`Deactivated employees — skipped (${data.unavailable.length})`)));data.unavailable.forEach(r=>g.append(el('div','preview-row',`${r.employee_name} · ${fmt(r.date)}`)));body.append(g);}
 if(data.mismatched.length){const g=el('div','preview-group');g.append(el('h3','',t(`Availability notes (advisory) (${data.mismatched.length})`)));data.mismatched.forEach(r=>g.append(el('div','preview-row',`${r.employee_name} · ${fmt(r.date)} · ${r.reason==='not_provided'?t('no availability provided'):`${t('outside provided times')} (${r.available})`}`)));body.append(g);}
 $('week-preview').dataset.templateId=tp.id;$('week-preview').dataset.version=data.version;
 $('week-preview-error').hidden=true;$('week-preview').showModal();
}
if(manager){
 $('week-preview-cancel').onclick=()=>$('week-preview').close();
 $('week-preview-reload').onclick=()=>{
  const id=Number($('week-preview').dataset.templateId);
  const tp=weekTemplates.find(x=>x.id===id);
  $('week-preview').close();
  if(tp)previewWeekTemplate(tp);
 };
 $('week-preview-apply').onclick=async()=>{
  const dialog=$('week-preview');
  try{
   const result=await api('/api/week-templates',{action:'apply',id:Number(dialog.dataset.templateId),week,version:Number(dialog.dataset.version)});
   if(result.result==='no_additions'){dialog.close();notify(t('Nothing new to add; the draft is unchanged.'));return;}
   state=result.schedule;rows=structuredClone(state.rows);dirty=false;dialog.close();render();
   hint(t(`Applied ${result.applied} shifts from the template. Draft saved as a new version; review and publish when ready.`));
   await logs();
  }catch(e){
   const box=$('week-preview-error');box.hidden=false;
   box.textContent=e.message==='stale_version'
    ?t('This week changed in another session. Reload the preview before applying.')
    :errorText(e);
  }
 };
}
// ---------------------------------------------------------------- everyone's week availability (manager/owner)
let boardCache={};
async function loadBoard(force){
 if(!manager||!$('availability-board'))return;
 const box=$('availability-board');
 if(!force&&boardCache[week]){renderBoard();return;}
 box.setAttribute('aria-busy','true');
 try{
  boardCache[week]=await api(`/api/availability/board?week=${week}`);
  renderBoard();
 }catch(e){box.replaceChildren();box.append(el('div','day-empty',errorText(e)));}
 finally{box.setAttribute('aria-busy','false');}
}
function renderBoard(){
 const box=$('availability-board');if(!box)return;box.replaceChildren();
 const data=boardCache[week];if(!data)return;
 if(!data.employees.length){box.append(el('div','day-empty',t('No employees yet.')));return;}
 const table=el('table','board-table');
 table.append(el('caption','sr-only',t(`Everyone's availability for the week of ${fmt(week,{month:'short',day:'numeric'})}`)));
 const head=el('thead'),htr=el('tr');htr.append(el('th','head-corner',t('Team member')));
 for(let n=0;n<7;n++){const d=plus(week,n),th=el('th','',fmt(d,{weekday:'short'}));th.scope='col';th.append(el('span','',fmt(d,{month:'numeric',day:'numeric'})));htr.append(th);}
 head.append(htr);table.append(head);
 const body=el('tbody');
 data.employees.forEach(e=>{
  const tr=el('tr'),th=el('th');th.scope='row';
  const btn=el('button','emp-name',e.name);btn.type='button';
  btn.setAttribute('aria-label',t(`Show availability for ${e.name}`));
  btn.onclick=()=>openEmployeeWeek(e.id);
  th.append(btn);tr.append(th);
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
if(manager&&$('employee-week-close'))$('employee-week-close').onclick=()=>$('employee-week').close();
async function openEmployeeWeek(id){
 const dlg=$('employee-week');if(!dlg||busy)return;
 let rows=null;
 const person=boardCache[week]&&boardCache[week].employees.find(e=>e.id===id);
 if(person)rows=person.rows;
 else{try{rows=(await api(`/api/availability?week=${week}&employee=${id}`)).rows||[];}catch(e){rows=null;}}
 const body=$('employee-week-body');body.replaceChildren();
 for(let n=0;n<7;n++){
  const day=plus(week,n),row=rows?rows.find(r=>r.date===day):null;
  const line=el('div','week-day');
  line.append(el('span','',fmt(day,{weekday:'short',month:'short',day:'numeric'})),
             row?el('strong','board-free',`${row.start} – ${row.end}`):el('strong','board-none',t('Cannot work')));
  body.append(line);
 }
 $('employee-week-title').textContent=`${name(id)} · ${range()}`;
 dlg.showModal();
}
// ---------------------------------------------------------------- save / publish
function resetTransient(){cancelTarget();closeMenu();}
let queuedWeek=null;
async function load(target=week){
 // A week change that races an in-flight load is queued, never silently dropped.
 if(busy){queuedWeek=target;return;}
 lock(true);$('notice').hidden=true;
 try{
  const data=await api(`${manager?'/api/schedule':'/api/shifts'}?week=${target}`);
  week=target;state=data;rows=structuredClone(data.rows);dirty=false;availCache={};loadBoard(true);
  if(manager){employees=data.employees;resetTransient();if($('availability-reference'))$('availability-reference').textContent='';}
  render();await logs();
 }catch(e){$('week').value=week;notify(errorText(e),true);}
 finally{
  lock(false);
  if(queuedWeek){const next=queuedWeek;queuedWeek=null;load(next);}
 }
}
function discard(){return !dirty||window.confirm(t('Discard local changes and read the latest saved schedule?'));}
async function move(target){if(discard())await load(target);else $('week').value=week;}
$('previous').onclick=()=>move(plus(week,-7));$('next').onclick=()=>move(plus(week,7));$('reload').onclick=()=>move(week);
$('week').onchange=()=>{if(!$('week').value){$('week').value=week;return;}const d=date($('week').value),start=Number(app.dataset.weekStart);d.setUTCDate(d.getUTCDate()-((d.getUTCDay()+6)%7-start+7)%7);move(iso(d));};
async function logs(){
 if(!manager)return;
 try{
  const data=await api(`/api/audit?week=${week}`);
  $('audit').replaceChildren();
  data.entries.forEach(a=>{const entry=el('div','audit-entry');const action=a.action==='publish'?t('Publish'):t('Save draft');const result=a.result==='published'?t('Published'):a.result==='saved'?t('Saved'):(errors[a.result]||a.result);entry.append(el('span','',`${action} · ${result}`),el('small','',`${a.actor__username} · ${t('Version')} ${a.details.version ?? '—'} · ${new Date(a.at).toLocaleString(locale,{timeZone:app.dataset.zone})}`));$('audit').append(entry);});
  if(!data.entries.length)$('audit').append(el('p','muted',t('No activity for this week.')));
 }catch(e){$('audit').textContent=errorText(e);}
}
if(manager){
 $('save').onclick=async()=>{lock(true);try{const data=await api('/api/schedule',{week,version:state.version,rows});state=data;rows=structuredClone(data.rows);dirty=false;render();hint(t('Draft saved. Your team cannot see these shifts yet.'));await logs();}catch(e){notify(t('Save failed. ')+errorText(e),true);}finally{lock(false);}};
 $('check').onclick=async()=>{lock(true);try{const data=await api('/api/check',{week,version:state.version});reviewVersion=data.version;$('review-week').textContent=`${range()} · ${t('Version')} ${data.version} · ${data.rows.length} ${t('shifts')}`;$('review-rows').replaceChildren();data.rows.forEach(r=>{const item=el('div','review-row');item.append(el('strong','',name(r.employee)),el('span','',`${fmt(r.date)} · ${r.start} – ${r.end} · ${labels[r.kind]||r.kind}`));$('review-rows').append(item);});$('review-error').hidden=true;$('review').showModal();}catch(e){notify(errorText(e),true);}finally{lock(false);}};
 $('cancel').onclick=()=>$('review').close();
 $('publish').onclick=async()=>{lock(true);$('cancel').disabled=true;try{const data=await api('/api/publish',{week,version:reviewVersion,confirmed:true});state=data;rows=structuredClone(data.rows);dirty=false;$('review').close();render();notify(data.result==='already_published'?t('This version was already published. No duplicate shifts were created.'):t('Published. Each employee can now see their own shifts.'));await logs();}catch(e){$('review-error').hidden=false;$('review-error').textContent=errorText(e);await logs();}finally{$('cancel').disabled=false;lock(false);}};
 $('review').addEventListener('cancel',e=>{if(busy)e.preventDefault();});
 $('shift-template-form').onsubmit=async e=>{e.preventDefault();
  const namev=$('shift-template-name').value,start=$('shift-template-start').value,end=$('shift-template-end').value;
  if(!namev.trim()||!start||!end||end<=start){notify(t('Enter a name and valid times (end after start).'),true);return;}
  try{await api('/api/shift-templates',{action:'create',name:namev,start,end});$('shift-template-form').reset();await loadTemplates();renderTemplates();hint(t('Shift template saved.'));}catch(err){notify(errorText(err),true);}
 };
 $('week-template-form').onsubmit=async e=>{e.preventDefault();
  const namev=$('week-template-name').value;
  if(!namev.trim()){notify(errors.invalid_name,true);return;}
  if(dirty){notify(t('Save the draft first; templates copy the saved week.'),true);return;}
  try{await api('/api/week-templates',{name:namev,week});$('week-template-form').reset();await loadTemplates();renderTemplates();hint(t('Week template saved.'));}catch(err){notify(errorText(err),true);}
 };
 document.addEventListener('click',e=>{if(menuOpen&&e.target.isConnected&&!e.target.closest('#cell-menu')&&!e.target.closest('.cell-add')&&!e.target.closest('.shift'))closeMenu();});
 document.addEventListener('keydown',e=>{if(e.key==='Escape'&&pending){cancelTarget();}});
}
window.addEventListener('beforeunload',e=>{if(dirty){e.preventDefault();e.returnValue='';}});
(async()=>{if(manager)await loadTemplates().catch(()=>{});load();})();
})();
