(() => {
'use strict';
const root=document.getElementById('reviews-app');
if(!root)return;
const readonly=root.dataset.readonly==='true', zh=document.documentElement.lang==='zh';
const $=id=>document.getElementById(id), t=en=>en;
const slotLabel={opening:t('Opening'),midshift:t('Midshift'),closing:t('Closing')};
const errors={stale_submission:t('This submission was replaced by a newer version. The page was reloaded; your decision was not applied.'),already_reviewed:t('This version was already reviewed. Page reloaded.'),reason_required:t('Enter a reason before returning the task.'),invalid_decision:t('Choose approve or return.'),forbidden:t('You do not have permission for this action.'),not_found:t('The submission no longer exists. Reload the page.'),authentication_required:t('Your session expired. Sign in again.')};
let items=[],busy=false;
const csrf=()=>document.cookie.split('; ').find(r=>r.startsWith('csrftoken='))?.split('=')[1]||'';
async function api(path,payload){const r=await fetch(path,{method:payload?'POST':'GET',headers:payload?{'Content-Type':'application/json','X-CSRFToken':csrf()}:{},body:payload?JSON.stringify(payload):undefined,signal:AbortSignal.timeout(15000)});let d;try{d=await r.json();}catch{throw new Error('network');}if(!r.ok)throw new Error(d.error||'network');return d;}
function el(tag,cls,text){const e=document.createElement(tag);if(cls)e.className=cls;if(text!==undefined)e.textContent=text;return e;}
function note(text,error=false){const n=$('notice');n.hidden=false;n.textContent=text;n.classList.toggle('error',error);n.setAttribute('role',error?'alert':'status');}
function errorText(e){return errors[e.message]||t('The server could not confirm this decision. Reload and retry.');}
function img(photo){const a=el('a');a.href=photo.url;a.target='_blank';a.rel='noopener';const image=el('img');image.src=photo.url;image.alt=photo.name;a.append(image);return a;}
function photos(list){const box=el('div','photo-thumbs');list.forEach(p=>box.append(img(p)));return box;}
function findingText(finding){
 const map={blurry:t('Photo appears blurry'),area_missing:t('Required area not in frame'),dark:t('Photo appears too dark'),unverifiable:t('Cannot judge · insufficient evidence')};
 let text=map[finding.kind]||finding.kind;
 if(finding.note)text+=' · '+finding.note;
 return text;
}
function prescreenBlock(ps){
 const box=el('div','prescreen-box');
 box.append(el('div','prescreen-head',t('Simulated result · advisory')));
 if(ps.status==='completed'){
  if(!ps.findings.length)box.append(el('p','prescreen-ok',t('Mock analysis completed; no issues raised.')));
  else{
   const list=el('ul','prescreen-findings');
   ps.findings.forEach(f=>{
    const row=el('li');
    row.append(el('span','',findingText(f)));
    if(f.photo){const link=el('a','prescreen-photo',t('View photo'));link.href=f.photo_url;link.target='_blank';link.rel='noopener';row.append(link);}
    list.append(row);
   });
   box.append(list);
  }
  if(ps.engine)box.append(el('p','muted prescreen-meta',t(`Source: ${ps.engine} (mock)`)));
 }else{
  const status={off:t('Pre-screen disabled'),missing:t('Pre-screen not generated'),
   pending:t('Pre-screen pending · simulated analysis'),
   failed:t('Pre-screen failed · review manually'),
   superseded:t('Superseded by a newer submission')}[ps.status]||ps.status;
  box.append(el('p','muted prescreen-meta',status));
 }
 return box;
}
async function load(){if(busy)return;busy=true;$('reload').disabled=true;try{const data=await api('/api/sidework/reviews');items=data.items;render();}catch(e){note(errorText(e),true);}finally{busy=false;$('reload').disabled=false;}}
function render(){
 const list=$('review-list');list.replaceChildren();list.setAttribute('aria-busy','false');
 const pending=items.filter(i=>i.latest&&!i.latest.review).length;
 $('status').textContent=t(`${pending} awaiting review`);
 if(!items.length){list.append(el('div','empty-card',t('No submissions yet.')));return;}
 items.forEach(item=>{
  const card=el('article','review-card'),grid=el('div','card-grid'),main=el('div'),side=el('div');
  card.dataset.assignment=item.id;
  main.append(el('h3','',`${item.employee_name||'—'} · ${item.date} · ${item.section} · ${slotLabel[item.slot]}`));
  main.append(el('strong','',item.title));
  const status=item.latest&&item.latest.review?item.latest.review.decision:'submitted';
  main.append(el('span','status-pill '+(status==='returned'?'returned':status==='approved'?'approved':''),status==='approved'?t('Approved'):status==='returned'?t('Returned · redo needed'):t('Submitted · pending manager review')));
  main.append(el('div','standard-box',item.standard||t('No written standard')));
  main.append(el('p','muted',t('Evidence: ')+(item.evidence_requirement||'—')));
  if(item.reference_photos.length){main.append(el('p','muted',t('Reference images')));main.append(photos(item.reference_photos));}
  if(item.latest){
   main.append(el('p','',t('Employee note: ')+(item.latest.note||'—')));
   if(item.latest.photos.length){main.append(el('p','muted',t('Submitted evidence')));main.append(photos(item.latest.photos));}
   main.append(el('p','muted',t('Submission version ')+item.latest.version));
   if(item.latest.prescreen)main.append(prescreenBlock(item.latest.prescreen));
   if(item.latest.review)main.append(el('div','history-entry',t('Review: ')+item.latest.review.decision+(item.latest.review.reason?' · '+item.latest.review.reason:'')+' · '+item.latest.review.reviewer));
  }
  if(!readonly&&item.latest&&!item.latest.review){
   const reason=el('textarea');reason.placeholder=t('Reason for returning (required)');reason.setAttribute('aria-label',t('Reason for returning'));
   const approve=el('button','primary',t('Approve')),ret=el('button','',t('Return with reason'));
   const submit=async decision=>{
    const payload={submission_id:item.latest.id,version:item.latest.version,decision,reason:reason.value};
    try{await api('/api/sidework/review',payload);await load();note(decision==='approved'?t('Approved. The employee can see the result.'):t('Returned. The employee can redo the task.'));}
    catch(e){note(errorText(e),true);if(e.message==='stale_submission'||e.message==='already_reviewed')await load();}
   };
   approve.onclick=()=>submit('approved');ret.onclick=()=>submit('returned');
   const actions=el('div','review-actions');actions.append(reason,approve,ret);side.append(actions);
  }else if(readonly)side.append(el('p','muted',t('Owner access is read-only.')));
  grid.append(main,side);card.append(grid);list.append(card);
 });
}
$('reload').onclick=load;
load().then(()=>{
 const target=new URLSearchParams(location.search).get('assignment');
 if(!target)return;
 const card=document.querySelector(`.review-card[data-assignment="${CSS.escape(target)}"]`);
 if(card){card.classList.add('focus-card');card.scrollIntoView({behavior:'smooth',block:'center'});}
});
})();
