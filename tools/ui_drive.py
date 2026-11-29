"""Real-click UI check: start the car, select FORWARD, throttle, screenshot. Server must be running."""
import sys, time
from playwright.sync_api import sync_playwright
out = sys.argv[1]
with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/chromium", args=["--no-sandbox"])
    page = b.new_page(viewport={"width": 1700, "height": 1050})
    errs = []
    page.on("pageerror", lambda e: errs.append(str(e)))
    page.goto("http://127.0.0.1:8642/"); time.sleep(2)
    def select_dev(dev):
        page.evaluate(f'document.querySelector("g[data-id={dev}]").dispatchEvent(new MouseEvent("click",{{bubbles:true}}))')
        time.sleep(0.4)
    side = "#side-content"
    select_dev("STARTUP_SWITCH"); page.select_option(f"{side} select", "ON")
    t0 = time.time()
    while time.time() - t0 < 240:
        txt = page.evaluate("document.getElementById(\"bench-svg\").textContent")
        if "MONITORING" in txt: break
        time.sleep(2)
    print("startup wall s:", round(time.time() - t0), "MONITORING" in txt)
    time.sleep(4)
    select_dev("BRAKE_SENSOR"); page.click(f"{side} .ctrl-row button")
    time.sleep(1)
    select_dev("DRD"); page.click(f"{side} button:has-text('Drive ▶')")
    time.sleep(1.5)
    select_dev("BRAKE_SENSOR"); page.click(f"{side} .ctrl-row button")
    select_dev("PEDAL_SENSOR")
    page.evaluate(f'''(() => {{ const r = document.querySelector("{side} input[type=range]"); r.value = 70;
        r.dispatchEvent(new Event("input", {{bubbles:true}})); r.dispatchEvent(new Event("change", {{bubbles:true}})); }})()''')
    time.sleep(15)
    select_dev("DRD"); time.sleep(1)
    page.screenshot(path=out)
    print("page errors:", errs or "none")
    b.close()
