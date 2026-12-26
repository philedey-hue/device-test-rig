"""Open one public page on one virtual device, tap what was asked, save screenshots and console errors."""
import ipaddress
import json
import os
import socket
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

APPIUM = "http://127.0.0.1:4723"

# Catches errors raised after the page has loaded, on browsers that will not hand over their own log.
HOOK = """
if (!window.__rig) {
  window.__rig = [];
  addEventListener('error', e => __rig.push('error: ' + (e.message || (e.target && e.target.src) || 'load failed')), true);
  addEventListener('unhandledrejection', e => __rig.push('unhandled rejection: ' + e.reason));
  const real = console.error;
  console.error = function (...a) { __rig.push('console.error: ' + a.join(' ')); real.apply(console, a); };
}
"""

FIND_BY_TEXT = """
const want = arguments[0].toLowerCase();
const all = document.querySelectorAll('a,button,summary,label,[role=button],[onclick],input[type=button],input[type=submit]');
return [...all].find(e => e.getClientRects().length &&
  (e.innerText || e.value || e.getAttribute('aria-label') || '').trim().toLowerCase().includes(want)) || null;
"""


def check_url(url):
    """Only public https pages: everything this produces can be seen by anyone."""
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname or ""
    if parts.scheme != "https" or "." not in host or parts.username or parts.password:
        sys.exit("Refused: give a public https:// address with no sign-in details in it.")
    for info in socket.getaddrinfo(host, 443):
        if not ipaddress.ip_address(info[4][0]).is_global:
            sys.exit("Refused: that host is not on the public internet.")


def simulator(kind):
    """Newest available iPhone or iPad simulator on this runner: (udid, name, iOS version)."""
    data = json.loads(subprocess.check_output(["xcrun", "simctl", "list", "devices", "available", "-j"]))
    found = []
    for runtime, devices in data["devices"].items():
        if ".iOS-" not in runtime:
            continue
        version = tuple(int(x) for x in runtime.split(".iOS-")[1].split("-"))
        found += [(version, d["name"], d["udid"]) for d in devices if d["name"].startswith(kind)]
    if not found:
        sys.exit("No %s simulator on this runner." % kind)
    version, name, udid = max(found)
    return udid, name, ".".join(map(str, version))


def wait_for_appium():
    for _ in range(90):
        try:
            urllib.request.urlopen(APPIUM + "/status", timeout=5)
            return
        except OSError:
            time.sleep(2)
    sys.exit("The device driver (Appium) did not start.")


def make_driver(target):
    if target == "mac-safari":
        from selenium import webdriver
        options = webdriver.SafariOptions()
        options.page_load_strategy = "none"  # a page with live audio may never "finish loading" (26 Dec 2026)
        driver = webdriver.Safari(options=options)
        driver.set_window_rect(0, 0, 1024, 700)  # the runner screen is only 1024x768 (26 Dec 2026)
        return driver, "Safari on macOS", None

    from appium import webdriver
    wait_for_appium()
    if target in ("iphone", "ipad"):
        from appium.options.ios import XCUITestOptions
        udid, name, version = simulator("iPhone" if target == "iphone" else "iPad")
        options = XCUITestOptions().load_capabilities({
            "platformName": "iOS",
            "browserName": "Safari",
            "appium:udid": udid,
            "appium:showSafariConsoleLog": False,
            "appium:nativeWebTap": True,            # a real touch, not a scripted click
            "appium:nativeWebScreenshot": True,     # what the screen shows, not what the page thinks it drew
            "appium:wdaLaunchTimeout": 600000,
            "appium:simulatorStartupTimeout": 600000,   # a first boot on a hosted runner can pass the 2 minute default
            "appium:webviewConnectTimeout": 120000,     # Safari can take far longer than the few seconds allowed by default
            "appium:newCommandTimeout": 300,
        })
        return webdriver.Remote(APPIUM, options=options), "%s, iOS %s (simulator)" % (name, version), "safariConsole"

    from appium.options.android import UiAutomator2Options
    options = UiAutomator2Options().load_capabilities({
        "platformName": "Android",
        "browserName": "Chrome",
        "appium:nativeWebScreenshot": True,
        "appium:newCommandTimeout": 300,
        "goog:loggingPrefs": {"browser": "ALL"},
        # without this the emulator can show <canvas> pictures as solid black (26 Dec 2026)
        "goog:chromeOptions": {"args": ["--disable-accelerated-2d-canvas"]},
    })
    return webdriver.Remote(APPIUM, options=options), "Chrome on Android (emulator)", "browser"


