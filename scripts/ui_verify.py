"""Real Chromium end-to-end checks against an explicitly isolated local UI database.
Start isolated server as described in README, then: uv run python scripts/ui_verify.py
Never point this at a live database/server.
"""
import os
import sys
import json
from pathlib import Path
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
# Playwright's sync facade runs an event loop. This single-threaded fixture
# harness performs blocking ORM reads only between browser calls, never concurrently.
# This override is confined to this test process, not the running application.
os.environ['DJANGO_ALLOW_ASYNC_UNSAFE'] = 'true'
os.environ['DJANGO_SETTINGS_MODULE'] = 'yardkoo.settings'
os.environ['YARDKOO_DB'] = str(ROOT / 'data/ui-test.sqlite3')
import django
django.setup()
from django.conf import settings
from schedule.models import (Account, Assignment, AssignmentRun, Audit, DaySections, Photo,
                             Review, Schedule, Shift, SideworkSection, Submission, TaskTemplate)
from playwright.sync_api import sync_playwright, expect

assert Path(settings.DATABASES['default']['NAME']) == ROOT / 'data/ui-test.sqlite3'
# Explicit isolated-fixture reset, never the demo database.
# Sidework rows (including pre-screens) reference protected schedules, so clear them first.
from schedule.models import Prescreen
Prescreen.objects.all().delete()
Review.objects.all().delete()
Photo.objects.all().delete()
Submission.objects.all().delete()
Assignment.objects.all().delete()
AssignmentRun.objects.all().delete()
DaySections.objects.all().delete()
TaskTemplate.objects.all().delete()
SideworkSection.objects.all().delete()
Shift.objects.all().delete()
Audit.objects.all().delete()
Schedule.objects.all().delete()
Account.objects.all().update(language='en')
Account.objects.filter(username='alex.demo').update(first_name='Alex',last_name='Rivera')
OUT = ROOT / 'test-results'
OUT.mkdir(exist_ok=True)
BASE = 'http://127.0.0.1:8766'
WEEK = '2030-01-07'
results = []
shots = []
js_errors = []

def set_week(page, value):
    """Set #week, fire change, and verify the RENDERED week actually moved.

    The input value alone proves nothing: the app's busy guard used to swallow a
    change racing the initial load, leaving the value set but the grid on the
    old week. #range only shows the target week once its render completed.
    """
    from datetime import datetime as _dt
    prefix = _dt.strptime(value, "%Y-%m-%d").strftime("%b ") + str(int(value.split("-")[2])) + ", " + value.split("-")[0]
    page.wait_for_function("() => { const i = document.getElementById('week'); return !!i && i.onchange !== null; }")
    page.wait_for_function("() => document.getElementById('schedule-view')?.getAttribute('aria-busy') === 'false'")
    fire = lambda: page.evaluate(
        "(v)=>{const i=document.getElementById('week');i.value=v;i.dispatchEvent(new Event('change'))}", value)
    for _ in range(5):
        fire()
        try:
            expect(page.locator('#range')).to_contain_text(prefix, timeout=4000)
            break
        except AssertionError:
            continue
    expect(page.locator('#schedule-view')).to_have_attribute('aria-busy','false')

def record(name):
    results.append({'check': name, 'result': 'PASS'})
    print('PASS', name, flush=True)

def endpoint(page, path, payload=None):
    return page.evaluate('''async ({path,payload}) => {
      const token=document.cookie.split('; ').find(r=>r.startsWith('csrftoken='))?.split('=')[1];
      const response=await fetch(path,{method:payload?'POST':'GET',headers:payload?{'Content-Type':'application/json','X-CSRFToken':token}:{},body:payload?JSON.stringify(payload):undefined});
      return {status:response.status,data:await response.json()};
    }''', {'path':path,'payload':payload})

def loaded(page):
    expect(page.locator('#schedule-view')).to_have_attribute('aria-busy','false')
    expect(page.locator('#reload')).to_be_enabled()

def go_week(page, week=WEEK):
    set_week(page, week)
    expect(page.locator('#range')).to_contain_text('2030')
    loaded(page)

def screenshot(page, name):
    loaded(page)
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), name+' horizontal page overflow'
    page.screenshot(path=str(OUT/f'{name}.png'), full_page=True)
    shots.append(name+'.png')

def login(browser, name):
    context=browser.new_context(viewport={'width':1440,'height':1000})
    page=context.new_page()
    page.on('pageerror',lambda e: js_errors.append(str(e)))
    page.goto(BASE+'/login/')
    page.locator('#username').fill(name+'.demo')
    page.locator('#password').fill('Yardkoo-demo-2026!')
    page.get_by_role('button',name='Sign in').click()
    # Phase 4: Owner signs in to Overview; Manager and Employee keep their default pages.
    if name=='owner':
        expect(page).to_have_url(BASE+'/overview/')
        expect(page.locator('#overview-app')).to_be_visible()
        page.goto(BASE+'/')
    else:
        expect(page).to_have_url(BASE+'/')
    loaded(page)
    return context,page

