"""Real Chromium checks for Sidework. Destructively resets ONLY data/ui-test.sqlite3 sidework data.
Start the isolated server on 8766 first; never point this at the demo database.
"""
import os
import sys
import json
import base64
from pathlib import Path
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ['DJANGO_SETTINGS_MODULE'] = 'yardkoo.settings'
os.environ['YARDKOO_DB'] = str(ROOT / 'data/ui-test.sqlite3')
os.environ['DJANGO_ALLOW_ASYNC_UNSAFE'] = 'true'
import django
django.setup()
from django.conf import settings
from schedule.models import (Account, Assignment, AssignmentRun, Audit, DaySections, Photo,
                             Review, Schedule, Shift, SideworkSection, Submission, TaskTemplate)
from playwright.sync_api import sync_playwright, expect

assert Path(settings.DATABASES['default']['NAME']) == ROOT / 'data/ui-test.sqlite3'
BASE = 'http://127.0.0.1:8766'
WEEK = '2030-02-04'
OUT = ROOT / 'test-results/sidework'
OUT.mkdir(parents=True, exist_ok=True)
PNG = OUT / 'fixture.png'
PNG.write_bytes(base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=='))

# Isolated fixture reset: only sidework tables and this dedicated week's schedule.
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
Audit.objects.filter(action__startswith='sidework_').delete()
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
    # Phase 4: Owner signs in to Overview; other roles keep their default pages.
    expect(page).to_have_url(BASE + ('/overview/' if name == 'owner' else '/'))
    return context, page

def capture(page, name, full=True):
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), name + ' overflow'
    page.screenshot(path=str(OUT / (name + '.png')), full_page=full)
    shots.append(name + '.png')

def wait_day(page):
    expect(page.locator('#assignments')).to_have_attribute('aria-busy', 'false')

def wait_reviews(page):
    expect(page.locator('#review-list')).to_have_attribute('aria-busy', 'false')

def wait_tasks(page):
    expect(page.locator('#task-list')).to_have_attribute('aria-busy', 'false')

