(() => {
'use strict';
const root=document.getElementById('reminders-app');
if(!root)return;
const zh=document.documentElement.lang==='zh';
const $=id=>document.getElementById(id), t=en=>en;
const errors={not_found:t('This reminder no longer exists. Reload the page.'),forbidden:t('You do not have permission for this action.'),authentication_required:t('Your session expired. Sign in again.')};
let items=[],busy=false;
const csrf=()=>document.cookie.split('; ').find(r=>r.startsWith('csrftoken='))?.split('=')[1]||'';
async function api(path,payload){const r=await fetch(path,{method:payload?'POST':'GET',headers:payload?{'Content-Type':'application/json','X-CSRFToken':csrf()}:{},body:payload?JSON.stringify(payload):undefined,signal:AbortSignal.timeout(15000)});let d;try{d=await r.json();}catch{throw new Error('network');}if(!r.ok)throw new Error(d.error||'network');return d;}
function el(tag,cls,text){const e=document.createElement(tag);if(cls)e.className=cls;if(text!==undefined)e.textContent=text;return e;}
function note(text,error=false){const n=$('notice');n.hidden=false;n.textContent=text;n.classList.toggle('error',error);n.setAttribute('role',error?'alert':'status');}
function errorText(e){return errors[e.message]||t('The server could not confirm this action. Reload and retry.');}
function when(iso){return new Date(iso).toLocaleString(zh?'zh-CN':'en-US',{dateStyle:'medium',timeStyle:'short'});}
async function load(){
 if(busy)return;busy=true;$('reload').disabled=true;
 try{const d=await api('/api/reminders');items=d.items;render();}
 catch(e){note(errorText(e),true);}
 finally{busy=false;$('reload').disabled=false;}
}
function render(){
 const box=$('reminder-list');box.replaceChildren();box.setAttribute('aria-busy','false');
 const unread=items.filter(i=>!i.read_at).length;
 $('status').textContent=t(`${unread} unread`);
 if(!items.length){box.append(el('div','empty-card',t('No reminders yet.')));return;}
 items.forEach(item=>{
  const card=el('article','reminder-item'+(item.read_at?'':' unread'));
  card.append(el('div','todo-label',item.label));
  card.append(el('div','reminder-meta',t('From ')+item.sender+' · '+when(item.created_at)));
  card.append(el('span','status-pill '+(item.read_at?'approved':'unassigned'),item.read_at?t('Read'):t('Unread')));
  const actions=el('div','review-actions');
  const open=el('a','todo-link',t('Open record'));open.href=item.link||'#';
  if(item.link)actions.append(open);
  if(!item.read_at){
   const btn=el('button','primary',t('Mark read'));btn.type='button';
   btn.onclick=async()=>{
    if(busy)return;busy=true;btn.disabled=true;
    try{
     await api('/api/reminders/read',{id:item.id});
     busy=false;await load();
     note(t('Marked read. The item itself is resolved by real actions.'));
    }catch(e){note(errorText(e),true);}
    finally{busy=false;btn.disabled=false;}
   };
   actions.append(btn);
  }
  card.append(actions);box.append(card);
 });
}
$('reload').onclick=load;
load();
})();
