"""Real Chromium checks for the login page only. Uses the isolated 8766 server.

Login behaviour is unchanged; this script proves the redesigned page still signs
every demo role in, shows a generic error next to the password field, keeps
autofill attributes, starts with empty fields, and fits the first mobile screen.
The PIN quick-login the brief mentions does not exist in this codebase, so there
is nothing to verify for it here.
"""
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ['DJANGO_SETTINGS_MODULE'] = 'yardkoo.settings'
os.environ['YARDKOO_DB'] = str(ROOT / 'data/ui-test.sqlite3')
import django
django.setup()
from django.conf import settings
from pathlib import Path as _P
assert _P(settings.DATABASES['default']['NAME']) == ROOT / 'data/ui-test.sqlite3'

from playwright.sync_api import sync_playwright, expect

BASE = 'http://127.0.0.1:8766'
OUT = ROOT / 'test-results/login'
OUT.mkdir(parents=True, exist_ok=True)
PASSWORD = 'Yardkoo-demo-2026!'
results, shots, js_errors = [], [], []


def record(name):
    results.append({'check': name, 'result': 'PASS'})
    print('PASS', name, flush=True)


def shot(page, name, full=True):
    page.screenshot(path=str(OUT / name), full_page=full)
    shots.append(name)


def no_overflow(page):
    return page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')


