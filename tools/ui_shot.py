"""Drive the running UI in headless Chromium: optional actions, then a screenshot + console errors.
Usage: python tools/ui_shot.py out.png [wait_s] [js_action ...]"""
import sys, time
from playwright.sync_api import sync_playwright
out = sys.argv[1]; wait = float(sys.argv[2]) if len(sys.argv) > 2 else 3
actions = sys.argv[3:]
with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/chromium", args=["--no-sandbox"])
    page = b.new_page(viewport={"width": 1700, "height": 1050})
    errors = []
    page.on("console", lambda m: errors.append(f"{m.type}: {m.text}") if m.type in ("error", "warning") else None)
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.goto(f"http://127.0.0.1:{__import__('os').environ.get('ELEC_PORT', '8642')}/")
    time.sleep(2)
    for a in actions:
        if a.startswith("sleep:"):
            time.sleep(float(a[6:]))
        elif a.startswith("click:"):
            page.click(a[6:])
        else:
            page.evaluate(a)
    time.sleep(wait)
    page.screenshot(path=out)
    print("\n".join(errors[:20]) or "no console errors")
    b.close()
