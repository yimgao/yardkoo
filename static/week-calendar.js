(() => {
'use strict';
// Employee week picker: a month calendar that selects the whole week. The hidden
// #week input stays the source of truth, so app.js keeps handling change events.
const app=document.getElementById('app');
if(!app)return;
// Employees get the calendar automatically; manager pages opt in with data-week-calendar.
if(app.dataset.manager==='true'&&app.dataset.weekCalendar!=='true')return;
const input=document.getElementById('week');
if(!input)return;
const startDow=Number(app.dataset.weekStart||0);
const names=['Sun','Mon','Tue','Wed','Thu','Fri','Sat'];
const dt=s=>new Date(s+'T12:00:00Z');
const iso=d=>d.toISOString().slice(0,10);
// The store-local calendar date, not UTC: US evenings must not flip "today".
const todayIso=(()=>{const n=new Date(),pad=v=>String(v).padStart(2,'0');return `${n.getFullYear()}-${pad(n.getMonth()+1)}-${pad(n.getDate())}`;})();
const field=input.parentElement, label=field.querySelector('label');

input.style.display='none';
field.classList.add('week-picker-field');
const btn=document.createElement('button');
btn.type='button';btn.id='week-open';btn.className='wc-open';
btn.setAttribute('aria-haspopup','dialog');btn.setAttribute('aria-expanded','false');
btn.textContent='Open calendar';
label.htmlFor='week-open';
input.after(btn);
new MutationObserver(()=>{btn.disabled=input.disabled;}).observe(input,{attributes:true,attributeFilter:['disabled']});
btn.disabled=input.disabled;

const pop=document.createElement('div');
pop.id='week-calendar';pop.className='week-calendar';pop.hidden=true;
pop.setAttribute('role','dialog');pop.setAttribute('aria-label','Choose a week');
field.append(pop);

let view=null;
const monthStart=d=>{const x=new Date(d);x.setUTCDate(1);return x;};
function weekStartOf(day){const d=dt(day);const back=((d.getUTCDay()+6)%7-startDow+7)%7;d.setUTCDate(d.getUTCDate()-back);return d;}

function choose(day){
 const start=weekStartOf(day);
 input.value=iso(start);
 input.dispatchEvent(new Event('change'));
 close(true);
}

function render(focus){
 pop.replaceChildren();
 const selected=input.value?weekStartOf(input.value):null;
 const head=document.createElement('div');head.className='wc-head';
 const prev=document.createElement('button');prev.type='button';prev.textContent='‹';prev.setAttribute('aria-label','Previous month');
 const next=document.createElement('button');next.type='button';next.textContent='›';next.setAttribute('aria-label','Next month');
 const title=document.createElement('strong');
 title.textContent=view.toLocaleDateString('en-US',{month:'long',year:'numeric',timeZone:'UTC'});
 prev.onclick=()=>{view=new Date(Date.UTC(view.getUTCFullYear(),view.getUTCMonth()-1,1));render('prev');};
 next.onclick=()=>{view=new Date(Date.UTC(view.getUTCFullYear(),view.getUTCMonth()+1,1));render('next');};
 head.append(prev,title,next);
 pop.append(head);

 const grid=document.createElement('div');grid.className='wc-grid';grid.setAttribute('role','grid');
 for(let i=0;i<7;i++){
  const jsDay=((startDow+i)%7+1)%7;
  const h=document.createElement('div');h.className='wc-dow';h.textContent=names[jsDay];h.setAttribute('role','columnheader');
  grid.append(h);
 }
 const first=monthStart(view);
 const firstJsDay=((startDow+1)%7);
 const offset=(first.getUTCDay()-firstJsDay+7)%7;
 const gridStart=new Date(first);gridStart.setUTCDate(1-offset);
 let focusCell=null;
 for(let n=0;n<42;n++){
  const d=new Date(gridStart);d.setUTCDate(gridStart.getUTCDate()+n);
  const day=iso(d);
  const b=document.createElement('button');b.type='button';b.className='wc-day';
  b.textContent=String(d.getUTCDate());
  b.setAttribute('aria-label',d.toLocaleDateString('en-US',{weekday:'long',month:'long',day:'numeric',year:'numeric',timeZone:'UTC'}));
  if(d.getUTCMonth()!==view.getUTCMonth())b.classList.add('other');
  if(day===todayIso)b.classList.add('today');
  if(selected){const diff=(d-selected)/86400000;if(diff>=0&&diff<7)b.classList.add('in-week');}
  b.onclick=()=>choose(day);
  if(!focusCell&&selected&&b.classList.contains('in-week'))focusCell=b;
  grid.append(b);
 }
 pop.append(grid);
 const note=document.createElement('p');note.className='wc-note';note.textContent='Click any day to show its whole week.';
 pop.append(note);
 if(focus==='prev')prev.focus();else if(focus==='next')next.focus();
 else (focusCell||grid.querySelector('.wc-day:not(.other)')).focus();
}

function open(){
 const base=input.value?dt(input.value):dt(todayIso);
 view=monthStart(base);
 pop.hidden=false;btn.setAttribute('aria-expanded','true');
 render();
}
function close(returnFocus){
 pop.hidden=true;btn.setAttribute('aria-expanded','false');
 if(returnFocus)btn.focus();
}
btn.onclick=()=>{if(pop.hidden)open();else close(true);};
document.addEventListener('pointerdown',e=>{if(!pop.hidden&&!field.contains(e.target))close(false);});
pop.addEventListener('keydown',e=>{if(e.key==='Escape'){e.preventDefault();close(true);}});
})();
