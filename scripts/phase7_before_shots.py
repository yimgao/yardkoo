"""One-time capture of the PRE-phase-7 UI for before/after comparison.
Run against the isolated 8766 server. Old UI disappears once phase 7 lands."""
import os, sys
from pathlib import Path
ROOT = Path('/Users/yimgao/Downloads/Yardkoo_Greenfield_Context')
os.environ['DJANGO_SETTINGS_MODULE'] = 'yardkoo.settings'
os.environ['YARDKOO_DB'] = str(ROOT / 'data/ui-test.sqlite3')
from playwright.sync_api import sync_playwright, expect
BASE = 'http://127.0.0.1:8766'
OUT = ROOT / 'test-results/phase7/before'
OUT.mkdir(parents=True, exist_ok=True)
WEEK = '2030-04-06'  # a fresh Monday for availability rendering
with sync_playwright() as p:
    browser = p.chromium.launch()
    def login(name, viewport):
        ctx = browser.new_context(viewport=viewport)
        page = ctx.new_page()
        page.goto(BASE + '/login/')
        page.locator('#username').fill(name + '.demo')
        page.locator('#password').fill('Yardkoo-demo-2026!')
        page.get_by_role('button', name='Sign in').click()
        expect(page).to_have_url(BASE + ('/overview/' if name == 'owner' else '/'))
        return ctx, page
    # Employee availability form, mobile, before.
    _, a = login('alex', {'width': 390, 'height': 844})
    a.goto(BASE + '/')
    a.wait_for_timeout(1200)
    a.screenshot(path=str(OUT / 'before-employee-availability-mobile.png'), full_page=True)
    # Manager schedule workspace, desktop, before.
    _, m = login('manager', {'width': 1440, 'height': 1000})
    m.locator('#week').fill(WEEK)
    m.locator('#week').dispatch_event('change')
    m.wait_for_timeout(800)
    m.screenshot(path=str(OUT / 'before-manager-schedule-desktop.png'), full_page=True)
    # Sidebar account area close-up.
    m.locator('.sidebar-bottom').screenshot(path=str(OUT / 'before-sidebar-account.png'))
    # Owner overview mobile, before.
    _, o = login('owner', {'width': 390, 'height': 844})
    o.wait_for_timeout(1200)
    o.screenshot(path=str(OUT / 'before-owner-overview-mobile.png'), full_page=True)
    browser.close()
print('before shots saved to', OUT)
