"""Read-only browser acceptance for Guitar Co. Run with a loopback URL and .png path."""
from pathlib import Path
import sys, os
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright, expect


def price(cents):
    return ("${:,.2f}".format(cents / 100)).removesuffix(".00")


def run(base, screenshot):
    parsed = urlsplit(base)
    if (parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "localhost", "::1")
            or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in ("", "/")):
        raise ValueError("Use the storefront's HTTP loopback origin")
    if not __debug__:
        raise RuntimeError("Run Python without optimization")
    base = base.rstrip("/")
    screenshot = Path(screenshot)
    screenshot.parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        chrome = playwright.chromium
        use_installed = os.getenv("LOCAL_CHROME") == "1"
        browser = chrome.launch(channel="chrome" if use_installed else None, headless=True,
                                args=["--disable-background-networking", "--no-first-run"])
        try:
            for width, height in ((1440, 960), (390, 844)):
                ctx = browser.new_context(viewport={"width": width, "height": height},
                                          reduced_motion="reduce", service_workers="block")
                page = ctx.new_page()
                errors, external = [], []
                page.on("pageerror", lambda error: errors.append(type(error).__name__))

                def local_only(route):
                    req = route.request
                    if req.url.startswith(base + "/") and req.method == "GET":
                        route.continue_()
                    else:
                        external.append(req.method)
                        route.abort()

                ctx.route("**/*", local_only)
                with page.expect_response(base + "/api/guitars", timeout=18000) as event:
                    page.goto(base + "/")
                assert event.value.ok, event.value.status
                items = {row["sku"]: row for row in event.value.json()}
                assert sorted(items) == [f"GC-{i:02d}" for i in range(1, 7)]
                assert items["GC-01"]["stock"] > 0
                cards = page.locator(".product")
                expect(cards).to_have_count(len(items))
                for sku, row in items.items():
                    card = page.locator(f'.product[data-sku="{sku}"]')
                    expect(card.locator("h2")).to_have_text(row["name"])
                    expect(card.locator(".price")).to_have_text(price(row["price_cents"]))
                    expect(card.locator(".finish")).to_have_text(row["category"] + " · " + row["color"])
                    assert card.locator(".badge").is_visible() == (row["stock"] == 0)
                page.wait_for_function("Array.from(document.images).every(i=>i.complete&&i.naturalWidth>0)")
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
                capture = screenshot if width > 600 else screenshot.with_name(screenshot.stem + "-mobile.png")
                page.screenshot(path=str(capture), full_page=True)
                for category in ("Acoustic", "Bass", "Electric"):
                    page.get_by_role("button", name=category, exact=True).click()
                    count = sum(row["category"] == category for row in items.values())
                    expect(cards).to_have_count(count)
                    assert all(category in t for t in cards.locator(".finish").all_text_contents())
                page.get_by_role("button", name="All guitars", exact=True).click()
                search = page.get_by_role("searchbox")
                search.fill("nothing-found-test")
                expect(cards).to_have_count(0)
                page.get_by_role("button", name="Show all guitars").click()
                search.fill(items["GC-01"]["name"].lower())
                expect(cards).to_have_count(1)
                cards.first.locator(".favorite").click()
                search.fill("")
                page.locator("#saved").click()
                expect(cards).to_have_count(1)
                page.locator("#saved").click()
                expect(cards).to_have_count(6)
                for sku in ("GC-01", "GC-04"):
                    row = items[sku]
                    page.locator(f'.product[data-sku="{sku}"] .open').click()
                    expect(page).to_have_url(base + "/guitars/" + sku)
                    expect(page.locator("#detail h1")).to_have_text(row["name"])
                    expect(page.locator("#detail .price")).to_have_text(price(row["price_cents"]))
                    expect(page.locator("#detail li")).to_have_text(row["specs"])
                    status = f'{row["stock"]} in stock' if row["stock"] else "Sold out"
                    expect(page.locator("#detail .stock")).to_have_text(status)
                    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
                    if sku == "GC-01":
                        page.reload()
                        expect(page.locator("#detail .stock")).to_have_text(status)
                        expect(page.locator("#detail .favorite")).to_have_attribute("aria-pressed", "true")
                        page.get_by_role("link", name="Back to guitars").click()
                    else:
                        page.go_back()
                    expect(page).to_have_url(base + "/")
                    expect(cards).to_have_count(6)
                assert not errors and not external, (errors, external)
                print(f"{width}px OK, 6 live catalog matches, category/search, saved, stock, details, reload and back")
                ctx.close()
        finally:
            browser.close()


if __name__ == "__main__":
    run(sys.argv[1], sys.argv[2])
