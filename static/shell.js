const toggle=document.getElementById('menu-toggle'), sidebar=document.getElementById('sidebar'), scrim=document.getElementById('scrim');
const accountBtn=document.getElementById('account-button'), accountMenu=document.getElementById('account-menu');
function menu(open){sidebar.classList.toggle('open',open);toggle.setAttribute('aria-expanded',String(open));scrim.hidden=!open; if(open) sidebar.querySelector('a').focus();else toggle.focus();}
function account(open){
 if(!accountBtn||!accountMenu)return;
 accountMenu.hidden=!open;
 accountBtn.setAttribute('aria-expanded',String(open));
 if(open){const first=accountMenu.querySelector('a,button');first&&first.focus();}
 else accountBtn.focus();
}
toggle?.addEventListener('click',()=>menu(toggle.getAttribute('aria-expanded')!=='true'));
scrim?.addEventListener('click',()=>menu(false));
accountBtn?.addEventListener('click',()=>account(accountBtn.getAttribute('aria-expanded')!=='true'));
accountBtn?.addEventListener('keydown',e=>{if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();account(true);}});
accountMenu?.addEventListener('keydown',e=>{
 if(e.key==='Tab'){
  const items=[...accountMenu.querySelectorAll('a,button')];
  if(!items.length)return;
  const first=items[0],last=items[items.length-1];
  if(e.shiftKey&&document.activeElement===first){e.preventDefault();last.focus();}
  else if(!e.shiftKey&&document.activeElement===last){e.preventDefault();first.focus();}
 }
});
accountMenu?.addEventListener('click',e=>{if(e.target.closest('a,button'))account(false);});
document.addEventListener('click',e=>{
 if(accountBtn?.getAttribute('aria-expanded')==='true'&&!e.target.closest('.sidebar-bottom'))account(false);
});
document.addEventListener('keydown',e=>{
 if(e.key==='Escape'){
  if(accountBtn?.getAttribute('aria-expanded')==='true')account(false);
  else if(toggle?.getAttribute('aria-expanded')==='true')menu(false);
 }
});