def main():
    if sys.argv[1:] == ["--boot"]:  # its own step: a first boot can take many minutes
        udid, name, version = simulator("iPhone" if os.environ["TARGET"] == "iphone" else "iPad")
        print("Booting %s, iOS %s" % (name, version), flush=True)
        subprocess.run(["xcrun", "simctl", "bootstatus", udid, "-b"], check=True, timeout=900)
        return
    target = os.environ["TARGET"]
    url = os.environ["URL"].strip()
    taps = [t.strip() for t in os.environ.get("TAPS", "").split("|") if t.strip()]
    wait = min(max(int(os.environ.get("WAIT") or 10), 1), 60)
    way = os.environ.get("ORIENTATION") or "portrait"
    check_url(url)

    out = Path("out") / target
    out.mkdir(parents=True, exist_ok=True)
    driver, label, log_type = make_driver(target)
    summary = ["Device: " + label, "Page: " + url]
    console = []
    failed = False

    def settle(shot):
        if target == "mac-safari":  # its screenshots can come out blank: bring Safari forward, and capture the screen too
            subprocess.run(["osascript", "-e", 'tell application "Safari" to activate'], timeout=60, check=False)
        time.sleep(wait)
        if target == "mac-safari":
            subprocess.run(["screencapture", "-x", str(out / (shot + "-screen.png"))], timeout=60, check=False)
        driver.save_screenshot(str(out / (shot + ".png")))
        summary.append("%s: page area %s" % (shot, driver.execute_script("return innerWidth + 'x' + innerHeight;")))
        console.extend(driver.execute_script("const x = window.__rig || []; window.__rig = window.__rig && []; return x;"))

    try:
        if way != "portrait" and target == "mac-safari":
            summary.append("Mac Safari cannot be turned: desktop window used.")
        elif way == "landscape":
            driver.orientation = "LANDSCAPE"
        driver.get(url)
        if target == "mac-safari":  # get() returns at once: wait for the page itself to be there
            for _ in range(60):
                time.sleep(1)
                if driver.execute_script("return location.href !== 'about:blank' && document.readyState !== 'loading';"):
                    break
        driver.execute_script(HOOK)
        settle("00-loaded")
        if target == "mac-safari":  # temporary: why are the pictures blank?
            summary.append("probe: " + driver.execute_script(
                "const e = document.elementFromPoint(innerWidth/2, innerHeight/2); return [document.visibilityState, document.readyState,"
                "'text ' + document.body.innerText.length, 'middle ' + (e ? e.tagName + ' opacity ' + getComputedStyle(e).opacity : 'none'),"
                "'body opacity ' + getComputedStyle(document.body).opacity, 'bg ' + getComputedStyle(document.body).backgroundColor, 'height ' + document.body.scrollHeight].join(', ');"))
            driver.execute_script("scrollBy(0, 300);")
            settle("00-scrolled")
            driver.execute_script("scrollTo(0, 0);")
        for number, tap in enumerate(taps, 1):
            driver.execute_script(HOOK)
            if tap.startswith("css="):
                element = driver.execute_script("return document.querySelector(arguments[0]);", tap[4:])
            else:
                element = driver.execute_script(FIND_BY_TEXT, tap)
            if element is None:
                summary.append("Tap %d FAIL: nothing on the page matches '%s'" % (number, tap))
                failed = True
            else:
                driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", element)
                element.click()
                summary.append("Tap %d OK: '%s'" % (number, tap))
            settle("%02d-after-tap" % number)
        if way == "both" and target != "mac-safari":
            driver.orientation = "LANDSCAPE"
            driver.execute_script(HOOK)
            settle("%02d-landscape" % (len(taps) + 1))
    except Exception as error:  # keep whatever was captured, and say what broke
        summary.append("FAIL: %s: %s" % (type(error).__name__, str(error).split("\n")[0]))
        failed = True
    finally:
        if log_type:
            try:
                console.extend("%s: %s" % (e.get("level"), e.get("message")) for e in driver.get_log(log_type))
            except Exception as error:
                summary.append("Browser log not available (%s); only errors after load are listed." % type(error).__name__)
        else:
            summary.append("Mac Safari gives no browser log: only errors raised after load are listed.")
        driver.quit()

    summary.append("Console lines: %d" % len(console))
    (out / "console.txt").write_text("\n".join(console) + "\n", encoding="utf-8")
    (out / "summary.txt").write_text("\n".join(summary) + "\n", encoding="utf-8")
    print("\n".join(summary))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
