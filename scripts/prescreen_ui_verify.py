"""Real Chromium checks for the Sidework photo pre-screen (mock). Destructively resets
ONLY data/ui-test.sqlite3. Start the isolated server on 8766 first.

The pre-screen command runs in-process against the same isolated database file the
server uses. Analyzer failure paths cannot be triggered against a live server
process and are covered by the backend test suite instead.
"""
import base64
import io
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ['DJANGO_SETTINGS_MODULE'] = 'yardkoo.settings'
os.environ['YARDKOO_DB'] = str(ROOT / 'data/ui-test.sqlite3')
os.environ['DJANGO_ALLOW_ASYNC_UNSAFE'] = 'true'
import django
django.setup()
from django.conf import settings
from django.core.management import call_command
from schedule.models import (Account, Assignment, AssignmentRun, Audit, DaySections, Photo,
                             Prescreen, Reminder, Review, Schedule, Shift, SideworkSection,
                             Submission, TaskTemplate)
from playwright.sync_api import sync_playwright, expect

assert Path(settings.DATABASES['default']['NAME']) == ROOT / 'data/ui-test.sqlite3'
# The switch reflects the server's environment: unset -> default OFF; set to 1 -> ON.
# Run this script with the same YARDKOO_PHOTO_PRESCREEN value as the 8766 server.
BASE = 'http://127.0.0.1:8766'
WEEK = '2030-06-03'
OUT = ROOT / 'test-results/prescreen'
OUT.mkdir(parents=True, exist_ok=True)
PNG = OUT / 'fixture.png'
PNG.write_bytes(base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=='))

# Isolated fixture reset: pre-screen, sidework rows, this week's schedule and audits.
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
Shift.objects.filter(schedule__week=WEEK).delete()
Schedule.objects.filter(week=WEEK).delete()
Account.objects.all().update(language='en')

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

def wait_reviews(page):
    expect(page.locator('#review-list')).to_have_attribute('aria-busy', 'false')

def wait_tasks(page):
    expect(page.locator('#task-list')).to_have_attribute('aria-busy', 'false')

def run_command():
    buffer = io.StringIO()
    call_command('prescreen_pending', limit=100, stdout=buffer)
    return buffer.getvalue().strip()

with sync_playwright() as p:
    browser = p.chromium.launch()
    mc, m = login(browser, 'manager')
    ac, a = login(browser, 'alex')
    sc, s = login(browser, 'sam')
    oc, o = login(browser, 'owner')
    alex = Account.objects.get(username='alex.demo')

    def upload(page, name):
        data = base64.b64encode(PNG.read_bytes()).decode()
        return page.evaluate('''async ({name,data}) => {
          const token=document.cookie.split('; ').find(r=>r.startsWith('csrftoken='))?.split('=')[1];
          const bytes=Uint8Array.from(atob(data),c=>c.charCodeAt(0));
          const form=new FormData();
          form.append('file', new File([bytes], name, {type:'image/png'}));
          form.append('kind','evidence');
          const r=await fetch('/api/sidework/photo',{method:'POST',headers:{'X-CSRFToken':token},body:form});
          return await r.json();
        }''', {'name': name, 'data': data})['id']

    def finish(mode, extra=None):
        assert not js_errors, js_errors
        (OUT / 'results.json').write_text(json.dumps({
            'run_at': datetime.now(timezone.utc).isoformat(), 'mode': mode,
            'checks': results, 'screenshots': shots, 'js_errors': js_errors, **(extra or {}),
        }, indent=2, ensure_ascii=False))
        print(f'{len(results)} checks PASS; {len(shots)} screenshots; mode={mode}')

    if not settings.PHOTO_PRESCREEN_ENABLED:
        # ------------------------------------------------------------ default-off path
        # The switch is unset: no tasks, an explicit disabled state, a no-op command.
        section = endpoint(m, '/api/sidework/sections', {'action': 'create', 'name': 'A'})['data']['id']
        endpoint(m, '/api/sidework/tasks', {'action': 'create', 'section_id': section, 'slot': 'opening',
                                            'title': 'opening A', 'standard': 'Wipe all surfaces',
                                            'evidence_requirement': 'One clear photo',
                                            'reference_photo_ids': []})
        endpoint(m, '/api/sidework/day-sections', {'date': WEEK, 'version': 0, 'sections': [section]})
        row = {'employee': alex.pk, 'date': WEEK, 'start': '08:00', 'end': '12:00', 'kind': 'custom'}
        endpoint(m, '/api/schedule', {'week': WEEK, 'version': 0, 'rows': [row]})
        published = endpoint(m, '/api/publish', {'week': WEEK, 'version': 1, 'confirmed': True})
        assert published['data']['result'] == 'published', published
        photo = upload(a, 'counter-clean.png')
        assert endpoint(a, '/api/sidework/submit', {'assignment_id': Assignment.objects.get().pk,
                                                    'version': 0, 'note': 'done',
                                                    'photo_ids': [photo]})['status'] == 200
        assert Prescreen.objects.count() == 0
        assert run_command() == 'pending=0 completed=0 failed=0 superseded=0'
        m.goto(BASE + '/reviews/')
        wait_reviews(m)
        expect(m.locator('#review-list')).to_contain_text('Pre-screen disabled')
        capture(m, 'manager-reviews-off-en-desktop')
        assert 'prescreen' not in json.dumps(endpoint(a, '/api/sidework/mine')['data'])
        record('Default-off switch: no task registered, reviews show Pre-screen disabled, command no-op')
        browser.close()
        finish('off', {'prescreen_rows': Prescreen.objects.count()})
        raise SystemExit(0)

    # ------------------------------------------------------------ fixture via real APIs (enabled path)
    section_a = endpoint(m, '/api/sidework/sections', {'action': 'create', 'name': 'A'})['data']['id']
    endpoint(m, '/api/sidework/tasks', {'action': 'create', 'section_id': section_a, 'slot': 'opening',
                                        'title': 'opening A', 'standard': 'Wipe all surfaces',
                                        'evidence_requirement': 'Close-up of each surface',
                                        'reference_photo_ids': []})
    endpoint(m, '/api/sidework/tasks', {'action': 'create', 'section_id': section_a, 'slot': 'closing',
                                        'title': 'closing A', 'standard': 'Wipe all surfaces',
                                        'evidence_requirement': 'One clear photo',
                                        'reference_photo_ids': []})
    section_b = endpoint(m, '/api/sidework/sections', {'action': 'create', 'name': 'B'})['data']['id']
    endpoint(m, '/api/sidework/tasks', {'action': 'create', 'section_id': section_b, 'slot': 'closing',
                                        'title': 'closing B', 'standard': 'Restock the shelves',
                                        'evidence_requirement': 'One clear photo',
                                        'reference_photo_ids': []})
    endpoint(m, '/api/sidework/day-sections', {'date': WEEK, 'version': 0,
                                               'sections': [section_a, section_b]})
    row = {'employee': alex.pk, 'date': WEEK, 'start': '08:00', 'end': '20:00', 'kind': 'full'}
    endpoint(m, '/api/schedule', {'week': WEEK, 'version': 0, 'rows': [row]})
    published = endpoint(m, '/api/publish', {'week': WEEK, 'version': 1, 'confirmed': True})
    assert published['data']['result'] == 'published', published
    opening = Assignment.objects.get(date=WEEK, section_id=section_a, slot='opening')
    closing_a = Assignment.objects.get(date=WEEK, section_id=section_a, slot='closing')
    closing_b = Assignment.objects.get(date=WEEK, section_id=section_b, slot='closing')
    assert all(row.employee_id == alex.pk for row in (opening, closing_a, closing_b))

    blur = upload(a, 'blur-counter.png')
    clean = upload(a, 'counter-clean.png')
    dark = upload(a, 'dark-shelf.png')
    assert endpoint(a, '/api/sidework/submit', {'assignment_id': opening.pk, 'version': 0,
                                               'note': 'first try', 'photo_ids': [blur]})['status'] == 200
    assert endpoint(a, '/api/sidework/submit', {'assignment_id': closing_a.pk, 'version': 0,
                                                'note': 'all clean', 'photo_ids': [clean]})['status'] == 200
    assert endpoint(a, '/api/sidework/submit', {'assignment_id': closing_b.pk, 'version': 0,
                                                'note': 'restocked', 'photo_ids': [dark]})['status'] == 200
    assert Prescreen.objects.count() == 3 and all(
        task.status == 'pending' for task in Prescreen.objects.all())
    record('Submissions registered three pending pre-screen tasks in their submit transactions')

    # ------------------------------------------------------------ before any run: manager can review
    m.goto(BASE + '/reviews/')
    wait_reviews(m)
    expect(m.locator('#review-list')).to_contain_text('Pre-screen pending · simulated analysis')
    capture(m, 'manager-reviews-pending-en-desktop')
    returned = endpoint(m, '/api/sidework/review', {'submission_id': Submission.objects.get(
        assignment=opening).pk, 'version': 1, 'decision': 'returned', 'reason': 'Please retake'})
    assert returned['status'] == 200, returned
    assert Review.objects.filter(decision='returned').count() == 1
    record('Before any pre-screen run the manager saw pending status and could still return the task')

    # ------------------------------------------------------------ run once, hints appear
    assert run_command() == 'pending=3 completed=3 failed=0 superseded=0'
    m.reload()
    wait_reviews(m)
    opening_card = m.locator('.review-card', has_text='opening A')
    expect(opening_card).to_contain_text('Simulated result · advisory')
    expect(opening_card).to_contain_text('Photo appears blurry')
    expect(opening_card).to_contain_text('Required area not in frame')
    expect(opening_card.locator('a.prescreen-photo').first).to_be_visible()
    expect(opening_card).to_contain_text('Source: mock-v1 (mock)')
    closing_card = m.locator('.review-card', has_text='closing A')
    expect(closing_card).to_contain_text('Mock analysis completed; no issues raised.')
    closing_b_card = m.locator('.review-card', has_text='closing B')
    expect(closing_b_card).to_contain_text('Photo appears too dark')
    capture(m, 'manager-reviews-mock-en-desktop')
    record('After the run the manager saw labeled mock findings with photo links; clean photo showed no issues')

    # The manager can still decide with hints present.
    approved = endpoint(m, '/api/sidework/review', {'submission_id': Submission.objects.get(
        assignment=closing_a).pk, 'version': 1, 'decision': 'approved'})
    assert approved['status'] == 200, approved
    assert Review.objects.filter(decision='approved').count() == 1
    record('The manager approved a submission while its mock result was displayed')

    # ------------------------------------------------------------ isolation
    a.goto(BASE + '/my-sidework/')
    wait_tasks(a)
    body = a.locator('#my-sidework-app').text_content()
    for forbidden in ('Simulated result', 'Pre-screen', 'blurry', 'mock'):
        assert forbidden not in body, forbidden
    assert 'prescreen' not in json.dumps(endpoint(a, '/api/sidework/mine')['data'])
    owner_items = endpoint(o, '/api/sidework/reviews')['data']['items']
    assert all('prescreen' not in item['latest'] for item in owner_items if item['latest'])
    o.goto(BASE + '/reviews/')
    wait_reviews(o)
    assert 'Simulated result' not in o.locator('#reviews-app').text_content()
    a.set_viewport_size({'width': 390, 'height': 844})
    a.reload(); wait_tasks(a)
    capture(a, 'employee-my-sidework-en-mobile')
    record('Employee page/API and Owner page/API carry no pre-screen content')

    # Kept from phase 4: the Owner actually opens the Sidework page without errors.
    o.goto(BASE + '/sidework/')
    expect(o.locator('#day')).to_be_visible()
    expect(o.locator('#assignments')).to_have_attribute('aria-busy', 'false')
    capture(o, 'owner-sidework-en-desktop')
    record('Owner opened the Sidework day page directly with no client errors')

    # ------------------------------------------------------------ redo isolation and recovery
    close = upload(a, 'close-up-clean.png')
    assert endpoint(a, '/api/sidework/submit', {'assignment_id': opening.pk, 'version': 1,
                                                'note': 'redo with close-up', 'photo_ids': [close]})['status'] == 200
    m.reload(); wait_reviews(m)
    redo_card = m.locator('.review-card', has_text='opening A')
    expect(redo_card).to_contain_text('Pre-screen pending · simulated analysis')
    assert 'Photo appears blurry' not in redo_card.text_content()
    assert Prescreen.objects.count() == 4
    record('After the redo the new version showed pending only; old findings were not carried over')

    assert run_command() == 'pending=1 completed=1 failed=0 superseded=0'
    assert run_command() == 'pending=0 completed=0 failed=0 superseded=0'
    assert Prescreen.objects.count() == 4
    assert Audit.objects.filter(action='prescreen').count() == 4
    m.reload(); wait_reviews(m)
    expect(redo_card).to_contain_text('Mock analysis completed; no issues raised.')
    record('A repeated run created no duplicate results or audits; the pending redo recovered')
    # ------------------------------------------------------------ audit trail
    o.goto(BASE + '/overview/')
    expect(o.locator('#overview-app')).to_be_visible()
    o.locator('#audit-action').select_option('prescreen')
    o.locator('#audit-apply').click()
    expect(o.locator('#audit-list')).to_contain_text('System photo pre-screen')
    record('The Overview audit list showed prescreen rows attributed to System')

    # ------------------------------------------------------------ bilingual and mobile layouts
    Account.objects.filter(pk__in=[alex.pk, Account.objects.get(username='manager.demo').pk,
                                   Account.objects.get(username='owner.demo').pk]).update(language='zh')
    m.goto(BASE + '/reviews/')
    wait_reviews(m)
    expect(m.locator('.review-card', has_text='closing B')).to_contain_text('Simulated result · advisory')
    expect(m.locator('.review-card', has_text='closing B')).to_contain_text('Photo appears too dark')
    expect(m.locator('.review-card', has_text='opening A')).to_contain_text('Mock analysis completed; no issues raised')
    capture(m, 'manager-reviews-zh-desktop')
    m.set_viewport_size({'width': 390, 'height': 844})
    m.reload(); wait_reviews(m)
    capture(m, 'manager-reviews-zh-mobile')
    a.goto(BASE + '/my-sidework/')
    wait_tasks(a)
    assert 'Simulated result' not in a.locator('#my-sidework-app').text_content()
    capture(a, 'employee-my-sidework-zh-mobile')
    record('Reviews on the zh profile showed the mock findings in English; the employee page stayed free of hints')
    Account.objects.all().update(language='en')

    assert not js_errors, js_errors
    record('No JavaScript page errors in any browser session')
    browser.close()

    finish('on', {'prescreen_rows': Prescreen.objects.count(),
                  'prescreen_audits': Audit.objects.filter(action='prescreen').count()})
