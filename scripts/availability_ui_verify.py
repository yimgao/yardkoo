"""Real Chromium checks. Destructively resets ONLY data/ui-test.sqlite3 availability.
Run the isolated server on 8766 first; never point at production.
"""
import os
import sys
import json
import re
from pathlib import Path
from datetime import datetime, timezone, date, timedelta
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
os.environ['DJANGO_SETTINGS_MODULE']='yardkoo.settings'
os.environ['YARDKOO_DB']=str(ROOT/'data/ui-test.sqlite3')
# Single-threaded test fixture ORM between sync browser calls only.
os.environ['DJANGO_ALLOW_ASYNC_UNSAFE']='true'
import django
django.setup()
from django.conf import settings
from django.test import Client
from schedule.models import Account, Availability, Schedule, Shift, Audit
from schedule.availability import next_week
from playwright.sync_api import sync_playwright, expect
assert Path(settings.DATABASES['default']['NAME'])==ROOT/'data/ui-test.sqlite3'
BASE='http://127.0.0.1:8766'
OUT=ROOT/'test-results/availability'
OUT.mkdir(parents=True,exist_ok=True)
Availability.objects.all().delete()
Audit.objects.filter(action='availability_save').delete()
Account.objects.all().update(language='en')
WEEK=str(next_week())
results=[]; shots=[]; errors=[]
def record(name):
 results.append({'check':name,'result':'PASS'}); print('PASS',name,flush=True)
def api(page,path,payload=None):
 return page.evaluate('''async ({path,payload})=>{const token=document.cookie.split('; ').find(x=>x.startsWith('csrftoken='))?.split('=')[1];const r=await fetch(path,{method:payload?'POST':'GET',headers:payload?{'Content-Type':'application/json','X-CSRFToken':token}:{},body:payload?JSON.stringify(payload):undefined});return {status:r.status,data:await r.json()};}''',{'path':path,'payload':payload})
def login(browser,name):
 context=browser.new_context(viewport={'width':1440,'height':1000})
 # Use existing Django session auth; first-stage script separately exercises password login.
 client=Client(); client.force_login(Account.objects.get(username=name+'.demo'))
 context.add_cookies([{'name':settings.SESSION_COOKIE_NAME,'value':client.cookies[settings.SESSION_COOKIE_NAME].value,'url':BASE}])
 page=context.new_page(); page.on('pageerror',lambda e:errors.append(str(e)))
 if name in ('manager','owner'):
  page.goto(BASE+'/'); expect(page.locator('#schedule-view')).to_have_attribute('aria-busy','false')
 else:
  page.goto(BASE+'/my-availability/'); expect(page.locator('.avail-day-tile')).to_have_count(7)
 return context,page
def save(page):
 page.locator('#availability-save').click(); expect(page.locator('#availability-notice')).to_contain_text('Availability saved')

def unlock(employee=None, week=None):
    """Manager reset between employee saves: one submission locks the week."""
    c=Client(); c.force_login(Account.objects.get(username='manager.demo'))
    r=c.post('/api/availability/reset',
             json.dumps({'employee': employee or alex, 'week': week or WEEK}),
             content_type='application/json')
    assert r.status_code==200, r.content
def select_week(page):
 _prefix=__import__('datetime').datetime.strptime(WEEK,'%Y-%m-%d').strftime('%b ')+str(int(WEEK.split('-')[2]))+', '+WEEK.split('-')[0]
 page.wait_for_function("() => document.getElementById('schedule-view')?.getAttribute('aria-busy') === 'false'")
 for _ in range(5):
  page.locator('#week').fill(WEEK); page.locator('#week').dispatch_event('change')
  try:
   expect(page.locator('#range')).to_contain_text(_prefix,timeout=4000); break
  except AssertionError: continue
 expect(page.locator('#schedule-view')).to_have_attribute('aria-busy','false')
def read_context(page,employee,day):
 # Phase 7: select the cell (its shift if already filled) to read availability inline.
 cell=page.locator(f'td[data-emp="{employee}"][data-day="{day}"]')
 target=cell.locator('.shift')
 if not target.count(): target=cell.locator('.cell-add')
 target.first.click()
 expect(page.locator('#availability-reference')).not_to_be_empty()
def snapshot():
 return {'schedules':list(Schedule.objects.order_by('pk').values()),'shifts':list(Shift.objects.order_by('pk').values())}
def capture(page,name,panel=False):
 assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),name
 if panel:page.locator('#availability-panel').screenshot(path=str(OUT/(name+'.png')))
 else:page.screenshot(path=str(OUT/(name+'.png')),full_page=True)
 shots.append(name+'.png')