with sync_playwright() as p:
    browser = p.chromium.launch()

    # Desktop: split layout, fields empty on a fresh browser profile.
    dctx = browser.new_context(viewport={'width': 1440, 'height': 900})
    d = dctx.new_page()
    d.on('pageerror', lambda e: js_errors.append(str(e)))
    d.goto(BASE + '/login/')
    expect(d.locator('#username')).to_be_visible()
    assert d.locator('#username').input_value() == '' and d.locator('#password').input_value() == ''
    record('Fresh login page has empty username and password fields (no prefilled demo account)')
    assert d.locator('#username').get_attribute('autocomplete') == 'username'
    assert d.locator('#password').get_attribute('autocomplete') == 'current-password'
    assert d.locator('#username').get_attribute('name') == 'username'
    assert d.locator('#password').get_attribute('name') == 'password'
    record('Autofill attributes (autocomplete username/current-password, names) are preserved')
    assert d.locator('.login-head').is_visible() and d.locator('.login-card').is_visible()
    assert d.locator('.login-panel, .login-mobile-brand').count() == 0
    assert d.locator('.login-badge').inner_text() == 'Y'
    assert d.locator('.login-head-sub').inner_text() == 'Store Operations'
    card = d.locator('.login-card').bounding_box()
    assert abs((card['x'] + card['width'] / 2) - 720) < 24, card  # centered in the 1440 viewport
    assert no_overflow(d)
    record('Desktop shows the centered brand head and card (no split panel)')
    assert 'PIN' not in d.content() and 'pin' not in d.locator('main').text_content().lower()
    record('No PIN quick-login UI is shown (no such flow exists in the codebase)')
    shot(d, 'login-desktop-en.png')

    # Keyboard: username -> password -> submit, with a visible focus ring.
    d.locator('#username').focus()
    d.keyboard.press('Tab')
    assert d.evaluate("document.activeElement.id") == 'password'
    d.keyboard.press('Tab')
    assert d.evaluate("document.activeElement.id") == 'password-toggle'
    assert d.locator('#password-toggle').get_attribute('aria-label') == 'Show password'
    d.keyboard.press('Tab')
    assert d.evaluate("document.activeElement.textContent.trim()").startswith('Sign in')
    d.locator('#password').focus()
    outline = d.evaluate("getComputedStyle(document.activeElement).outlineStyle")
    assert outline != 'none', outline
    record('Keyboard tab order is username, password, toggle, sign-in with a visible focus outline')

    # Password visibility toggle: text flips, type flips, labels stay accurate.
    d.locator('#password').fill('wrong-password-for-test')
    d.locator('#password-toggle').click()
    assert d.locator('#password').get_attribute('type') == 'text'
    assert d.locator('#password-toggle').inner_text() == 'Hide'
    assert d.locator('#password-toggle').get_attribute('aria-label') == 'Hide password'
    assert d.locator('#password-toggle').get_attribute('aria-pressed') == 'true'
    d.locator('#password-toggle').click()
    assert d.locator('#password').get_attribute('type') == 'password'
    assert d.locator('#password-toggle').get_attribute('aria-pressed') == 'false'
    record('Password show/hide toggle flips the input type with accurate labels')

    # The autofill fix must survive in the stylesheet: Chrome's blue wash is
    # replaced by the warm palette.
    css = d.evaluate("async () => (await (await fetch('/static/app.css?v=login-9')).text())")
    assert 'input:-webkit-autofill' in css and '#FAFBF9' in css
    record('Autofill override keeps the warm palette in the stylesheet')

    # Wrong password: generic error next to the password field, fields flagged.
    d.locator('#username').fill('alex.demo')
    d.locator('#password').fill('wrong-password-for-test')
    d.get_by_role('button', name='Sign in').click()
    expect(d.locator('#login-error')).to_be_visible()
    assert d.locator('#password').get_attribute('aria-invalid') == 'true'
    assert d.locator('#username').get_attribute('aria-invalid') == 'true'
    pw = d.locator('#password').bounding_box()
    err = d.locator('#login-error').bounding_box()
    assert err['y'] >= pw['y'] + pw['height'] - 2 and err['y'] - (pw['y'] + pw['height']) < 40, (pw, err)
    record('Wrong password shows the generic error directly below the password field and flags both fields')
    shot(d, 'login-desktop-error-en.png', full=False)
    dctx.close()

    # Successful sign-in for each demo role with username + password.
    for who, landing in (('alex', '/'), ('manager', '/'), ('owner', '/overview/')):
        ctx = browser.new_context(viewport={'width': 1440, 'height': 900})
        page = ctx.new_page()
        page.on('pageerror', lambda e: js_errors.append(str(e)))
        page.goto(BASE + '/login/')
        page.locator('#username').fill(f'{who}.demo')
        page.locator('#password').fill(PASSWORD)
        page.get_by_role('button', name='Sign in').click()
        expect(page).to_have_url(BASE + landing)
        ctx.close()
    record('Username and password sign in alex (employee), manager and owner to their existing landing pages')

    # Mobile: compact brand header; the full form fits the first screen unscrolled.
    mctx = browser.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True)
    m = mctx.new_page()
    m.on('pageerror', lambda e: js_errors.append(str(e)))
    m.goto(BASE + '/login/')
    expect(m.locator('#username')).to_be_visible()
    assert m.locator('.login-head').is_visible() and m.locator('.login-card').is_visible()
    assert m.locator('.login-panel, .login-mobile-brand').count() == 0
    assert no_overflow(m)
    button = m.get_by_role('button', name='Sign in').bounding_box()
    note = m.locator('.login-note').bounding_box()
    assert button['y'] + button['height'] <= 844, button
    assert note['y'] + note['height'] <= 844, note
    record('Mobile 390x844: brand head plus the complete form, button and note visible without scrolling')
    shot(m, 'login-mobile-first-screen-en.png', full=False)
    shot(m, 'login-mobile-en.png', full=True)
    # Mobile sign-in with the same form.
    m.locator('#username').fill('sam.demo')
    m.locator('#password').fill(PASSWORD)
    m.get_by_role('button', name='Sign in').tap()
    expect(m).to_have_url(BASE + '/')
    record('Mobile touch sign-in with username and password reaches the employee schedule')
    mctx.close()

    # iPad portrait: still the stacked layout, no overflow.
    tctx = browser.new_context(viewport={'width': 820, 'height': 1180})
    t = tctx.new_page()
    t.goto(BASE + '/login/')
    expect(t.locator('#username')).to_be_visible()
    assert no_overflow(t)
    shot(t, 'login-ipad-en.png', full=False)
    record('iPad portrait viewport renders without horizontal overflow (viewport simulation only)')
    tctx.close()

    # Login throttle: ten failures for one throwaway identity lock the form
    # out with 429 and a dedicated message; fields stay flagged. A unique
    # username per run keeps the in-process counter clean for other suites.
    import uuid as _uuid
    throttle_user = f'throttle-{_uuid.uuid4().hex[:8]}'
    tctx = browser.new_context(viewport={'width': 1440, 'height': 900})
    tpage = tctx.new_page()
    tpage.on('pageerror', lambda e: js_errors.append(str(e)))
    tpage.goto(BASE + '/login/')
    captured = []

    def _capture_login_response(response):
        if '/login/' in response.url:
            captured.append(response.status)

    tpage.on('response', _capture_login_response)
    for _ in range(10):
        tpage.locator('#username').fill(throttle_user)
        tpage.locator('#password').fill('wrong-password-for-test')
        tpage.get_by_role('button', name='Sign in').click()
        tpage.wait_for_load_state()
    # The re-rendered form is empty: refill before the attempt that must trip.
    tpage.locator('#username').fill(throttle_user)
    tpage.locator('#password').fill('wrong-password-for-test')
    tpage.get_by_role('button', name='Sign in').click()
    tpage.wait_for_load_state()
    assert captured and captured[-1] == 429, captured[-3:]
    expect(tpage.locator('#login-error')).to_contain_text('Too many attempts')
    assert tpage.locator('#username').get_attribute('aria-invalid') == 'true'
    assert tpage.locator('#password').get_attribute('aria-invalid') == 'true'
    shot(tpage, 'login-desktop-throttled.png', full=False)
    tctx.close()
    record('Ten failures lock the form out with 429, a clear message and flagged fields')

    assert not js_errors, js_errors
    record('No JavaScript page errors on the login page across all checks')
    browser.close()

(OUT / 'results.json').write_text(json.dumps({
    'run_at': datetime.now(timezone.utc).isoformat(), 'checks': results, 'screenshots': shots,
    'js_errors': js_errors,
    'not_verified': ['Physical iPhone Safari', 'Physical iPad Safari', 'Real keyboard and autofill UI on device',
                     'Brand logo and store/dish photo (assets not present in project)'],
}, indent=2, ensure_ascii=False))
print(f'{len(results)} checks PASS; {len(shots)} screenshots')
