(() => {
'use strict';
const root=document.getElementById('accounts-app');
if(!root)return;
const $=id=>document.getElementById(id), t=en=>en;
const owner=root.dataset.role==='Owner';
const errors={invalid_username:t('Use 3–30 letters, numbers, dots, dashes or underscores.'),username_taken:t('That username is already in use. Choose another.'),weak_password:t('The password must be at least 10 characters.'),invalid_name:t('Enter a first and last name, up to 60 characters each.'),invalid_request:t('Nothing to save.'),not_found:t('That account is no longer available. Reload the list.'),deactivate_first:t('Deactivate the account before deleting it.'),has_history:t('This account has shifts, submissions or activity on record, so it cannot be deleted. It stays deactivated.'),forbidden:t('You do not have permission to make this change.'),authentication_required:t('Your session expired. Sign in again.')};
let accounts=[],busy=false,editing=null;
const csrf=()=>document.cookie.split('; ').find(r=>r.startsWith('csrftoken='))?.split('=')[1]||'';
async function api(path,payload){const r=await fetch(path,{method:payload?'POST':'GET',headers:payload?{'Content-Type':'application/json','X-CSRFToken':csrf()}:{},body:payload?JSON.stringify(payload):undefined,signal:AbortSignal.timeout(15000)});let d;try{d=await r.json();}catch{throw new Error('network');}if(!r.ok)throw new Error(d.error||'network');return d;}
function el(tag,cls,text){const e=document.createElement(tag);if(cls)e.className=cls;if(text!==undefined)e.textContent=text;return e;}
function note(text,error=false){const n=$('notice');n.hidden=!text;n.textContent=text||'';n.classList.toggle('error',error);n.setAttribute('role',error?'alert':'status');}
function errorText(e){return errors[e.message]||t('The server could not confirm this change. Reload the list and check again.');}
function lock(value){busy=value;root.querySelectorAll('input,button,select').forEach(n=>n.disabled=value);}
async function load(){if(busy)return;lock(true);try{const d=await api('/api/accounts');accounts=d.employees;render();}catch(e){note(errorText(e),true);}finally{lock(false);}}
async function run(payload,done){if(busy)return;lock(true);try{await api('/api/accounts',payload);note(done);editing=null;}catch(err){note(errorText(err),true);}finally{lock(false);await load();}}
function field(label,input){const f=el('label','avail-field account-field');f.append(el('span','',label),input);return f;}
function editor(a){
 const box=el('form','account-edit');box.noValidate=true;
 const first=el('input');first.value=a.first_name;first.maxLength=60;first.required=true;
 const last=el('input');last.value=a.last_name;last.maxLength=60;last.required=true;
 const user=el('input');user.value=a.username;user.maxLength=30;user.required=true;
 const pass=el('input');pass.type='password';pass.minLength=10;pass.autocomplete='new-password';
 const save=el('button','primary',t('Save details'));save.type='submit';
 box.append(field(t('First name'),first),field(t('Last name'),last),field(t('Username'),user),save);
 box.onsubmit=e=>{e.preventDefault();run({action:'update',id:a.id,first_name:first.value,last_name:last.value,username:user.value.trim()},t('Details saved.'));};
 const reset=el('form','account-edit account-reset');reset.noValidate=true;
 reset.append(field(t('New password'),pass));
 const go=el('button','',t('Reset password'));go.type='submit';
 reset.append(go,el('small','muted',t('Ends their current sign-ins. Give them the new password.')));
 reset.onsubmit=e=>{e.preventDefault();if(pass.value.length<10){note(errors.weak_password,true);return;}run({action:'reset_password',id:a.id,password:pass.value},t(`Password reset for ${a.username}. Give them the new password.`));};
 return [box,reset];
}
function render(){
 const list=$('account-list');list.replaceChildren();list.setAttribute('aria-busy','false');
 const active=accounts.filter(e=>e.active).length;
 $('status').textContent=t(`${active} active`);
 if(!accounts.length){list.append(el('div','empty-card',t('No accounts yet. Add the first one above.')));return;}
 accounts.forEach(a=>{
  const card=el('div','employee-row'+(a.active?'':' is-inactive'));
  const info=el('div');
  info.append(el('strong','',`${a.first_name} ${a.last_name}`),el('div','muted',`@${a.username} · ${a.role}`));
  const pill=el('span','status-pill '+(a.active?'approved':'returned'),a.active?t('Active'):t('Deactivated'));
  const edit=el('button','',editing===a.id?t('Close'):t('Edit'));edit.type='button';
  edit.onclick=()=>{editing=editing===a.id?null:a.id;render();};
  const toggle=el('button','',a.active?t('Deactivate'):t('Reactivate'));toggle.type='button';
  toggle.onclick=()=>{editing=null;run({action:'set_active',id:a.id,active:!a.active},a.active?t('Account deactivated. It can no longer sign in.'):t('Account reactivated.'));};
  const actions=el('div','account-actions');actions.append(edit,toggle);
  if(!a.active){const del=el('button','danger',t('Delete'));del.type='button';
   del.onclick=()=>{if(!window.confirm(t(`Delete ${a.username} permanently? This cannot be undone.`)))return;editing=null;run({action:'delete',id:a.id},t('Account deleted.'));};
   actions.append(del);}
  card.append(info,pill,actions);
  if(editing===a.id){const panel=el('div','account-panel');panel.append(...editor(a));card.append(panel);}
  list.append(card);
 });
}
if(owner)$('acc-role-field').hidden=false;
$('account-form').onsubmit=async e=>{
 e.preventDefault();if(busy)return;
 const payload={action:'create',first_name:$('acc-first').value,last_name:$('acc-last').value,username:$('acc-username').value.trim(),password:$('acc-password').value};
 if(owner)payload.role=$('acc-role').value;
 lock(true);
 try{
  const created=await api('/api/accounts',payload);
  $('account-form').reset();
  note(t(`Created ${created.username}. Give the username and first password to them.`));
 }catch(err){note(errorText(err),true);}
 finally{lock(false);await load();}
};
load();
})();
