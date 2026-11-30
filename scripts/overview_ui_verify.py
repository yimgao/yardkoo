"""Real Chromium checks for Owner Overview. Destructively resets ONLY data/ui-test.sqlite3.

Covers the Owner default page, todo links, scheduled hours (draft excluded), audit
filters and paging, and the in-app reminder loop. Start the isolated server on
8766 first; never point this at the demo database.

One display fixture is synthetic: the failed AssignmentRun for DAY3 is created
directly because a real generation failure cannot be triggered through the
running server process; the backend tests cover the real failure path.
"""
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ['DJANGO_SETTINGS_MODULE'] = 'yardkoo.settings'
os.environ['YARDKOO_DB'] = str(ROOT / 'data/ui-test.sqlite3')
os.environ['DJANGO_ALLOW_ASYNC_UNSAFE'] = 'true'
import django
django.setup()
from django.conf import settings
from schedule.models import (Account, Assignment, AssignmentRun, Audit, DaySections, Photo,
                             Reminder, Review, Schedule, Shift, SideworkSection, Submission,
                             TaskTemplate)
from schedule.models import Prescreen
from playwright.sync_api import sync_playwright, expect

assert Path(settings.DATABASES['default']['NAME']) == ROOT / 'data/ui-test.sqlite3'
BASE = 'http://127.0.0.1:8766'
WEEK = '2030-04-01'
DAY1, DAY2, DAY3 = '2030-04-01', '2030-04-02', '2030-04-03'
WEEK2 = '2030-04-08'
OUT = ROOT / 'test-results/overview'
OUT.mkdir(parents=True, exist_ok=True)

# Isolated fixture reset: pre-screens, reminders, sidework rows, this week's schedule and audits.
Prescreen.objects.all().delete()
Reminder.objects.all().delete()
Review.objects.all().delete()
Photo.objects.all().delete()
Submission.objects.all().delete()
Assignment.objects.all().delete()
AssignmentRun.objects.all().delete()
DaySections.objects.all().delete()
TaskTemplate.objects.all().delete()
SideworkSection.objects.all().delete()
Audit.objects.all().delete()
Shift.objects.filter(schedule__week__in=(WEEK, WEEK2)).delete()
Schedule.objects.filter(week__in=(WEEK, WEEK2)).delete()
Account.objects.all().update(language='en')
manager2, created = Account.objects.get_or_create(username='manager2.demo',
                                                  defaults={'role': 'Manager', 'first_name': 'Rae', 'last_name': 'Kim'})
if created:
    manager2.set_password('Yardkoo-demo-2026!')
    manager2.save(update_fields=['password'])
Account.objects.filter(username='manager2.demo').update(is_active=True)

results, shots, js_errors = [], [], []
def record(name):
    results.append({'check': name, 'result': 'PASS'})
    print('PASS', name, flush=True)

def endpoint(page, path, payload=None):
    return page.evaluate('''async ({path,payload}) => {
      const token=document.cookie.split('; ').find(r=>r.startsWith('csrftoken='))?.split('=')[1];
      const r=await fetch(path,{method:payload?'POST':'GET',headers:payload?{'Content-Type':'application/json','X-CSRFToken':token}:{},body:payload?JSON.stringify(payload):undefined});
      return {status:r.status,data:await r.json()};
    }''', {'path': path, 'payload': payload})

def login(browser, name):
    context = browser.new_context(viewport={'width': 1440, 'height': 1000})
    page = context.new_page()
    page.on('pageerror', lambda e: js_errors.append(str(e)))
    page.goto(BASE + '/login/')
    page.locator('#username').fill(name + '.demo')
    page.locator('#password').fill('Yardkoo-demo-2026!')
    page.get_by_role('button', name='Sign in').click()
    expect(page).to_have_url(BASE + ('/overview/' if name == 'owner' else '/'))
    return context, page

def capture(page, name, full=True):
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), name + ' overflow'
    page.screenshot(path=str(OUT / (name + '.png')), full_page=full)
    shots.append(name + '.png')

def wait_overview(page):
    for box in ('#operations', '#todo', '#hours', '#audit-list'):
        expect(page.locator(box)).to_have_attribute('aria-busy', 'false')

def apply_range(page, start, end):
    page.locator('#from').fill(start)
    page.locator('#to').fill(end)
    page.locator('#apply').click()
    wait_overview(page)

def wait_reminders(page):
    expect(page.locator('#reminder-list')).to_have_attribute('aria-busy', 'false')