with sync_playwright() as p:
    browser = p.chromium.launch()
    mc, m = login(browser, 'manager')
    ac, a = login(browser, 'alex')
    sc, s = login(browser, 'sam')
    oc, o = login(browser, 'owner')
    alex = Account.objects.get(username='alex.demo').pk
    sam = Account.objects.get(username='sam.demo').pk

    m.goto(BASE + '/sidework/')
    wait_day(m)
    m.locator('#day').fill(WEEK)
    m.locator('#day').dispatch_event('change')
    wait_day(m)
    for name in ('A', 'B'):
        m.locator('#section-name').fill(name)
        m.locator('#section-form button[type=submit]').click()
        expect(m.locator('#section-list .config-section')).to_have_count(1 if name == 'A' else 2)
    for name in ('A', 'B'):
        for slot in ('opening', 'closing'):
            m.locator('#task-section').select_option(label=name)
            m.locator('#task-slot').select_option(slot)
            m.locator('#task-title').fill(f'{slot} {name}')
            m.locator('#task-standard').fill(f'Standard for {slot} {name}: check every surface')
            m.locator('#task-evidence').fill('Upload one clear photo')
            m.locator('#task-form button[type=submit]').click()
            expect(m.locator('#section-list')).to_contain_text(f'{slot} {name}')
    record('Manager created two sections and four templates in the real browser')

    for checkbox in m.locator('#day-sections input[type=checkbox]').all():
        checkbox.check()
    m.locator('#save-day').click()
    expect(m.locator('#notice')).to_contain_text('Enabled sections saved.')
    assert sorted(DaySections.objects.get(date=WEEK).sections.values_list('name', flat=True)) == ['A', 'B']
    record('Manager selected both sections for the operating date')

    current = endpoint(m, '/api/schedule?week=' + WEEK)['data']
    rows = [
        {'employee': alex, 'date': WEEK, 'start': '08:00', 'end': '20:00', 'kind': 'full'},
        {'employee': sam, 'date': WEEK, 'start': '10:00', 'end': '22:00', 'kind': 'full'},
    ]
    assert endpoint(m, '/api/schedule', {'week': WEEK, 'version': current['version'], 'rows': rows})['status'] == 200
    published = endpoint(m, '/api/publish', {'week': WEEK, 'version': current['version'] + 1, 'confirmed': True})
    assert published['data']['result'] == 'published', published
    m.locator('#reload').click()
    wait_day(m)
    expect(m.locator('#assignments .assignment-card')).to_have_count(4)
    owners = {}
    for row in Assignment.objects.filter(date=WEEK):
        owners.setdefault(row.section.name, set()).add(row.employee_id)
    assert len(owners) == 2 and all(len(v) == 1 for v in owners.values())
    assert set(next(iter(v)) for v in owners.values()) == {alex, sam}
    capture(m, 'manager-sidework-en-desktop')
    record('Publish generated four assignments; each full-day employee owns one whole section')

    # Manager adjustment before submission, then repeated publication must preserve it.
    target = Assignment.objects.get(date=WEEK, title='closing B')
    new_owner = sam if target.employee_id == alex else alex
    endpoint(m, '/api/sidework/reassign', {'assignment_id': target.pk, 'employee_id': new_owner,
                                           'version': target.version})
    for _ in range(2):
        assert endpoint(m, '/api/publish', {'week': WEEK, 'version': current['version'] + 1,
                                            'confirmed': True})['data']['result'] == 'already_published'
    assert Assignment.objects.filter(date=WEEK).count() == 4
    assert Assignment.objects.get(pk=target.pk).employee_id == new_owner
    assert AssignmentRun.objects.count() == 1
    record('Repeated publication preserved manager adjustment without duplicate assignment')

    # Process-interruption recovery visible in the UI.
    AssignmentRun.objects.all().delete()
    m.locator('#reload').click()
    wait_day(m)
    expect(m.locator('#status')).to_contain_text('Needs assignment')
    m.locator('#generate').click()
    wait_day(m)
    expect(m.locator('#status')).to_contain_text('Assignments ready')
    assert Assignment.objects.filter(date=WEEK).count() == 4
    assert Assignment.objects.get(pk=target.pk).employee_id == new_owner
    record('Missing run after interrupted publication recovered via explicit retry; no data overwritten')

    # Employee mobile submission with a real file upload.
    alex_count = Assignment.objects.filter(date=WEEK, employee=alex).count()
    submit_title = Assignment.objects.filter(date=WEEK, employee=alex).exclude(pk=target.pk).first().title
    a.set_viewport_size({'width': 390, 'height': 844})
    a.goto(BASE + '/my-sidework/')
    wait_tasks(a)
    expect(a.locator('#task-list .task-card')).to_have_count(alex_count)
    card = a.locator('#task-list .task-card', has_text=submit_title).first
    card.locator('textarea').fill('Cleaned and checked all surfaces')
    card.locator('input[type=file]').set_input_files(str(PNG))
    expect(card.locator('.photo-thumbs img')).to_have_count(1)
    capture(a, 'employee-submit-en-mobile')
    card.get_by_role('button', name='Submit evidence').click()
    expect(card).to_contain_text('Submitted · pending manager review')
    assert Submission.objects.count() == 1
    assert Photo.objects.filter(submission__isnull=False).count() == 1
    record('Employee uploaded a photo on mobile and saw Submitted · pending manager review')

    # Manager review screen: standard, evidence, note and decision on one screen.
    m.goto(BASE + '/reviews/')
    wait_reviews(m)
    expect(m.locator('#review-list .review-card')).to_have_count(1)
    review_card = m.locator('.review-card').first
    expect(review_card).to_contain_text('Cleaned and checked all surfaces')
    expect(review_card).to_contain_text('Standard for ' + submit_title)
    expect(review_card.locator('.photo-thumbs img')).to_have_count(1)
    capture(m, 'manager-review-en-desktop')
    review_card.locator('textarea').fill('Please show a close-up next time')
    review_card.get_by_role('button', name='Return with reason').click()
    expect(m.locator('.review-card').first).to_contain_text('Returned')
    record('Manager reviewed standard, photo and note together and returned with a reason')

    # Employee redo creates a new version.
    a.reload()
    wait_tasks(a)
    redo = a.locator('#task-list .task-card', has_text=submit_title).first
    expect(redo).to_contain_text('Returned · redo needed')
    redo.locator('textarea').fill('Added the close-up')
    redo.get_by_role('button', name='Redo and submit').click()
    expect(redo).to_contain_text('Submitted · pending manager review')
    assert [sub.version for sub in Submission.objects.order_by('version')] == [1, 2]
    record('Employee redid the task; the submission version advanced to 2')

    # Stale review page cannot overwrite the newer submission.
    m.reload()
    wait_reviews(m)
    assignment_id = Submission.objects.order_by('version').last().assignment_id
    latest_version = Submission.objects.order_by('version').last().version
    endpoint(a, '/api/sidework/submit', {'assignment_id': assignment_id, 'version': latest_version,
                                         'note': 'Third version', 'photo_ids': []})
    assert Submission.objects.order_by('version').last().version == 3
    m.locator('.review-card').first.get_by_role('button', name='Approve').click()
    expect(m.locator('#notice')).to_contain_text('replaced by a newer version')
    assert not Review.objects.filter(decision='approved', submission__version=2).exists()
    m.reload()
    wait_reviews(m)
    m.locator('.review-card').first.get_by_role('button', name='Approve').click()
    expect(m.locator('.review-card').first).to_contain_text('Approved')
    assert Review.objects.filter(decision='approved', submission__version=3).count() == 1
    record('Old review page rejected stale version 2; version 3 approved after reload')

    # Permission isolation exercised from real browser sessions.
    photo = Photo.objects.filter(submission__isnull=False).first()
    assert endpoint(s, f'/api/sidework/photo/{photo.pk}')['status'] == 404
    assert endpoint(s, '/api/sidework/reviews')['status'] == 403
    assert endpoint(s, '/api/sidework/review', {'submission_id': Submission.objects.get(version=3).pk,
                                                'version': 3, 'decision': 'approved'})['status'] == 403
    assert endpoint(o, '/api/sidework/reviews')['status'] == 200
    # Owners manage sidework too (2026-11-28 policy): a section create succeeds,
    # and double-approving an already reviewed version is rejected as stale.
    assert endpoint(o, '/api/sidework/sections', {'action': 'create', 'name': 'Owner check'})['status'] == 200
    assert endpoint(o, '/api/sidework/review', {'submission_id': Submission.objects.get(version=3).pk,
                                                'version': 3, 'decision': 'approved'})['status'] == 409
    record('Second employee is refused cross-account; owner manages but cannot double-review')

    # Bilingual visual check of both required screens.
    for language in ('en', 'zh'):
        Account.objects.filter(pk__in=[alex, sam, Account.objects.get(username='manager.demo').pk]).update(language=language)
        a.goto(BASE + '/my-sidework/'); wait_tasks(a)
        m.goto(BASE + '/reviews/'); wait_reviews(m)
        assert a.locator('#task-list .task-card').count() >= 1
        assert m.locator('.review-card').count() >= 1
        capture(a, f'employee-submit-{language}-mobile')
        capture(m, f'manager-review-{language}-desktop')
        review_h1 = m.locator('h1').inner_text()
        m.goto(BASE + '/sidework/'); wait_day(m); m.locator('#day').fill(WEEK); m.locator('#day').dispatch_event('change'); wait_day(m)
        capture(m, f'manager-sidework-{language}-desktop')
        if language == 'zh':
            assert review_h1 == 'Reviews', review_h1
            expect(a.locator('h1')).to_have_text('My checklists')
            expect(m.locator('#status')).to_contain_text('Assignments ready')
            record('Manager review and employee task screens render on the zh profile with English state text')
        else:
            record('English manager review, sidework and employee task screens render')
    assert not js_errors, js_errors
    record('No JavaScript page errors in any browser session')
    browser.close()

(OUT / 'results.json').write_text(json.dumps({
    'run_at': datetime.now(timezone.utc).isoformat(), 'checks': results,
    'screenshots': shots, 'js_errors': js_errors,
    'assignments': Assignment.objects.count(), 'submissions': Submission.objects.count(),
    'reviews': Review.objects.count(),
}, indent=2, ensure_ascii=False))
print(f'{len(results)} checks PASS; {len(shots)} screenshots')
