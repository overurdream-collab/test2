#!/usr/bin/env python3
"""Browser smoke for the local, seeded Pilot III workspace (never live data)."""
import argparse
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright, expect


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--base-url", required=True)
    p.add_argument("--chromium", default="/usr/bin/chromium")
    p.add_argument("--output", required=True, type=Path)
    a = p.parse_args()
    parsed = urlsplit(a.base_url)
    if parsed.scheme != "http" or parsed.hostname != "127.0.0.1" or parsed.username or parsed.path:
        p.error("supply only a local loopback origin without a path or credentials")
    a.output.mkdir(parents=True, exist_ok=True)
    blocked = []
    js_errors = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=a.chromium, args=["--disable-background-networking", "--no-sandbox"])
        for name, viewport in (("desktop", {"width": 1440, "height": 920}),
                               ("mobile", {"width": 393, "height": 850})):
            page = browser.new_page(viewport=viewport)
            page.on("pageerror", lambda error: js_errors.append(str(error)))
            page.route("**/*", lambda route:
                route.continue_() if route.request.url.startswith(a.base_url+"/")
                else (blocked.append(route.request.url), route.abort()))
            page.goto(a.base_url+"/ui/intelligence")
            expect(page.locator("html")).to_have_attribute("dir", "rtl")
            page.locator("#user").fill("exec_test_owner")
            page.locator("#password").fill("exec-only-synthetic-pass")
            page.locator("#loginBtn").click()
            expect(page.locator("#workArea")).to_be_visible()
            expect(page.locator("#sources option").first).to_contain_text("40")
            page.locator("[data-view=executive]").click()
            expect(page.locator("#view-executive")).to_have_attribute("dir", "rtl")
            page.locator("#execRun").click()
            out = page.locator("#executiveOutput")
            expect(out).to_contain_text("2,400")
            expect(out).to_contain_text("YER")
            expect(out).to_contain_text("USD")
            expect(out).not_to_contain_text("synthetic-private")
            page.screenshot(path=a.output/f"{name}-ar-spend.png", full_page=True)
            out.locator(".g8-exec-card button").first.click()
            expect(page.locator("#exec_evidence_currency")).to_have_value("USD")
            page.locator("#exec_evidence_currency").select_option("")
            page.locator("#exec_evidence_state").select_option("approved")
            out.locator("form button[type=submit]").click()
            expect(out).to_contain_text("1–20 / 40")
            out.get_by_role("button", name="التالي").click()
            expect(out).to_contain_text("21–40 / 40")
            expect(out).to_contain_text("معرّف المطالبة")
            expect(out).not_to_contain_text("synthetic-private")
            page.locator("#executiveLanguage").click()
            expect(page.locator("#view-executive")).to_have_attribute("dir", "ltr")
            page.locator("#execOperation").select_option("scenario")
            expect(out).to_be_empty()
            page.locator("#exec_services").fill("LAB")
            page.locator("#execRun").click()
            expect(out).to_contain_text("Hypothetical difference")
            expect(out).to_contain_text("120")
            page.screenshot(path=a.output/f"{name}-en-scenario.png", full_page=True)
            page.locator("#execOperation").select_option("query")
            page.locator("#exec_dimension").select_option("service")
            page.locator("#exec_currency").fill("USD")
            page.locator("#execRun").click()
            expect(out).to_contain_text("LAB")
            expect(out).not_to_contain_text("YER")
            page.locator("#execOperation").select_option("ask")
            page.locator("#exec_question").fill("Where does spending go?")
            page.locator("#execRun").click()
            expect(out).to_contain_text("LAB")
            page.locator("[data-view=summary]").click()
            expect(page.locator("#summaryForm")).to_be_visible()
            page.locator("#logout").click()
            page.locator("[data-view=executive]").click()
            expect(page.locator("#execRun")).to_be_disabled()
            expect(page.locator("#exec_question")).to_have_count(0)
            expect(page.locator("#loginSection")).to_be_visible()
            expect(out).to_be_empty()
            page.locator("#user").fill("exec_test_summary")
            page.locator("#password").fill("exec-only-synthetic-pass")
            page.locator("#loginBtn").click()
            expect(page.locator("#execRun")).to_be_enabled()
            expect(page.locator("#execOperation option")).to_have_count(1)
            page.locator("#execRun").click()
            expect(out).to_contain_text("2,400")
            expect(out.locator(".g8-exec-card button")).to_have_count(0)
            expect(out.locator("#exec_evidence_source")).to_have_count(0)
            page.close()
        browser.close()
    assert not blocked, blocked
    assert not js_errors, js_errors
    print("Executive browser: Arabic RTL, English LTR, desktop and mobile; verified source drilldown, scenario, filter, Ask, legacy summary and session clearing. No cross-origin requests.")


if __name__ == "__main__":
    main()
