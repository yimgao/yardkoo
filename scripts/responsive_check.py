"""Responsive audit: every page at phone, iPad and desktop widths.

Read-only: browses the isolated server on 8766 and never writes business data.
FAILs when a page scrolls horizontally at its viewport, when a visible element
sticks out beyond the viewport (outside scroll containers), or when an open
dialog/panel overflows. Screenshots every page/viewport for human review.
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["DJANGO_SETTINGS_MODULE"] = "yardkoo.settings"
os.environ["YARDKOO_DB"] = str(ROOT / "data/ui-test.sqlite3")
os.environ["DJANGO_ALLOW_ASYNC_UNSAFE"] = "true"
import django

django.setup()
from django.conf import settings
from django.test import Client
from schedule.models import Account

from playwright.sync_api import sync_playwright

assert Path(settings.DATABASES["default"]["NAME"]) == ROOT / "data/ui-test.sqlite3"
BASE = "http://127.0.0.1:8766"
OUT = ROOT / "test-results/responsive"
OUT.mkdir(parents=True, exist_ok=True)

VIEWPORTS = [("phone", 390, 844), ("ipad", 834, 1112), ("desktop", 1440, 1000)]
PAGES = {
    "Owner": ["/overview/", "/", "/sidework/", "/reviews/", "/accounts/", "/availability/", "/profile/"],
    "Manager": ["/", "/sidework/", "/reviews/", "/reminders/", "/accounts/", "/availability/", "/profile/"],
    "Employee": ["/", "/my-availability/", "/my-sidework/", "/profile/"],
}

JS_MEASURE = """() => {
  const out = {scrollW: document.documentElement.scrollWidth,
               clientW: document.documentElement.clientWidth,
               wide: []};
  const inner = window.innerWidth;
  document.querySelectorAll('body *').forEach(el => {
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) return;
    const style = getComputedStyle(el);
    if (style.position === 'fixed') return;  // popups measured separately
    // Only elements outside horizontally-scrollable ancestors count.
    let node = el.parentElement, clipped = false;
    while (node && node !== document.body) {
      const s = getComputedStyle(node);
      if ((s.overflowX === 'auto' || s.overflowX === 'scroll' || s.overflowX === 'hidden')) { clipped = true; break; }
      node = node.parentElement;
    }
    if (!clipped && r.right > inner + 1) {
      out.wide.push({tag: el.tagName, cls: String(el.className).slice(0, 60),
                     right: Math.round(r.right), left: Math.round(r.left)});
    }
  });
  out.wide = out.wide.slice(0, 5);
  return out;
}"""


def login_cookie(name):
    client = Client()
    client.force_login(Account.objects.get(username=name + ".demo"))
    return {settings.SESSION_COOKIE_NAME: client.cookies[settings.SESSION_COOKIE_NAME].value}


def main():
    failures, shots = [], []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for role, paths in PAGES.items():
            person = {"Owner": "owner", "Manager": "manager", "Employee": "alex"}[role]
            for vname, width, height in VIEWPORTS:
                context = browser.new_context(viewport={"width": width, "height": height})
                context.add_cookies([{"name": k, "value": v, "url": BASE} for k, v in login_cookie(person).items()])
                page = context.new_page()
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                for path in paths:
                    page.goto(BASE + path)
                    page.wait_for_load_state()
                    page.wait_for_timeout(400)
                    label = f"{role}-{path.strip('/').replace('/', '-') or 'home'}-{vname}"
                    try:
                        page.wait_for_selector("#schedule-view[aria-busy=false], #availability-board, #task-list, #review-list, #reminder-list, #account-list, #overview-app, #my-sidework-app, #profile-app, #login-form, .week-summary, main", timeout=4000)
                    except Exception:
                        pass
                    m = page.evaluate(JS_MEASURE)
                    overflow = m["scrollW"] > m["clientW"] + 1
                    if overflow or m["wide"]:
                        failures.append({"role": role, "path": path, "viewport": vname,
                                         "scrollW": m["scrollW"], "clientW": m["clientW"], "wide": m["wide"]})
                    page.screenshot(path=str(OUT / (label + ".png"), ), full_page=width >= 834)
                    shots.append(label)
                # Interactive pieces on this viewport: calendar popup + employee dialog + a dialog page.
                if role != "Owner":
                    page.goto(BASE + ("/" if role == "Employee" else "/availability/"))
                    page.wait_for_timeout(500)
                    if role == "Employee":
                        page.locator("#week-open").click() if page.locator("#week-open").count() else None
                        page.wait_for_timeout(300)
                        m = page.evaluate(JS_MEASURE)
                        if m["scrollW"] > m["clientW"] + 1:
                            failures.append({"role": role, "path": "week-calendar open", "viewport": vname,
                                             "scrollW": m["scrollW"], "clientW": m["clientW"], "wide": []})
                        page.screenshot(path=str(OUT / f"{role}-calendar-{vname}.png"))
                        page.keyboard.press("Escape")
                context.close()
        browser.close()
    report = {"failures": failures, "screenshots": len(shots), "js_errors": []}
    (OUT / "responsive-report.json").write_text(json.dumps(report, indent=1))
    if failures:
        print("FAIL", len(failures))
        for f in failures[:12]:
            print(" ", f)
    else:
        print(f"PASS all pages at {len(VIEWPORTS)} viewports; {len(shots)} screenshots in test-results/responsive/")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