with sync_playwright() as p:
    browser=p.chromium.launch()
    mc,m=login(browser,'manager')
    ac,a=login(browser,'alex')
    sc,s=login(browser,'sam')
    oc,o=login(browser,'owner')
    assert o.locator('#schedule-view').is_visible()
    record('Owner signs in to Overview then reaches the schedule workspace; Manager lands in schedule workspace; employees land in My schedule')
    go_week(m)
    alex=Account.objects.get(username='alex.demo').pk
    # Phase 7: click the empty cell, pick Custom times, add the draft shift.
    m.locator(f'td[data-emp="{alex}"][data-day="{WEEK}"]').locator('.cell-add').click()
    expect(m.locator('#cell-menu')).to_be_visible()
    m.locator('#cell-menu button',has_text='Custom times').click()
    m.locator('#cell-menu input[type="time"]').nth(0).fill('09:00')
    m.locator('#cell-menu input[type="time"]').nth(1).fill('17:00')
    m.locator('#cell-menu button',has_text='Add to draft').click()
    expect(m.locator('#status')).to_have_text('Unsaved changes')
    # Simulated failed save preserves local draft; then recover over real network.
    m.route('**/api/schedule',lambda route: route.abort())
    m.locator('#save').click()
    expect(m.locator('#notice')).to_contain_text('Save failed')
    expect(m.locator('#status')).to_have_text('Unsaved changes')
    screenshot(m,'manager-save-failed-en-desktop')
    m.unroute('**/api/schedule')
    m.locator('#save').click()
    expect(m.locator('#grid-hint')).to_contain_text('Draft saved')
    m.reload(); loaded(m); go_week(m)
    expect(m.locator('#status')).to_have_text('Draft saved')
    expect(m.locator('.desktop-schedule')).to_contain_text('09:00 – 17:00')
    record('Manager UI creates shift, failed save retains input, retry saves; browser reload reads persisted draft')
    for page in (a,s):
        go_week(page)
        expect(page.locator('#schedule-view')).to_contain_text('No published shift this week')
        assert endpoint(page,'/api/shifts?week='+WEEK)['data']['rows']==[]
    record('Both independently logged-in employees see no draft before publication')
    screenshot(m,'manager-draft-en-desktop')
    m.locator('#check').click()
    expect(m.locator('#review')).to_be_visible()
    expect(m.locator('#review-rows')).to_contain_text('Alex Rivera')
    screenshot(m,'manager-review-en-desktop')
    m.locator('#publish').click()
    expect(m.locator('#status')).to_have_text('Published')
    expect(m.locator('.desktop-schedule')).to_contain_text('Published')
    m.locator('#audit-panel').evaluate('(e)=>e.open=true')
    expect(m.locator('#audit')).to_contain_text('Publish · Published')
    for page in (a,s):
        page.locator('#reload').click(); loaded(page)
    expect(a.locator('#schedule-view')).to_contain_text('09:00 – 17:00')
    expect(s.locator('#schedule-view')).to_contain_text('No published shift this week')
    record('Explicit review and publication; Alex reads own official shift, Sam remains empty; publisher/time/activity visible')
    sid=endpoint(a,'/api/shifts?week='+WEEK)['data']['rows'][0]['id']
    assert endpoint(s,f'/api/shifts/{sid}')['status']==404
    assert endpoint(a,f'/api/shifts?week={WEEK}&employee={Account.objects.get(username="sam.demo").pk}')['status']==403
    for page in (a,s):
        for path,body in [('/api/schedule?week='+WEEK,None),('/api/audit?week='+WEEK,None),('/api/check',{'week':WEEK,'version':1}),('/api/publish',{'week':WEEK,'version':1,'confirmed':True}),('/api/schedule',{'week':WEEK,'version':1,'rows':[]})]:
            assert endpoint(page,path,body)['status']==403
    record('Employee direct foreign record and manager API reads/writes are refused server-side')
    assert endpoint(m,'/api/publish',{'week':WEEK,'version':1,'confirmed':True})['data']['result']=='already_published'
    assert Shift.objects.filter(schedule__week=WEEK).count()==1
    assert Audit.objects.filter(object=WEEK,action='publish',result='published').count()==1
    record('Same-version publication retry creates no duplicate shift or success event')
    row={'employee':alex,'date':'2030-01-14','start':'10:00','end':'09:00','kind':'custom'}
    assert endpoint(m,'/api/schedule',{'week':'2030-01-14','version':0,'rows':[row]})['data']['error']=='invalid_time'
    assert not Schedule.objects.filter(week='2030-01-14').exists()
    row['end']='18:00'
    assert endpoint(m,'/api/schedule',{'week':'2030-01-14','version':0,'rows':[row]})['status']==200
    assert endpoint(m,'/api/schedule',{'week':'2030-01-14','version':1,'rows':[row]})['data']['version']==2
    assert endpoint(m,'/api/publish',{'week':'2030-01-14','version':1,'confirmed':True})['data']['error']=='stale_version'
    assert not Shift.objects.filter(schedule__week='2030-01-14').exists()
    record('Invalid time creates no schedule; stale draft publication returns conflict with no partial shifts')
    # Role x language x viewport matrix. All screenshots contain loaded real responses.
    for role,page in [('manager',m),('employee',a),('owner',o)]:
        for lang in ('en','zh'):
            page.goto(BASE+'/profile/')
            page.locator('#language').select_option(lang)
            page.locator('button[type=submit]').filter(has_text='Save language' if lang=='en' else 'Save language').first.click() if lang=='en' else page.locator('main button[type=submit]').click()
            page.goto(BASE+'/'); loaded(page); go_week(page)
            assert page.locator('html').get_attribute('lang')==lang
            for device,w,h in [('desktop',1440,1000),('ipad',1180,820),('mobile',390,844)]:
                page.set_viewport_size({'width':w,'height':h})
                if device=='mobile':
                    expect(page.locator('#menu-toggle')).to_be_visible()
                    page.locator('#menu-toggle').click()
                    expect(page.locator('#menu-toggle')).to_have_attribute('aria-expanded','true')
                    assert page.locator('#sidebar').bounding_box()['x']==0
                    screenshot(page,f'{role}-{lang}-{device}-menu')
                    page.keyboard.press('Escape')
                else:
                    assert page.locator('#sidebar').bounding_box()['x']==0
                    expect(page.locator('#menu-toggle')).not_to_be_visible()
                screenshot(page,f'{role}-{lang}-{device}')
            record(f'{role} {lang}: desktop, wide iPad and mobile layout/no page overflow/menu rendered')
    # Chinese mobile draft and explicit save failure state.
    m.set_viewport_size({'width':390,'height':844})
    go_week(m,'2030-01-14')
    expect(m.locator('#status')).to_have_text('Draft saved')
    screenshot(m,'manager-draft-zh-mobile')
    m.route('**/api/schedule',lambda route:route.abort())
    m.locator('#save').click()
    expect(m.locator('#notice')).to_contain_text('Save failed')
    screenshot(m,'manager-save-failed-zh-mobile')
    m.unroute('**/api/schedule')
    m.locator('#save').click()
    expect(m.locator('#grid-hint')).to_contain_text('Draft saved')
    m.locator('#check').click()
    expect(m.locator('#review')).to_be_visible()
    screenshot(m,'manager-review-zh-mobile')
    m.locator('#cancel').click()
    # Reduced-height keyboard approximation, not physical Safari coverage.
    m.set_viewport_size({'width':390,'height':480})
    m.locator('#week').focus()
    m.locator('#week').scroll_into_view_if_needed()
    screenshot(m,'manager-zh-mobile-keyboard-approximation')
    record('Mobile draft after language switch, save-failure recovery, review, and reduced-height keyboard approximation')
    # Long names are fixture-only, display uses textContent (not HTML).
    old=Account.objects.get(pk=alex)
    Account.objects.filter(pk=alex).update(first_name='Alexandria-Catherine',last_name='Rivera-Martinez-Longname')
    m.locator('#reload').click(); loaded(m)
    screenshot(m,'manager-long-name-zh-mobile')
    m.set_viewport_size({'width':1180,'height':820})
    screenshot(m,'manager-long-name-zh-ipad')
    Account.objects.filter(pk=alex).update(first_name=old.first_name,last_name=old.last_name)
    record('Long employee names render without horizontal page overflow')
    assert not js_errors,js_errors
    record('No browser JavaScript errors across all checked sessions')
    browser.close()
report={'executed_at':datetime.now(timezone.utc).isoformat(),'database':'data/ui-test.sqlite3','browser':'Chromium via Playwright','results':results,'screenshots':shots,'javascript_errors':js_errors,'unverified':['Physical iPhone Safari','Physical iPad Safari','Production deployment/load/security hardening']}
(OUT/'ui-results.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
print(json.dumps({'passed':len(results),'screenshots':len(shots),'report':str(OUT/'ui-results.json')},ensure_ascii=False))
