(() => {
'use strict';
const root=document.getElementById('sidework-app');
if(!root)return;
const readonly=root.dataset.readonly==='true', zh=document.documentElement.lang==='zh';
const $=id=>document.getElementById(id), t=en=>en;
const slotLabel={opening:t('Opening'),midshift:t('Midshift'),closing:t('Closing')};
const statusLabel={unassigned:t('Unassigned · needs manual assignment'),assigned:t('Assigned · not submitted'),submitted:t('Submitted · pending manager review'),returned:t('Returned · redo needed'),approved:t('Approved')};
const errors={source_not_configured:t('That day has no saved sections yet. Set it up first.'),has_history:t('This has assignments or submissions on record, so it cannot be deleted. It stays deactivated.'),stale_version:t('This record changed elsewhere. Reloaded data is shown; your edit was not applied.'),submitted_locked:t('This task has a submission. Reassignment is locked pending policy.'),no_published_schedule:t('No published schedule covers this date. Publish the schedule first.'),invalid_photo:t('Choose a real JPG, PNG, WebP or GIF image (8 MB limit).'),photo_too_large:t('The image is too large (8 MB limit).'),forbidden:t('You do not have permission for this action.'),authentication_required:t('Your session expired. Sign in again.'),invalid_section:t('Choose an active section.'),invalid_slot:t('Choose a valid slot.'),invalid_text:t('The text is too long or empty.'),invalid_date:t('Choose a valid date.'),invalid_action:t('Unknown action.'),invalid_id:t('Invalid record.'),invalid_employee:t('Choose an active employee.'),invalid_ids:t('Invalid selection.')};
let day=(()=>{const p=new URLSearchParams(location.search).get('date');return /^\d{4}-\d{2}-\d{2}$/.test(p||'')?p:new Date().toLocaleDateString('en-CA')})(), data=null, templates=null, editingSection=null, editingTask=null, referenceIds=[], busy=false;
const csrf=()=>document.cookie.split('; ').find(r=>r.startsWith('csrftoken='))?.split('=')[1]||'';
async function api(path,payload){const r=await fetch(path,{method:payload?'POST':'GET',headers:payload?{'Content-Type':'application/json','X-CSRFToken':csrf()}:{},body:payload?JSON.stringify(payload):undefined,signal:AbortSignal.timeout(15000)});let d;try{d=await r.json();}catch{throw new Error('network');}if(!r.ok)throw new Error(d.error||'network');return d;}
async function upload(file,kind){const form=new FormData();form.append('file',file);form.append('kind',kind);const r=await fetch('/api/sidework/photo',{method:'POST',headers:{'X-CSRFToken':csrf()},body:form,signal:AbortSignal.timeout(20000)});const d=await r.json();if(!r.ok)throw new Error(d.error||'network');return d;}
function el(tag,cls,text){const e=document.createElement(tag);if(cls)e.className=cls;if(text!==undefined)e.textContent=text;return e;}
function note(text,error=false){const n=$('notice');n.hidden=false;n.textContent=text;n.classList.toggle('error',error);n.setAttribute('role',error?'alert':'status');}
function errorText(e){return errors[e.message]||t('The server could not confirm this operation. Reload and retry.');}
function img(photo){const a=el('a');a.href=photo.url;a.target='_blank';a.rel='noopener';const image=el('img');image.src=photo.url;image.alt=photo.name;a.append(image);return a;}
function photos(list){const box=el('div','photo-thumbs');list.forEach(p=>box.append(img(p)));return box;}
function lock(value){busy=value;['day','reload','generate','save-day'].forEach(id=>$(id)&&($(id).disabled=value));$('section-form').querySelectorAll('input,button').forEach(n=>n.disabled=value||readonly);$('task-form').querySelectorAll('input,select,textarea,button').forEach(n=>n.disabled=value||readonly);}
async function load(){
 if(busy)return;lock(true);
 try{
  const [dayData,config]=await Promise.all([api('/api/sidework/day?date='+day),api('/api/sidework/templates')]);
  data=dayData;templates=config;$('day').value=day;render();
 }catch(e){note(errorText(e),true);}finally{lock(false);}
}
function render(){
 const run=data.run;
 $('status').textContent=run?run.status==='completed'?t('Assignments ready'):t('Assignment failed'):data.needs_assignment?t('Needs assignment'):t('No assignment run');
 if(!data.schedule)$('run-info').textContent=t('No published schedule for this week.');
 else if(run&&run.status==='failed'){$('run-info').textContent='';
  const box=el('div','run-failed',t('Assignment failed: ')+run.error+' '+t('The published schedule is still valid; retry is safe.'));$('run-info').append(box);
 }else if(run)$('run-info').textContent=t(`Generated ${run.counts.created||0} new, ${run.counts.reused||0} existing, ${run.counts.unassigned||0} unassigned.`);
 else $('run-info').textContent=t('No assignment has been generated for this date yet.');
 renderSections();renderDaySections();renderAssignments();
}
function renderSections(){
 const list=$('section-list');list.replaceChildren();
 templates.sections.forEach(s=>{
  const box=el('div','config-section'),h=el('h3','',s.name+(s.active?'':t(' · inactive')));box.append(h);
  if(!readonly){
   const name=el('input');name.value=s.name;name.maxLength=80;name.dataset.action='section-name';
   const save=el('button','',t('Rename'));save.type='button';save.onclick=async()=>{try{await api('/api/sidework/sections',{action:'update',id:s.id,version:s.version,name:name.value});await reloadAll();note(t('Section saved.'));}catch(e){note(errorText(e),true);}};
   const deact=el('button','',t('Deactivate'));deact.type='button';deact.disabled=!s.active;deact.onclick=async()=>{try{await api('/api/sidework/sections',{action:'deactivate',id:s.id,version:s.version});await reloadAll();}catch(e){note(errorText(e),true);}};
   const del=el('button','danger',t('Delete'));del.type='button';del.hidden=s.active;
   del.onclick=async()=>{if(!window.confirm(t(`Delete section ${s.name}? This cannot be undone.`)))return;try{await api('/api/sidework/sections',{action:'delete',id:s.id,version:s.version});await reloadAll();note(t('Section deleted.'));}catch(e){note(errorText(e),true);}};
   box.append(name,save,deact,del);
  }
  s.tasks.forEach(task=>{
   const row=el('div','config-task'),meta=el('div','task-meta');
   meta.append(el('strong','',slotLabel[task.slot]+' · '+task.title),el('small','',(task.standard||t('No written standard')).slice(0,140)+' · '+(task.photo_policy==='required'?t('Photo required'):t('Photo optional'))+(task.active?'':t(' · inactive'))));
   row.append(meta);
   if(task.reference_photos.length)row.append(photos(task.reference_photos));
   if(!readonly){
    const edit=el('button','',t('Edit'));edit.type='button';edit.onclick=()=>{
     editingTask={id:task.id,version:task.version,section_id:s.id};referenceIds=task.reference_photos.map(p=>p.id);
     $('task-section').value=s.id;$('task-slot').value=task.slot;$('task-title').value=task.title;$('task-standard').value=task.standard;$('task-evidence').value=task.evidence_requirement;$('task-photo').value=task.photo_policy||'optional';$('task-reference').value='';$('task-reference-status').textContent=t('Existing references kept.');$('task-form').querySelector('button[type=submit]').textContent=t('Update task');$('task-title').focus();};
    const deactTask=el('button','',t('Deactivate'));deactTask.type='button';deactTask.disabled=!task.active;deactTask.onclick=async()=>{try{await api('/api/sidework/tasks',{action:'deactivate',id:task.id,version:task.version});await reloadAll();}catch(e){note(errorText(e),true);}};
    const delTask=el('button','danger',t('Delete'));delTask.type='button';delTask.hidden=task.active;
    delTask.onclick=async()=>{if(!window.confirm(t(`Delete task ${task.title}? This cannot be undone.`)))return;try{await api('/api/sidework/tasks',{action:'delete',id:task.id,version:task.version});await reloadAll();note(t('Task deleted.'));}catch(e){note(errorText(e),true);}};
    row.append(edit,deactTask,delTask);
   }
   box.append(row);
  });
  list.append(box);
 });
 const select=$('task-section'),previous=select.value;select.replaceChildren();
 templates.sections.filter(s=>s.active).forEach(s=>{const o=el('option','',s.name);o.value=s.id;select.append(o);});
 if(previous)select.value=previous;
}
function renderDaySections(){
 const box=$('day-sections');box.replaceChildren();
 data.sections.forEach(s=>{
  const label=el('label'),input=el('input');input.type='checkbox';input.value=s.id;input.checked=data.enabled.includes(s.id);input.disabled=readonly||!s.active;label.append(input,document.createTextNode(s.name+(s.active?'':t(' · inactive'))));box.append(label);
 });
 if(!data.sections.length)box.append(el('p','muted',t('No sections configured yet.')));
}
function renderAssignments(){
 const box=$('assignments');box.replaceChildren();box.setAttribute('aria-busy','false');
 if(!data.assignments.length){box.append(el('div','empty-card',t('No assignments for this date. Enable sections and generate after publishing.')));return;}
 data.assignments.forEach(a=>{
  const card=el('article','assignment-card'),grid=el('div','card-grid'),main=el('div'),side=el('div');
  main.append(el('h3','',a.section+' · '+slotLabel[a.slot]+' · '+a.title));
  const pill=el('span','status-pill '+(a.status==='returned'?'returned':a.status==='approved'?'approved':a.status==='unassigned'?'unassigned':''),statusLabel[a.status]||a.status);main.append(pill);
  main.append(el('div','standard-box',a.standard||t('No written standard')));
  main.append(el('p','muted',t('Evidence: ')+(a.evidence_requirement||'—')));
  if(a.reference_photos.length){main.append(el('p','muted',t('Reference images')));main.append(photos(a.reference_photos));}
  if(a.latest){main.append(el('p','',t('Note: ')+(a.latest.note||'—')));if(a.latest.photos.length){main.append(el('p','muted',t('Submitted evidence')));main.append(photos(a.latest.photos));}}
  if(a.latest&&a.latest.review){const r=a.latest.review;main.append(el('div','history-entry',t('Review: ')+r.decision+(r.reason?' · '+r.reason:'')));}
  if(!readonly&&(a.status==='unassigned'||a.status==='assigned')){
   const row=el('div','assign-row'),wrap=el('div'),select=el('select');select.id='assign-'+a.id;
   data.employees.forEach(e=>{const o=el('option','',e.name);o.value=e.id;select.append(o);});
   if(a.employee)select.value=String(a.employee);
   wrap.append(el('label','',t('Assigned employee')),select);
   const btn=el('button','primary',a.employee?t('Reassign'):t('Assign manually'));btn.type='button';
   btn.onclick=async()=>{try{await api('/api/sidework/reassign',{assignment_id:a.id,employee_id:Number(select.value),version:a.version});await load();note(t('Assignment saved.'));}catch(e){note(errorText(e),true);}};
   row.append(wrap,btn);side.append(row);
  }else side.append(el('p','muted',a.employee_name||'—'));
  grid.append(main,side);card.append(grid);box.append(card);
 });
}
async function reloadAll(){await load();}
$('day').onchange=()=>{day=$('day').value;if(day)load();};
$('reload').onclick=reloadAll;
if($('generate'))$('generate').onclick=async()=>{lock(true);try{const r=await api('/api/sidework/assign',{date:day});lock(false);await load();note(r.status==='failed'?t('Assignment failed. Published shifts remain valid.'):t('Assignment generation complete.'),r.status==='failed');}catch(e){note(errorText(e),true);}finally{lock(false);}};
if($('copy-day'))$('copy-day').onclick=async()=>{const source=$('copy-from').value;if(!source){note(t('Choose a source date first.'),true);return;}try{await api('/api/sidework/day-sections',{date:day,version:data.day_version,copy_from:source});await reloadAll();note(t('Enabled sections copied from ')+source+'.');}catch(e){note(errorText(e),true);}};
if($('save-day'))$('save-day').onclick=async()=>{const sections=[...document.querySelectorAll('#day-sections input:checked')].map(i=>Number(i.value));try{const r=await api('/api/sidework/day-sections',{date:day,version:data.day_version,sections});await reloadAll();note(t('Enabled sections saved.'));}catch(e){note(errorText(e),true);}};
$('section-form').onsubmit=async e=>{e.preventDefault();const name=$('section-name').value;try{if(editingSection)await api('/api/sidework/sections',{action:'update',id:editingSection.id,version:editingSection.version,name});else await api('/api/sidework/sections',{action:'create',name});editingSection=null;$('section-name').value='';await reloadAll();}catch(err){note(errorText(err),true);}};
$('task-form').onsubmit=async e=>{e.preventDefault();try{
  let ids=[...referenceIds];const file=$('task-reference').files[0];if(file){const uploaded=await upload(file,'reference');ids.push(uploaded.id);}
  const payload={section_id:Number($('task-section').value),slot:$('task-slot').value,title:$('task-title').value,standard:$('task-standard').value,evidence_requirement:$('task-evidence').value,photo_policy:$('task-photo').value,reference_photo_ids:ids};
  if(editingTask)await api('/api/sidework/tasks',{action:'update',id:editingTask.id,version:editingTask.version,...payload});else await api('/api/sidework/tasks',{action:'create',...payload});
  editingTask=null;referenceIds=[];$('task-form').reset();$('task-reference-status').textContent='';$('task-form').querySelector('button[type=submit]').textContent=t('Save task');await reloadAll();note(t('Task saved.'));
 }catch(err){note(errorText(err),true);}};
load();
})();