with sync_playwright() as p:
    browser = p.chromium.launch()
    mc, m = login(browser, 'manager')
    ac, a = login(browser, 'alex')
    sc, s = login(browser, 'sam')
    oc, o = login(browser, 'owner')
    expect(o.locator('#overview-app')).to_be_visible()
    for href in ('/overview/', '/', '/sidework/', '/reviews/'):
        expect(o.locator(f'nav a[href="{href}"]')).to_be_visible()
    expect(m.locator('#schedule-view')).to_be_visible()
    expect(m.locator('nav a[href="/reminders/"]').first).to_be_visible()
    alex = Account.objects.get(username='alex.demo')
    sam = Account.objects.get(username='sam.demo')
    manager = Account.objects.get(username='manager.demo')
    record('Owner lands on Overview with Schedule/Sidework/Reviews entries; Manager keeps Schedule default and gains Reminders')

    # ---------------------------------------------------------------- fixture via real APIs
    section_a = endpoint(m, '/api/sidework/sections', {'action': 'create', 'name': 'A'})['data']['id']
    for slot in ('opening', 'closing'):
        endpoint(m, '/api/sidework/tasks', {'action': 'create', 'section_id': section_a, 'slot': slot,
                                            'title': f'{slot} A', 'standard': f'Standard for {slot} A',
                                            'evidence_requirement': 'One clear photo', 'reference_photo_ids': []})
    section_b = endpoint(m, '/api/sidework/sections', {'action': 'create', 'name': 'B'})['data']['id']
    endpoint(m, '/api/sidework/tasks', {'action': 'create', 'section_id': section_b, 'slot': 'opening',
                                        'title': 'opening B', 'standard': 'Standard for opening B',
                                        'evidence_requirement': 'One clear photo', 'reference_photo_ids': []})
    endpoint(m, '/api/sidework/day-sections', {'date': DAY1, 'version': 0, 'sections': [section_a, section_b]})
    endpoint(m, '/api/sidework/day-sections', {'date': DAY2, 'version': 0, 'sections': [section_a, section_b]})
    rows = [{'employee': alex.pk, 'date': DAY1, 'start': '08:00', 'end': '20:00', 'kind': 'full'},
            {'employee': sam.pk, 'date': DAY1, 'start': '10:00', 'end': '22:00', 'kind': 'full'},
            {'employee': alex.pk, 'date': DAY2, 'start': '08:00', 'end': '11:00', 'kind': 'custom'},
            {'employee': alex.pk, 'date': DAY3, 'start': '09:00', 'end': '15:00', 'kind': 'custom'}]
    endpoint(m, '/api/schedule', {'week': WEEK, 'version': 0, 'rows': rows})
    published = endpoint(m, '/api/publish', {'week': WEEK, 'version': 1, 'confirmed': True})
    assert published['data']['result'] == 'published', published
    # DAY3 sections are enabled only after publication, so no run exists there yet.
    endpoint(m, '/api/sidework/day-sections', {'date': DAY3, 'version': 0, 'sections': [section_a]})
    schedule = Schedule.objects.get(week=WEEK)
    AssignmentRun.objects.create(date=DAY3, schedule=schedule, schedule_version=schedule.version,
                                 status='failed', error='Fixture-simulated failure for display', actor=manager)
    owner_a = Assignment.objects.get(date=DAY1, section_id=section_a, slot='opening').employee
    owner_b = Assignment.objects.get(date=DAY1, section_id=section_b, slot='opening').employee
    page_a, page_b = (a, s) if owner_a == alex else (s, a)
    endpoint(page_a, '/api/sidework/submit', {'assignment_id': Assignment.objects.get(
        date=DAY1, section_id=section_a, slot='opening').pk, 'version': 0,
        'note': 'First try', 'photo_ids': []})
    endpoint(m, '/api/sidework/review', {'submission_id': Submission.objects.get(
        assignment__date=DAY1, assignment__section_id=section_a).pk, 'version': 1,
        'decision': 'returned', 'reason': 'Need a close-up'})
    endpoint(page_b, '/api/sidework/submit', {'assignment_id': Assignment.objects.get(
        date=DAY1, section_id=section_b, slot='opening').pk, 'version': 0,
        'note': 'All clean', 'photo_ids': []})
    assert Assignment.objects.get(date=DAY2, section_id=section_a, slot='closing').employee_id is None
    record('Fixture built through real APIs: unassigned, failed run, submitted and returned items')

    # ---------------------------------------------------------------- Owner overview
    o.goto(BASE + '/overview/')
    wait_overview(o)
    apply_range(o, DAY1, DAY3)
    for heading in ('Unassigned · 1', 'Failed runs · 1', 'Pending reviews · 1', 'Returned redos · 1'):
        expect(o.locator('#todo')).to_contain_text(heading)
    expect(o.locator('#todo')).to_contain_text('Fixture-simulated failure for display')
    expect(o.locator('#hours')).to_contain_text('21h 0m')
    expect(o.locator('#hours')).to_contain_text('12h 0m')
    record('Overview lists one item per todo group and per-employee scheduled hours')

    # ---------------------------------------------------------------- operations summary
    ops = o.locator('#operations')
    expect(ops).to_contain_text('source: system summary')
    expect(ops).to_contain_text(f'Statistics window {DAY1} to {DAY3} (inclusive) · 3 days')
    for line in ('Unassigned · 1', 'Failed runs · 1', 'Pending reviews · 1', 'Returned redos · 1'):
        expect(ops).to_contain_text(line)
    expect(ops).to_contain_text('Published scheduled hours total 33h 0m (2 employees · 4 shifts · drafts excluded)')
    # Real fixture audits carry current timestamps, so the 2030 window is honestly zero.
    expect(ops).to_contain_text('Recorded operations 0')
    capture(o, 'owner-operations-en-desktop')
    # Each summary line opens its target: in-page anchors resolve to real elements.
    o.locator('#operations a[href="#todo-submitted"]').click()
    expect(o).to_have_url(re.compile(r'#todo-submitted'))
    expect(o.locator('#todo-submitted')).to_be_visible()
    o.locator('#operations a[href="#hours"]').click()
    expect(o.locator('#hours')).to_be_visible()
    record('Operations summary shows verifiable counts, statistics window and a source label; anchors open')

    # Draft rows never count as scheduled hours, including inside the summary.
    endpoint(m, '/api/schedule', {'week': WEEK2, 'version': 0,
                                  'rows': [{'employee': alex.pk, 'date': WEEK2, 'start': '08:00',
                                            'end': '16:00', 'kind': 'custom'}]})
    apply_range(o, DAY1, WEEK2)
    expect(o.locator('#hours')).to_contain_text('21h 0m')
    expect(o.locator('#operations')).to_contain_text('Published scheduled hours total 33h 0m (2 employees · 4 shifts · drafts excluded)')
    assert not Shift.objects.filter(schedule__week=WEEK2).exists()
    alex_row = o.locator('.hours-row', has_text='Alex Rivera')
    alex_row.locator('summary').click()
    expect(alex_row.locator('.hours-shift')).to_have_count(3)
    expect(alex_row.locator('.hours-shifts')).to_contain_text('08:00–20:00')
    capture(o, 'owner-overview-en-desktop')
    record('Published-only hours: a saved draft week stays excluded; detail shows the composing shifts')

    # An empty range shows explicit empty states in the summary and todo list.
    apply_range(o, '2030-04-15', '2030-04-15')
    expect(o.locator('#operations')).to_contain_text('Nothing to summarize in this range')
    expect(o.locator('#operations')).to_contain_text('Unassigned · 0')
    expect(o.locator('#todo')).to_contain_text('Nothing needs attention in this range.')
    record('An empty range shows explicit empty states with honest zero counts')
    o.goto(BASE + '/overview/')
    wait_overview(o)
    apply_range(o, DAY1, DAY3)

    # ---------------------------------------------------------------- todo links open real records
    o.locator('.todo-item', has_text='Returned').locator('a.todo-link').click()
    expect(o).to_have_url(re.compile(r'/reviews/\?assignment=\d+'))
    expect(o.locator('.review-card.focus-card')).to_be_visible()
    expect(o.locator('.review-card.focus-card')).to_contain_text('Need a close-up')
    o.goto(BASE + '/overview/')
    wait_overview(o)
    apply_range(o, DAY1, DAY3)
    o.locator('.todo-item', has_text='Unassigned').locator('a.todo-link').click()
    expect(o).to_have_url(re.compile(rf'/sidework/\?date={DAY2}'))
    expect(o.locator('#day')).to_have_value(DAY2)
    expect(o.locator('#assignments')).to_contain_text('Unassigned · needs manual assignment')
    record('Todo links open the day page and the focused review record the Owner may view')

    # ---------------------------------------------------------------- reminders from the Owner
    o.goto(BASE + '/overview/')
    wait_overview(o)
    apply_range(o, DAY1, DAY3)
    returned_card = o.locator('.todo-item', has_text='Returned')
    returned_card.locator('select').select_option(label='Jamie Park')
    returned_card.get_by_role('button', name='Remind manager').click()
    expect(o.locator('#notice')).to_contain_text('Reminder sent to Jamie Park.')
    expect(returned_card).to_contain_text('Reminded: Jamie Park')
    returned_card.get_by_role('button', name='Remind manager').click()
    expect(o.locator('#notice')).to_contain_text('was already reminded; no duplicate created')
    assert Reminder.objects.count() == 1
    failed_card = o.locator('.todo-item', has_text='Failed')
    failed_card.locator('select').select_option(label='Rae Kim')
    failed_card.get_by_role('button', name='Remind manager').click()
    expect(o.locator('#notice')).to_contain_text('Reminder sent to Rae Kim.')
    assert Reminder.objects.count() == 2
    capture(o, 'owner-remind-en-desktop')
    record('Owner reminded two managers; a repeated submit created no duplicate reminder')

    # ---------------------------------------------------------------- manager receives, opens, reads
    m.goto(BASE + '/reminders/')
    wait_reminders(m)
    expect(m.locator('#status')).to_contain_text('1 unread')
    expect(m.locator('#reminder-list')).to_contain_text('Morgan Chen')
    expect(m.locator('#reminder-list')).to_contain_text('A')
    m.locator('.reminder-item').locator('a.todo-link').click()
    expect(m).to_have_url(re.compile(r'/reviews/\?assignment=\d+'))
    expect(m.locator('.review-card.focus-card')).to_be_visible()
    m.goto(BASE + '/reminders/')
    wait_reminders(m)
    m.get_by_role('button', name='Mark read').click()
    expect(m.locator('#status')).to_contain_text('0 unread')
    expect(m.locator('.reminder-item')).to_contain_text('Read')
    assert Reminder.objects.get(recipient=manager).read_at is not None
    assert Audit.objects.filter(action='reminder_read', result='read').exists()
    capture(m, 'manager-reminders-en-desktop')
    record('Manager saw the reminder, opened the linked record and marked it read')

    # ---------------------------------------------------------------- isolation
    reminder_id = Reminder.objects.get(recipient=manager).pk
    assert endpoint(s, '/api/reminders')['status'] == 403
    assert endpoint(s, '/api/reminders/read', {'id': reminder_id})['status'] == 403
    s.goto(BASE + '/overview/')
    expect(s).to_have_url(BASE + '/')
    s.goto(BASE + '/reminders/')
    expect(s).to_have_url(BASE + '/')
    m2c, m2 = login(browser, 'manager2')
    m2.goto(BASE + '/reminders/')
    wait_reminders(m2)
    # Rae Kim sees only the failed-run reminder addressed to her, never Jamie's item.
    expect(m2.locator('#reminder-list')).to_contain_text('Fixture-simulated failure for display')
    expect(m2.locator('#reminder-list')).not_to_contain_text('opening A')
    assert sorted(Reminder.objects.values_list('recipient_id', flat=True)) == sorted([manager.pk, manager2.pk])
    assert endpoint(m2, '/api/reminders/read', {'id': reminder_id})['status'] == 404
    m2.goto(BASE + '/overview/')
    expect(m2).to_have_url(BASE + '/')
    record('Other manager sees only their own reminder and cannot read Jamie\'s; employees are refused everywhere')

    # ---------------------------------------------------------------- audit filters and paging
    # Bring every audit from this run (real events and bulk rows) into the fixed range.
    stamp = datetime(2030, 4, 1, 12, 0, tzinfo=ZoneInfo(settings.TIME_ZONE))
    Audit.objects.bulk_create([
        Audit(actor=alex, role='Employee', action='overview_fixture_bulk', object='fixture:bulk',
              result='saved', details={'index': index}) for index in range(60)])
    Audit.objects.update(at=stamp)
    o.goto(BASE + '/overview/')
    wait_overview(o)
    apply_range(o, DAY1, DAY3)
    # The summary total is the full authorized query, beyond the 50-row listing cap.
    expected_total = Audit.objects.count()
    assert expected_total > 60
    expect(o.locator('#operations')).to_contain_text(f'Recorded operations {expected_total}')
    expect(o.locator('#operations')).to_contain_text('Publish 1')
    expect(o.locator('#operations')).to_contain_text('Employee submissions 2')
    expect(o.locator('#operations')).to_contain_text('Reviews 1')
    expect(o.locator('#operations')).to_contain_text('Reminders 3')
    o.locator('#operations a', has_text='Publish 1').click()
    expect(o).to_have_url(re.compile(r'action=publish'))
    wait_overview(o)
    expect(o.locator('#audit-action')).to_have_value('publish')
    expect(o.locator('#audit-page')).to_contain_text('· 1 entries')
    record('Summary totals exceed the listing cap; action counts open the date-and-action filtered audit')
    o.locator('#audit-action').select_option('reminder_send')
    o.locator('#audit-apply').click()
    expect(o.locator('#audit-list')).to_contain_text('Morgan Chen (Owner)')
    expect(o.locator('#audit-list')).to_contain_text('reminder_send')
    expect(o.locator('#audit-list')).to_contain_text('duplicate')
    o.locator('#audit-action').select_option('')
    o.locator('#audit-actor').select_option(str(alex.pk))
    o.locator('#audit-action').select_option('sidework_submit')
    o.locator('#audit-apply').click()
    expect(o.locator('#audit-list')).to_contain_text('sidework_submit')
    o.locator('#audit-actor').select_option('')
    o.locator('#audit-action').select_option('overview_fixture_bulk')
    o.locator('#audit-apply').click()
    expect(o.locator('#audit-page')).to_contain_text('Page 1 of 2 · 60 entries')
    expect(o.locator('.audit-row')).to_have_count(50)
    o.locator('#audit-next').click()
    expect(o.locator('.audit-row')).to_have_count(10)
    assert o.locator('#audit-next').is_disabled()
    o.locator('#audit-prev').click()
    expect(o.locator('.audit-row')).to_have_count(50)
    o.locator('#audit-action').select_option('sidework_day_sections')
    o.locator('#audit-apply').click()
    expect(o.locator('#audit-list')).to_contain_text('day:')
    link = o.locator('#audit-list').locator('a.todo-link').first
    target = link.get_attribute('href')
    assert re.fullmatch(rf'/sidework/\?date=({DAY1}|{DAY2}|{DAY3})', target), target
    link.click()
    expect(o).to_have_url(re.compile(re.escape(target)))
    expect(o.locator('#day')).to_have_value(target.split('=')[1])
    o.goto(BASE + '/overview/')
    wait_overview(o)
    apply_range(o, DAY1, DAY3)
    o.locator('#audit-actor').select_option(str(manager2.pk))
    o.locator('#audit-action').select_option('publish')
    o.locator('#audit-apply').click()
    expect(o.locator('#audit-list')).to_contain_text('No records match these filters.')
    capture(o, 'owner-audit-en-desktop')
    record('Audit filters by actor and action, pages 60 entries, opens linked records and shows empty state')

    # ---------------------------------------------------------------- bilingual and mobile layouts
    Account.objects.filter(pk__in=[alex.pk, sam.pk, manager.pk,
                                   Account.objects.get(username='owner.demo').pk]).update(language='zh')
    o.set_viewport_size({'width': 390, 'height': 844})
    o.goto(BASE + '/overview/')
    wait_overview(o)
    apply_range(o, DAY1, DAY3)
    expect(o.locator('h1')).to_have_text('Overview')
    expect(o.locator('#todo')).to_contain_text('Pending reviews · 1')
    expect(o.locator('#hours')).to_contain_text('21h 0m')
    capture(o, 'owner-overview-zh-mobile')
    o.set_viewport_size({'width': 1440, 'height': 1000})
    o.reload()
    wait_overview(o)
    apply_range(o, DAY1, DAY3)
    expect(o.locator('#operations')).to_contain_text('Statistics window')
    expect(o.locator('#operations')).to_contain_text('source: system summary')
    expect(o.locator('#operations')).to_contain_text('Published scheduled hours total 33h 0m')
    expect(o.locator('#operations')).to_contain_text(f'Recorded operations {Audit.objects.count()}')
    capture(o, 'owner-operations-zh-desktop')
    capture(o, 'owner-overview-zh-desktop')
    m.goto(BASE + '/reminders/')
    wait_reminders(m)
    expect(m.locator('h1')).to_have_text('Reminders')
    expect(m.locator('.reminder-item')).to_contain_text('Read')
    capture(m, 'manager-reminders-zh-desktop')
    record('Overview and Reminders render on the zh profile with English state text')
    Account.objects.all().update(language='en')

    assert not js_errors, js_errors
    record('No JavaScript page errors in any browser session')
    browser.close()

(OUT / 'results.json').write_text(json.dumps({
    'run_at': datetime.now(timezone.utc).isoformat(), 'checks': results,
    'screenshots': shots, 'js_errors': js_errors,
    'reminders': Reminder.objects.count(),
    'reminder_reads': Audit.objects.filter(action='reminder_read').count(),
}, indent=2, ensure_ascii=False))
print(f'{len(results)} checks PASS; {len(shots)} screenshots')
