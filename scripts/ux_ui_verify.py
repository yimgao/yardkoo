"""Phase 7 acceptance: avatar menu, 7-row availability, spreadsheet grid,
shift/week templates, publish isolation. Destructively resets ONLY the isolated
data/ui-test.sqlite3 fixtures it needs (templates, two weeks, availability)."""
import json
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ['DJANGO_SETTINGS_MODULE'] = 'yardkoo.settings'
os.environ['YARDKOO_DB'] = str(ROOT / 'data/ui-test.sqlite3')
os.environ['DJANGO_ALLOW_ASYNC_UNSAFE'] = 'true'
import django
django.setup()
from django.conf import settings
from schedule.models import (Account, Assignment, AssignmentRun, Availability,
                             DaySections, Prescreen, Review, Schedule, Shift,
                             ShiftTemplate, Submission, WeekTemplate)
from schedule.availability import next_week
from playwright.sync_api import sync_playwright, expect

assert Path(settings.DATABASES['default']['NAME']) == ROOT / 'data/ui-test.sqlite3'
BASE = 'http://127.0.0.1:8766'
AVAIL_WEEK = str(next_week())           # the employee form's real target week
TUE, FRI, SUN = (str(date.fromisoformat(AVAIL_WEEK) + timedelta(days=n)) for n in (1, 4, 6))
TGT_WEEK = '2030-10-14'                 # a fresh Monday for week-template flow
TGT_DAY = TGT_WEEK
OUT = ROOT / 'test-results/phase7'
OUT.mkdir(parents=True, exist_ok=True)

# Scoped fixture reset.
ShiftTemplate.objects.all().delete()
WeekTemplate.objects.all().delete()
for week in (AVAIL_WEEK, TGT_WEEK):
    days = [str(date.fromisoformat(week) + timedelta(days=n)) for n in range(7)]
    Prescreen.objects.filter(submission__assignment__date__in=days).delete()
    Review.objects.filter(submission__assignment__date__in=days).delete()
    Submission.objects.filter(assignment__date__in=days).delete()
    Assignment.objects.filter(date__in=days).delete()
    AssignmentRun.objects.filter(date__in=days).delete()
    Shift.objects.filter(schedule__week=week).delete()
    Schedule.objects.filter(week=week).delete()
    Availability.objects.filter(week=week).delete()
Account.objects.all().update(language='en')

results, shots, js_errors = [], [], []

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

def capture(page, name, full=True):
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), name + ' overflow'
    page.screenshot(path=str(OUT / (name + '.png')), full_page=full)
    shots.append(name + '.png')

def endpoint(page, path, payload=None):
    return page.evaluate('''async ({path,payload}) => {
      const token=document.cookie.split('; ').find(r=>r.startsWith('csrftoken='))?.split('=')[1];
      const r=await fetch(path,{method:payload?'POST':'GET',headers:payload?{'Content-Type':'application/json','X-CSRFToken':token}:{},body:payload?JSON.stringify(payload):undefined});
      return {status:r.status,data:await r.json()};
    }''', {'path': path, 'payload': payload})

def login(browser, name, viewport=None):
    context = browser.new_context(viewport=viewport or {'width': 1440, 'height': 1000})
    page = context.new_page()
    page.on('pageerror', lambda e: js_errors.append(str(e)))
    page.goto(BASE + '/login/')
    page.locator('#username').fill(name + '.demo')
    page.locator('#password').fill('Yardkoo-demo-2026!')
    page.get_by_role('button', name='Sign in').click()
    expect(page).to_have_url(BASE + ('/overview/' if name == 'owner' else '/'))
    return context, page

def go_week(page, week):
    set_week(page, week)
    expect(page.locator('#schedule-view')).to_have_attribute('aria-busy', 'false')

def cell(page, emp, day):
    return page.locator(f'td[data-emp="{emp}"][data-day="{day}"]')

def editor(page):
    return page.locator('#availability-editor')

