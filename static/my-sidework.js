(() => {
'use strict';
const root=document.getElementById('my-sidework-app');
if(!root)return;
const zh=document.documentElement.lang==='zh';
const $=id=>document.getElementById(id), t=en=>en;
const slotLabel={opening:t('Opening'),midshift:t('Midshift'),closing:t('Closing')};
const statusLabel={assigned:t('To do'),submitted:t('Submitted · pending manager review'),returned:t('Returned · redo needed'),approved:t('Approved')};
const errors={photo_required:t('This task needs at least one evidence photo. Add a photo, then submit.'),invalid_photo_policy:t('Choose Optional or Required for the photo.'),stale_submission:t('This task changed elsewhere. Reload latest before submitting again; your note and photos are kept.'),approved_locked:t('This task is approved and locked.'),invalid_photo:t('Choose a real JPG, PNG, WebP or GIF image (8 MB limit).'),photo_too_large:t('The image is too large (8 MB limit).'),forbidden:t('You do not have permission for this action.'),not_found:t('The task is no longer available. Reload the page.'),authentication_required:t('Your session expired. Sign in again; this page keeps your input.')};
let assignments=[],busy=false,drafts=new Map();
const csrf=()=>document.cookie.split('; ').find(r=>r.startsWith('csrftoken='))?.split('=')[1]||'';
async function api(path,payload){const r=await fetch(path,{method:payload?'POST':'GET',headers:payload?{'Content-Type':'application/json','X-CSRFToken':csrf()}:{},body:payload?JSON.stringify(payload):undefined,signal:AbortSignal.timeout(15000)});let d;try{d=await r.json();}catch{throw new Error('network');}if(!r.ok)throw new Error(d.error||'network');return d;}
async function upload(file){const form=new FormData();form.append('file',file);form.append('kind','evidence');const r=await fetch('/api/sidework/photo',{method:'POST',headers:{'X-CSRFToken':csrf()},body:form,signal:AbortSignal.timeout(20000)});const d=await r.json();if(!r.ok)throw new Error(d.error||'network');return d;}
function el(tag,cls,text){const e=document.createElement(tag);if(cls)e.className=cls;if(text!==undefined)e.textContent=text;return e;}
function note(text,error=false){const n=$('notice');n.hidden=false;n.textContent=text;n.classList.toggle('error',error);n.setAttribute('role',error?'alert':'status');}
function errorText(e){return errors[e.message]||t('The server could not confirm the submission. Your note and photos are kept; retry or reload.');}
function img(photo){const a=el('a');a.href=photo.url;a.target='_blank';a.rel='noopener';const image=el('img');image.src=photo.url;image.alt=photo.name;a.append(image);return a;}
function photos(list){const box=el('div','photo-thumbs');list.forEach(p=>box.append(img(p)));return box;}
function draft(id){if(!drafts.has(id))drafts.set(id,{note:'',photos:[]});return drafts.get(id);}
async function load(){if(busy)return;busy=true;$('reload').disabled=true;try{const value=$('day').value;const d=await api(value?('/api/sidework/mine?date='+value):'/api/sidework/mine');assignments=d.assignments;render();}catch(e){note(errorText(e),true);}finally{busy=false;$('reload').disabled=false;}}
let justDone=new Set();
function render(){
 const list=$('task-list');list.replaceChildren();list.setAttribute('aria-busy','false');
 const pending=assignments.filter(a=>a.status!=='approved').length;
 const done=assignments.length-pending;
 $('status').textContent=t(`${pending} to do`);
 $('progress').hidden=!assignments.length;
 if(assignments.length){
  const pct=Math.round(done/assignments.length*100);
  $('progress-count').textContent=t(`${done} of ${assignments.length} approved`);
  $('progress-track').setAttribute('aria-valuenow',String(pct));
  $('progress-fill').style.width='0%';
  requestAnimationFrame(()=>{$('progress-fill').style.width=pct+'%';});
 }
 if(!assignments.length){list.append(el('div','empty-card',t('Nothing yet. A checklist appears for a day you work, once a manager assigns you the task.')));justDone.clear();return;}
 assignments.forEach((a,i)=>{
  const card=el('article','task-card'+(a.status==='approved'?' is-done':'')+(justDone.has(a.id)?' just-done':''));
  card.style.setProperty('--i',String(i));
  const grid=el('div','card-grid'),main=el('div'),side=el('div','side-panel');
  const head=el('div','task-head'),titles=el('div');
  titles.append(el('p','task-meta',a.date+' · '+a.section+' · '+slotLabel[a.slot]),el('h3','task-title',a.title));
  head.append(titles,el('span','status-pill '+(a.status==='returned'?'returned':a.status==='approved'?'approved':''),statusLabel[a.status]||a.status));
  main.append(head);
  main.append(el('div','standard-box',a.standard||t('No written standard')));
  main.append(el('p','muted',t('Evidence: ')+(a.evidence_requirement||'—')+' · '+(a.photo_policy==='required'?t('Photo: required'):t('Photo: optional'))));
  if(a.reference_photos.length){main.append(el('p','muted',t('Reference images')));main.append(photos(a.reference_photos));}
  if(a.latest){
   main.append(el('p','',t('Your note: ')+(a.latest.note||'—')));
   if(a.latest.photos.length){main.append(el('p','muted',t('Submitted evidence')));main.append(photos(a.latest.photos));}
   main.append(el('p','muted',t('Version ')+a.latest.version));
   if(a.latest.review){
    const r=a.latest.review;
    main.append(el('div','history-entry',(r.decision==='approved'?t('Approved'):t('Returned'))+(r.reason?' · '+r.reason:'')+' · '+r.reviewer));
   }
  }
  if(a.status==='assigned'||a.status==='submitted'||a.status==='returned'){
   const d=draft(a.id),textarea=el('textarea');textarea.rows=4;textarea.placeholder=t('Add a note for the manager');textarea.value=d.note;textarea.setAttribute('aria-label',t('Note for ')+a.title);
   textarea.oninput=()=>{d.note=textarea.value;};
   const zone=el('label','upload-zone');
   const file=el('input');file.type='file';file.accept='image/*';file.setAttribute('aria-label',t('Add evidence photo'));
   zone.append(el('span','upload-text',a.photo_policy==='required'?t('Add an evidence photo (required)'):t('Add an evidence photo (optional)')),file);
   const thumbs=el('div','photo-thumbs');
   const redraw=()=>{thumbs.replaceChildren();d.photos.forEach((p,i)=>{const box=el('div','thumb');box.append(img(p));const remove=el('button','',t('Remove'));remove.type='button';remove.onclick=()=>{d.photos.splice(i,1);redraw();};box.append(remove);thumbs.append(box);});};
   redraw();
   file.onchange=async()=>{const selected=file.files[0];if(!selected)return;file.disabled=true;try{d.photos.push(await upload(selected));redraw();note(t('Photo uploaded. Add a note and submit.'));}catch(e){note(errorText(e),true);}finally{file.value='';file.disabled=false;}};
   const submit=el('button','primary',a.status==='submitted'?t('Update submission'):a.status==='returned'?t('Redo and submit'):t('Submit evidence'));submit.type='button';
   submit.onclick=async()=>{
    if(busy)return;
    if(a.photo_policy==='required'&&!d.photos.length){note(errorText({message:'photo_required'}),true);return;}
    busy=true;submit.disabled=true;const label=submit.textContent;submit.textContent=t('Submitting…');
    try{await api('/api/sidework/submit',{assignment_id:a.id,version:a.latest?a.latest.version:0,note:textarea.value,photo_ids:d.photos.map(p=>p.id)});drafts.delete(a.id);busy=false;justDone.add(a.id);await load();note(t('Submitted · pending manager review'));}
    catch(e){note(errorText(e),true);}finally{busy=false;submit.disabled=false;submit.textContent=label;}
   };
   side.append(el('label','',t('Note')),textarea,el('label','',t('Evidence photo')),zone,thumbs,submit);
  }else side.append(el('p','muted',a.status==='approved'?t('Completed.'):'—'));
  grid.append(main,side);card.append(grid);list.append(card);
 });
 justDone.clear();
}
$('day').onchange=load;$('reload').onclick=load;$('clear-day').onclick=()=>{$('day').value='';load();};
load();
})();