def pick(page, idx):
    """Select a day in the week calendar; only the selected day has an editor."""
    page.locator('.avail-day-tile').nth(idx).click()

def custom(page, idx, start=None, end=None):
    """Select the day, open its Custom panel if closed, then fill the given times."""
    pick(page, idx)
    if not page.locator(f'#availability-start-{idx}').count():
        page.locator('#availability-editor .avail-chip', has_text='Custom').click()
    if start: page.locator(f'#availability-start-{idx}').fill(start)
    if end: page.locator(f'#availability-end-{idx}').fill(end)

def times(page, idx):
    """The day tile's summary label: read-only, works on a locked week too."""
    return page.locator('.avail-day-tile').nth(idx)

with sync_playwright() as p:
 browser=p.chromium.launch()
 mc,m=login(browser,'manager'); ac,a=login(browser,'alex'); sc,s=login(browser,'sam'); oc,o=login(browser,'owner')
 alex=Account.objects.get(username='alex.demo').pk; sam=Account.objects.get(username='sam.demo').pk
 expect(a.locator('#availability-save')).to_be_enabled(); expect(s.locator('#availability-save')).to_be_enabled()
 assert a.locator('.avail-day-tile:not(.has-time)').count()==7
 # Ensure both a draft and a published schedule exist before all availability writes.
 r={'employee':alex,'date':WEEK,'start':'08:00','end':'12:00','kind':'custom'}
 current=api(m,'/api/schedule?week='+WEEK)['data']
 assert current['status']!='published','Use clean isolated test database'
 assert api(m,'/api/schedule',{'week':WEEK,'version':current['version'],'rows':[r]})['status']==200
 assert Shift.objects.exists(),'Run phase-one ui_verify.py first to seed a publication'
 before=snapshot(); record('Blank dates show Not provided; draft and publication baseline captured')
 custom(a,0,'09:00','17:00');save(a)
 a.reload();expect(times(a,0)).to_have_attribute('aria-label',re.compile('09:00 – 17:00'))
 record('Employee saves and refreshes persisted next-week interval')
 DAY2=str(date.fromisoformat(WEEK)+timedelta(days=1))
 select_week(m);read_context(m,alex,WEEK);expect(m.locator('#availability-reference')).to_contain_text('09:00 – 17:00')
 select_week(o);read_context(o,alex,WEEK);expect(o.locator('#availability-reference')).to_contain_text('09:00 – 17:00')
 assert api(m,'/api/availability',{'week':WEEK,'version':1,'rows':[]})['status']==403
 record('Manager and Owner read availability from the grid; manager cannot write')
 expect(times(s,0)).to_have_attribute('aria-label',re.compile('Not provided'))
 assert api(s,f'/api/availability?week={WEEK}&employee={alex}')['status']==403
 assert api(a,f'/api/availability?week={WEEK}&employee={sam}')['status']==403
 assert api(s,'/api/availability',{'employee':alex,'week':WEEK,'version':1,'rows':[]})['status']==403
 custom(s,1,'11:00','15:00');save(s)
 a.reload();expect(times(a,1)).to_have_attribute('aria-label',re.compile('Not provided'))
 record('Two employee accounts isolated for UI and direct API reads/writes')
 unlock()
 a.reload()
 custom(a,0,None,'08:00');a.locator('#availability-save').click();expect(a.locator('#availability-notice')).to_contain_text('Save failed');expect(a.locator('#availability-end-0')).to_have_value('08:00')
 assert api(a,'/api/availability')['data']['rows'][0]['end']=='17:00'
 capture(a,'employee-invalid-en-desktop',True)
 custom(a,0,None,'18:00');save(a);select_week(m);read_context(m,alex,WEEK);expect(m.locator('#availability-reference')).to_contain_text('09:00 – 18:00')
 record('Server rejects invalid time, retains inputs and prior saved data; correction is readable by manager')
 unlock()
 a.reload()
 custom(a,0,'10:00');a.route('**/api/availability',lambda r:r.abort());a.locator('#availability-save').click();expect(a.locator('#availability-notice')).to_contain_text('Save failed');expect(times(a,0)).to_have_attribute('aria-label',re.compile('10:00 – 18:00'));a.unroute('**/api/availability');save(a)
 record('Network failure preserves input and retry succeeds')
 unlock()
 a.reload()
 pick(a,0);a.locator('#availability-editor .avail-clear').click();save(a);a.reload();expect(times(a,0)).to_have_attribute('aria-label',re.compile('Not provided'));select_week(m);read_context(m,alex,WEEK);expect(m.locator('#availability-reference')).to_contain_text('Cannot work')
 record('Clear persists after refresh and manager reads Not provided')
 unlock()
 a.route('**/api/availability',lambda r:r.abort());a.locator('#availability-reload').click();expect(a.locator('#availability-notice')).to_contain_text('could not confirm');a.unroute('**/api/availability');a.locator('#availability-reload').click();expect(a.locator('#availability-save')).to_be_enabled()
 m.route('**/api/availability?*',lambda r:r.abort());select_week(m);read_context(m,alex,WEEK);expect(m.locator('#availability-reference')).to_contain_text('confirm');m.unroute('**/api/availability?*');select_week(m);read_context(m,alex,WEEK);expect(m.locator('#availability-reference')).to_contain_text('Cannot work')
 record('Read failure distinct from empty availability, recoverable by reload')
 # Restore useful visual fixture then exercise a real two-session optimistic conflict.
 unlock()
 a.reload()
 custom(a,0,'09:00','17:00');save(a)
 # One submission per week: the employee page is read-only until a manager resets it.
 a.reload();expect(a.locator('#availability-range')).to_contain_text('submitted');expect(a.locator('#availability-save')).to_be_disabled()
 m.goto(BASE+'/availability/');m.locator('#next').click()
 _wk=__import__('datetime').datetime.strptime(WEEK,'%Y-%m-%d')
 expect(m.locator('#range')).to_contain_text(f"{_wk:%b} {_wk.day}, {_wk:%Y}")
 board_row=m.locator('#availability-board tr',has_text='Alex Rivera')
 expect(board_row).to_contain_text('Locked')
 m.once('dialog',lambda d:d.accept())
 board_row.get_by_role('button',name='Reset').click()
 expect(m.locator('#notice')).to_contain_text('Unlocked')
 a.reload();expect(a.locator('#availability-range')).not_to_contain_text('submitted');expect(a.locator('#availability-save')).to_be_enabled()
 record('Employee week locks after submit; manager reset unlocks it from the board')
 m.goto(BASE+'/')
 ac2,a2=login(browser,'alex');expect(times(a2,0)).to_have_attribute('aria-label',re.compile('09:00 – 17:00'))
 # The second session fills its edit first; then a's submit locks the week.
 custom(a2,0,None,'19:00')
 custom(a,0,'10:00');save(a)
 # Under the one-submission policy the late save is refused as locked (the
 # manager reset between submissions ends the old stale-version race).
 a2.locator('#availability-save').click();expect(a2.locator('#availability-notice')).to_contain_text('locked');expect(a2.locator('#availability-end-0')).to_have_value('19:00');ac2.close()
 record('Late second-session submit is refused as locked without losing local input')
 for language in ['en','zh']:
  Account.objects.filter(pk__in=[alex,Account.objects.get(username='manager.demo').pk]).update(language=language)
  m.set_viewport_size({'width':1440,'height':1000})
  a.set_viewport_size({'width':1440,'height':1000})
  a.reload();m.reload();select_week(m);read_context(m,alex,WEEK);expect(m.locator('#availability-reference')).to_contain_text('10:00 – 17:00')
  expect(times(a,0)).to_have_attribute('aria-label',re.compile('10:00 – 17:00'))
  assert a.locator('.avail-day-tile:not(.has-time)').count()==6
  for width,height,device in [(1440,1000,'desktop'),(1024,900,'ipad'),(390,844,'mobile')]:
   a.set_viewport_size({'width':width,'height':height});m.set_viewport_size({'width':width,'height':height})
   capture(a,f'employee-{language}-{device}',True);capture(m,f'manager-{language}-{device}')
   if device=='mobile':
    a.locator('#availability-days').scroll_into_view_if_needed()
    a.screenshot(path=str(OUT/f'employee-{language}-mobile-viewport.png'));shots.append(f'employee-{language}-mobile-viewport.png')
  record(language+' desktop/iPad/mobile form and manager week table rendered without page overflow')
 assert snapshot()==before
 record('Every Schedule and Shift field unchanged across create/update/clear/errors')
 audits=list(Audit.objects.filter(action='availability_save').order_by('pk').values())
 assert len(audits)>=6
 assert not errors,errors
 record('Availability operation records exist; zero JavaScript page errors')
 browser.close()
(OUT/'results.json').write_text(json.dumps({'run_at':datetime.now(timezone.utc).isoformat(),'checks':results,'screenshots':shots,'js_errors':errors,'availability_audits':len(audits)},indent=2,ensure_ascii=False))
print(f'{len(results)} checks PASS; {len(shots)} screenshots')