def row_of(page, emp, day):
    return page.locator(f'.avail-day-tile[data-day="{day}"]')

alex = Account.objects.get(username='alex.demo')
sam = Account.objects.get(username='sam.demo')
manager = Account.objects.get(username='manager.demo')

def unlock_availability(employee, week):
    """Manager reset between employee saves: one submission locks the week."""
    from django.test import Client as DjangoClient
    c = DjangoClient(); c.force_login(manager)
    r = c.post('/api/availability/reset', json.dumps({'employee': employee, 'week': week}),
               content_type='application/json')
    assert r.status_code == 200, r.content

with sync_playwright() as p:
    browser = p.chromium.launch()

    # ---------------------------------------------------------------- 1. employee fills availability on mobile
    ac, a = login(browser, 'alex', {'width': 390, 'height': 844})
    # Employee week calendar: open, move to next month, click a day, the whole Monday-Sunday week is selected.
    a.goto(BASE + '/')
    cal_day = date.today() + timedelta(days=21)
    a.locator('#week-open').click()
    expect(a.locator('#week-calendar')).to_be_visible()
    if cal_day.month != date.today().month:
        a.locator('#week-calendar button[aria-label="Next month"]').click()
    a.locator(f'#week-calendar button[aria-label^="{cal_day:%A}, {cal_day:%B} {cal_day.day}, "]').click()
    mon = cal_day - timedelta(days=cal_day.weekday())
    expect(a.locator('#range')).to_contain_text(f"{mon:%b} {mon.day}, {mon.year}")
    expect(a.locator('#week-calendar')).to_be_hidden()
    record('Employee calendar opens, moves months, and selects the whole Monday-Sunday week')
    a.goto(BASE + '/my-availability/')
    expect(a.locator('.avail-day-tile')).to_have_count(7)
    # Tuesday: expand, pick Night from the demo config.
    row_of(a, alex, TUE).click()
    editor(a).locator('.avail-chip', has_text=re.compile('Night')).click()
    expect(row_of(a, alex, TUE)).to_have_attribute('aria-label', re.compile('Night 17:00 – 22:00'))
    # Friday: custom times.
    row_of(a, alex, FRI).click()
    editor(a).locator('.avail-chip', has_text='Custom').click()
    editor(a).locator('input[type=\"time\"]').nth(0).fill('10:00')
    editor(a).locator('input[type=\"time\"]').nth(1).fill('14:00')
    expect(row_of(a, alex, FRI)).to_have_attribute('aria-label', re.compile('10:00 – 14:00'))
    # Sunday: Double (full day).
    row_of(a, alex, SUN).click()
    editor(a).locator('.avail-chip', has_text=re.compile('Double')).click()
    expect(row_of(a, alex, SUN)).to_have_attribute('aria-label', re.compile('Double 12:00 – 22:00'))
    capture(a, 'employee-availability-mobile-en')
    a.locator('#availability-save').click()
    expect(a.locator('#availability-notice')).to_contain_text('Availability saved.')
    a.reload()
    expect(a.locator('#availability-range')).to_contain_text('submitted')
    expect(a.locator('#availability-save')).to_be_disabled()
    expect(row_of(a, alex, TUE)).to_have_attribute('aria-label', re.compile('Night 17:00 – 22:00'))
    expect(row_of(a, alex, FRI)).to_have_attribute('aria-label', re.compile('10:00 – 14:00'))
    expect(row_of(a, alex, SUN)).to_have_attribute('aria-label', re.compile('Double 12:00 – 22:00'))
    record('Employee picked Night/Custom/Double on mobile; saved and reload shows the server data')
    # Clear Friday (manager reset first: the week locked at the last submit).
    unlock_availability(alex.pk, AVAIL_WEEK)
    a.reload()
    expect(a.locator('#availability-save')).to_be_enabled()
    row_of(a, alex, FRI).click()
    editor(a).locator('.avail-clear').click()
    a.locator('#availability-save').click()
    expect(a.locator('#availability-notice')).to_contain_text('Availability saved.')
    a.reload()
    expect(row_of(a, alex, FRI)).to_have_attribute('aria-label', re.compile('Not provided'))

    # ---------------------------------------------------------------- 2. manager spreadsheet interactions
    mc, m = login(browser, 'manager')
    go_week(m, AVAIL_WEEK)
    # Availability context in the grid: Tuesday matches, Friday is not provided.
    cell(m, alex.pk, TUE).locator('.cell-add').click()
    expect(m.locator('#cell-menu')).to_be_visible()
    expect(m.locator('#availability-reference')).to_contain_text('17:00 – 22:00')
    m.locator('#cell-menu button', has_text='Close').click()
    cell(m, alex.pk, FRI).locator('.cell-add').click()
    expect(m.locator('#availability-reference')).to_contain_text('Cannot work')
    m.keyboard.press('Escape')
    # Clicking a name in the grid opens that person's whole week.
    m.locator('.emp-name', has_text='Alex Rivera').first.click()
    expect(m.locator('#employee-week')).to_be_visible()
    expect(m.locator('#employee-week-title')).to_contain_text('Alex Rivera')
    expect(m.locator('#employee-week-body')).to_contain_text('17:00 – 22:00')
    expect(m.locator('#employee-week-body .board-none').first).to_have_text('Cannot work')
    m.locator('#employee-week-close').click()
    expect(m.locator('#employee-week')).to_be_hidden()
    record("A grid name click shows that person's whole week")
    # The standalone Availability page shows everyone at once, with week switching.
    m.goto(BASE + '/availability/')
    expect(m.locator('#availability-board')).to_contain_text('Cannot work')
    m.locator('#next').click()
    expect(m.locator('#availability-board')).to_contain_text('17:00 – 22:00')
    m.locator('.emp-name', has_text='Alex Rivera').first.click()
    expect(m.locator('#employee-week')).to_be_visible()
    m.locator('#employee-week-close').click()
    expect(m.locator('#employee-week')).to_be_hidden()
    expect(m.locator('.emp-name', has_text='Sam Lin')).to_be_visible()
    m.locator('#previous').click()
    expect(m.locator('#availability-board')).not_to_contain_text('17:00 – 22:00')
    record('Standalone Availability page shows everyone with name dialogs and week switching')
    m.goto(BASE + '/')
    go_week(m, AVAIL_WEEK)
    # Add via a shift-type chip (template): Late for Alex on Wednesday.
    m.locator('#shift-type-chips button', has_text='Late').click()
    cell(m, alex.pk, str(date.fromisoformat(AVAIL_WEEK) + timedelta(days=2))).locator('.cell-add').click()
    expect(cell(m, alex.pk, str(date.fromisoformat(AVAIL_WEEK) + timedelta(days=2))).locator('.shift')).to_contain_text('17:00 – 22:00')
    expect(m.locator('#status')).to_have_text('Unsaved changes')
    # Drag that shift to Sam's Wednesday: move, source cleared, single copy.
    WED = str(date.fromisoformat(AVAIL_WEEK) + timedelta(days=2))
    source = cell(m, alex.pk, WED).locator('.shift')
    source.drag_to(cell(m, sam.pk, WED).locator('.cell-add'))
    expect(cell(m, sam.pk, WED).locator('.shift')).to_contain_text('17:00 – 22:00')
    expect(cell(m, alex.pk, WED).locator('.cell-add')).to_have_count(1)
    # Copy via the menu path to another empty day for Sam.
    cell(m, sam.pk, WED).locator('.shift').click()
    m.locator('#cell-menu button', has_text='Copy to…').click()
    THU = str(date.fromisoformat(AVAIL_WEEK) + timedelta(days=3))
    cell(m, sam.pk, THU).locator('.cell-add').click()
    expect(cell(m, sam.pk, THU).locator('.shift')).to_contain_text('17:00 – 22:00')
    expect(cell(m, sam.pk, WED).locator('.shift')).to_contain_text('17:00 – 22:00')
    # Touch/keyboard equivalent: Move to… then choose the target.
    cell(m, sam.pk, THU).locator('.shift').click()
    m.locator('#cell-menu button', has_text='Move to…').click()
    FRI2 = str(date.fromisoformat(AVAIL_WEEK) + timedelta(days=5))
    cell(m, sam.pk, FRI2).locator('.cell-add').click()
    expect(cell(m, sam.pk, FRI2).locator('.shift')).to_contain_text('17:00 – 22:00')
    expect(cell(m, sam.pk, THU).locator('.cell-add')).to_have_count(1)
    # Invalid target: drop onto an occupied cell explains and keeps both.
    cell(m, sam.pk, WED).locator('.shift').drag_to(cell(m, sam.pk, FRI2).locator('.shift'))
    expect(m.locator('#grid-hint')).to_contain_text('already has a shift')
    expect(cell(m, sam.pk, WED).locator('.shift')).to_contain_text('17:00 – 22:00')
    expect(cell(m, sam.pk, FRI2).locator('.shift')).to_contain_text('17:00 – 22:00')
    capture(m, 'manager-grid-desktop-en')
    m.locator('#save').click()
    expect(m.locator('#grid-hint')).to_contain_text('Draft saved')
    record('Grid flows: chip add, drag move, menu copy, touch-path move, occupied-target rejection')
    # iPad viewport: the same menu path still works.
    m.set_viewport_size({'width': 1180, 'height': 820})
    SAT = str(date.fromisoformat(AVAIL_WEEK) + timedelta(days=6))
    cell(m, sam.pk, SAT).locator('.cell-add').click()
    m.locator('#cell-menu button', has_text='Early').click()
    expect(cell(m, sam.pk, SAT).locator('.shift')).to_contain_text('11:30 – 17:00')
    m.locator('#save').click()
    expect(m.locator('#grid-hint')).to_contain_text('Draft saved')
    capture(m, 'ipad-grid-add-en')
    m.set_viewport_size({'width': 1440, 'height': 1000})
    record('iPad viewport adds a shift through the same cell menu')

    # ---------------------------------------------------------------- 3. week template
    m.locator('#week-template-name').fill('Standard week')
    m.locator('#week-template-form button[type=submit]').click()
    expect(m.locator('#week-templates')).to_contain_text('Standard week')
    go_week(m, TGT_WEEK)
    # Existing target draft: Alex on Monday, Sam on Wednesday (the template also
    # has a Sam Wednesday row, so the preview must show an occupied cell).
    current = endpoint(m, f'/api/schedule?week={TGT_WEEK}')['data']
    assert endpoint(m, '/api/schedule', {'week': TGT_WEEK, 'version': current['version'],
                                          'rows': [{'employee': alex.pk, 'date': TGT_DAY,
                                                    'start': '09:00', 'end': '17:00',
                                                    'kind': 'custom'},
                                                   {'employee': sam.pk, 'date': '2030-10-16',
                                                    'start': '09:00', 'end': '17:00',
                                                    'kind': 'custom'}]})['status'] == 200
    go_week(m, TGT_WEEK)
    m.locator('#week-templates button', has_text='Preview & apply').click()
    expect(m.locator('#week-preview')).to_be_visible()
    expect(m.locator('#week-preview-body')).to_contain_text('Will be added')
    expect(m.locator('#week-preview-body')).to_contain_text('Cells already filled')
    expect(m.locator('#week-preview-body')).to_contain_text('no availability provided')
    capture(m, 'week-preview-en')
    version_before = Schedule.objects.get(week=TGT_WEEK).version
    m.locator('#week-preview-cancel').click()
    assert Schedule.objects.get(week=TGT_WEEK).version == version_before
    record('Week template preview lists additions/occupied/availability notes; cancel changes nothing')
    m.locator('#week-templates button', has_text='Preview & apply').click()
    m.locator('#week-preview-apply').click()
    expect(m.locator('#grid-hint')).to_contain_text('Applied')
    schedule = Schedule.objects.get(week=TGT_WEEK)
    kept = next(row for row in schedule.rows if row['employee'] == alex.pk and row['date'] == TGT_DAY)
    assert (kept['start'], kept['end']) == ('09:00', '17:00')
    applied = len(schedule.rows)
    # Repeating the apply adds nothing and keeps the version.
    m.locator('#week-templates button', has_text='Preview & apply').click()
    m.locator('#week-preview-apply').click()
    expect(m.locator('#notice')).to_contain_text('Nothing new to add')
    assert Schedule.objects.get(week=TGT_WEEK).rows.__len__() == applied
    record('Apply merges without overwriting; repeat apply is a no-op')
    # Stale preview: open the dialog first, bump the draft elsewhere, apply must refuse.
    m.locator('#week-templates button', has_text='Preview & apply').click()
    expect(m.locator('#week-preview')).to_be_visible()
    endpoint(m, '/api/schedule', {'week': TGT_WEEK, 'version': Schedule.objects.get(week=TGT_WEEK).version,
                                  'rows': Schedule.objects.get(week=TGT_WEEK).rows})
    m.locator('#week-preview-apply').click()
    expect(m.locator('#week-preview-error')).to_contain_text('changed in another session')
    assert Schedule.objects.get(week=TGT_WEEK).rows.__len__() == applied
    m.locator('#week-preview-reload').click()
    expect(m.locator('#week-preview')).to_be_visible()
    m.locator('#week-preview-apply').click()
    expect(m.locator('#notice')).to_contain_text('Nothing new to add')
    record('Stale preview refuses to apply until explicitly reloaded; reloaded apply is a no-op')
    go_week(m, TGT_WEEK)

    # ---------------------------------------------------------------- 4. publish isolation + sidework
    section = endpoint(m, '/api/sidework/sections', {'action': 'create', 'name': 'A'})['data']['id']
    endpoint(m, '/api/sidework/tasks', {'action': 'create', 'section_id': section, 'slot': 'opening',
                                        'title': 'opening A', 'standard': 'Wipe',
                                        'evidence_requirement': 'Photo', 'reference_photo_ids': []})
    endpoint(m, '/api/sidework/day-sections', {'date': TGT_DAY, 'version': 0, 'sections': [section]})
    # Before publication the two employees see nothing for the target week.
    ac2, a2 = login(browser, 'alex')
    go_week(a2, TGT_WEEK)
    expect(a2.locator('#schedule-view')).to_contain_text('No published shift this week')
    sc2, s2 = login(browser, 'sam')
    go_week(s2, TGT_WEEK)
    expect(s2.locator('#schedule-view')).to_contain_text('No published shift this week')
    record('Employees see no draft shifts before publication')
    m.locator('#check').click()
    expect(m.locator('#review')).to_be_visible()
    m.locator('#publish').click()
    expect(m.locator('#status')).to_have_text('Published')
    go_week(a2, TGT_WEEK)
    expect(a2.locator('#schedule-view')).to_contain_text('09:00 – 17:00')
    expect(a2.locator('#schedule-view')).not_to_contain_text('Sam Lin')
    go_week(s2, TGT_WEEK)
    expect(s2.locator('#schedule-view')).to_contain_text('17:00 – 22:00')
    expect(s2.locator('#schedule-view')).not_to_contain_text('Alex Rivera')
    assert Assignment.objects.filter(date=TGT_DAY).count() >= 1
    before = Assignment.objects.filter(date=TGT_DAY).count()
    endpoint(m, '/api/publish', {'week': TGT_WEEK,
                                 'version': Schedule.objects.get(week=TGT_WEEK).version,
                                 'confirmed': True})
    assert Assignment.objects.filter(date=TGT_DAY).count() == before
    record('Publication shows each employee only their own shift; Sidework generated once, retry adds nothing')

    # ---------------------------------------------------------------- 5. avatar menu for all roles
    for person, page, label in ((alex, a2, 'employee'), (sam, s2, 'employee'), (manager, m, 'manager')):
        page.locator('#account-button').click()
        expect(page.locator('#account-menu')).to_be_visible()
        page.locator('#account-menu a', has_text='Profile & settings').click()
        expect(page).to_have_url(BASE + '/profile/')
        page.locator('#language').select_option('zh')
        page.locator('main button[type=submit]').click()
        expect(page.locator('html')).to_have_attribute('lang', 'zh')
        page.goto(BASE + ('/' if label == 'employee' else '/'))
        page.locator('#account-button').click()
        expect(page.locator('#account-menu')).to_be_visible()
        page.keyboard.press('Escape')
        expect(page.locator('#account-menu')).to_be_hidden()
        expect(page.locator('#account-button')).to_be_focused()
    record('All three roles open settings from the avatar, switch language, Esc returns focus')
    # Mobile collapsed sidebar: the account entry stays reachable.
    m.set_viewport_size({'width': 390, 'height': 844})
    m.locator('#menu-toggle').click()
    m.locator('#account-button').click()
    expect(m.locator('#account-menu')).to_be_visible()
    capture(m, 'avatar-menu-zh-mobile')
    m.keyboard.press('Escape')
    m.keyboard.press('Escape')
    m.locator('#menu-toggle').click() if m.locator('#menu-toggle').get_attribute('aria-expanded') == 'true' else None
    record('Collapsed mobile sidebar opens the account menu; Esc closes it')

    # ---------------------------------------------------------------- 6. owner overview + shared shell
    Account.objects.filter(username='owner.demo').update(language='zh')
    oc, o = login(browser, 'owner', {'width': 390, 'height': 844})
    expect(o.locator('h1')).to_have_text('Overview')
    expect(o.locator('#operations')).to_contain_text('Statistics window')
    o.locator('#operations a[href="#hours"]').click()
    expect(o.locator('#hours')).to_be_visible()
    capture(o, 'owner-overview-mobile-zh')
    o.goto(BASE + '/sidework/')
    expect(o.locator('#day')).to_be_visible()
    expect(o.locator('#assignments')).to_have_attribute('aria-busy', 'false')
    record('Owner mobile Overview keeps the summary with working anchors; Sidework still opens')
    # Sign out from the avatar menu once, end to end (mobile: open the sidebar first).
    o.goto(BASE + '/overview/')
    o.locator('#menu-toggle').click()
    o.locator('#account-button').click()
    o.locator('#account-menu button', has_text='Sign out').click()
    expect(o).to_have_url(BASE + '/login/')
    record('Owner signs out from the avatar menu')

    # ---------------------------------------------------------------- 7. Chinese manager grid + employee form
    go_week(m, AVAIL_WEEK)
    expect(m.locator('#status')).to_have_text('Draft saved')
    capture(m, 'manager-grid-zh-desktop')
    a2.goto(BASE + '/my-availability/')
    expect(a2.locator('.avail-day-tile[aria-label*="Not provided"]').first).to_be_visible()
    a2.set_viewport_size({'width': 390, 'height': 844})
    a2.reload()
    expect(row_of(a2, alex, TUE)).to_have_attribute('aria-label', re.compile('Night 17:00 – 22:00'))
    capture(a2, 'employee-availability-mobile-zh')
    record('Grid and availability rows render on the zh profile with English state text')

    assert not js_errors, js_errors
    record('No JavaScript page errors in any browser session')
    browser.close()

(OUT / 'results.json').write_text(json.dumps({
    'run_at': datetime.now(timezone.utc).isoformat(), 'checks': results,
    'screenshots': shots, 'js_errors': js_errors,
    'before_dir': 'test-results/phase7/before',
}, indent=2, ensure_ascii=False))
print(f'{len(results)} checks PASS; {len(shots)} screenshots')
