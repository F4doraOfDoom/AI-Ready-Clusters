"""Playwright exercise against the generated sandbox. Never log auth exchanges."""

import json
import os
import re
import traceback

import httpx
from playwright.sync_api import sync_playwright

from library import ns, run, secret, verify_owner

base = "http://127.0.0.1:19809"
url = base + "/api/employee"


def stored_item():
    """Check committed data inside Catalog without exporting a database credential."""
    query = """from storage import connect
import json
with connect() as db:
    items=db.execute("select data from aggregate_state").fetchone()[0]["items"]
    item=next(p for p in items if p["sku"]=="GC-02")
    print(json.dumps([item["name"],item["price_cents"]]))"""
    return json.loads(
        run("exec", "deploy/guitar-catalog", "-c", "app", "--", "python", "-c", query, ns=ns)
    )


def sign(browser, user, width):
    ctx = browser.new_context(viewport={"width": width, "height": 844})
    page = ctx.new_page()
    if user == "alice":

        def denied(route):
            r = route.fetch(
                method="PATCH", headers={**route.request.headers, "origin": base}, post_data="{}"
            )
            assert r.status == 403
            print("Non-editor PATCH rejected", flush=True)
            route.continue_()

        page.route(url, denied)
    page.set_default_timeout(12000)
    page.goto(base)
    entry = page.get_by_role("link", name="Employee sign-in", exact=True)
    box = entry.bounding_box()
    assert box and box["height"] >= 44 and box["x"] + box["width"] <= width
    entry.click()
    page.locator("#login").click()
    page.fill("#username", user)
    page.fill("#password", secret("ad-users")[user])
    page.click("#kc-login")
    page.locator("#status").filter(
        has_text=re.compile("Signed in|Changes appear|failed")
    ).wait_for()
    print(user, page.locator("#status").inner_text(), flush=True)
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    return page


def test(browser):
    with httpx.Client(trust_env=False) as visitor:

        def item():
            return next(p for p in visitor.get(base + "/api/guitars").json() if p["sku"] == "GC-02")

        original = item()
        assert (
            visitor.patch(
                url, json={}, headers={"Origin": base, "X-Verified-User": "casey"}
            ).status_code
            == 401
        )
        check = """import http.client
c=http.client.HTTPConnection('127.0.0.1',8000,timeout=4)
c.request('PATCH','/employee','{}',{'X-Verified-User':'casey'})
assert c.getresponse().status==401"""
        run("exec", "deploy/guitar-catalog", "-c", "app", "--", "python", "-c", check, ns=ns)
        print("Anonymous and direct header-only mutation rejected", flush=True)
        denied = sign(browser, "alice", 1440)
        assert "does not have" in denied.locator("#status").inner_text()
        assert denied.locator("form").is_hidden()
        denied.context.close()
        page = sign(browser, "casey", 390)
        page.select_option("#product", index=1)
        for invalid in [
            dict(name=" ", price_cents=500),
            dict(name="Sample", price_cents=0),
            dict(name="Sample", price_cents=1.5),
            dict(name="Sample", price_cents=500, stock=1),
        ]:
            assert (
                page.evaluate("async data=> (await api(data)).status", dict(invalid, sku="GC-02"))
                == 422
            )
        assert item() == original

        def edit(name, price):
            page.fill("#name", name)
            page.fill("#price", f"{price / 100:.2f}")
            with page.expect_response(
                lambda r: r.url == url and r.request.method == "PATCH"
            ) as res:
                page.click("#save")
            assert res.value.status == 200
            page.locator("#save:enabled").wait_for()
            assert item() == dict(original, name=name, price_cents=price)
            assert stored_item() == [name, price]

        try:
            edit("Harbor Studio", original["price_cents"] + 125)
            public = browser.new_page()
            public.goto(base + "/guitars/GC-02")
            public.get_by_role("heading", name="Harbor Studio").wait_for()
            expected = f"${(original['price_cents'] + 125) / 100:,.2f}"
            assert public.locator("#detail .price").inner_text() == expected
            public.close()
            print(
                "Saved price and name visible on fresh anonymous read and product page", flush=True
            )
        finally:
            edit(original["name"], original["price_cents"])
        if os.getenv("EMPLOYEE_SCREENSHOT"):
            page.screenshot(path=os.environ["EMPLOYEE_SCREENSHOT"], full_page=True)
        page.click("#exit")
        assert page.locator("form").is_hidden()
        print("PASS employee editor and rollback")


if __name__ == "__main__":
    verify_owner()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(
                headless=True, **({"channel": "chrome"} if os.getenv("LOCAL_CHROME") else {})
            )
            test(browser)
            browser.close()
    except Exception as err:
        print(
            type(err).__name__,
            [
                f.lineno
                for f in traceback.extract_tb(err.__traceback__)
                if f.filename.endswith("employee_check.py")
            ],
        )
        raise SystemExit(1)
