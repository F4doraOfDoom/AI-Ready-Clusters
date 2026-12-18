"""Exercise only a private loopback listener using its real SNI, Host and CA.

The browser transport below supplies the private DNS mapping and CA without
changing host trust settings. All responses come from the live Envoy listener.
"""

import argparse
import http.client
import json
from pathlib import Path
import socket
import ssl


from release import bundle


class Origin:
    def __init__(self, host, port, ca):
        self.host = host
        self.port = port
        self.tls = ssl.create_default_context(cafile=ca)

    def fetch(self, path, method="GET", host=None, headers=None, body=None):
        conn = http.client.HTTPSConnection(self.host, context=self.tls, timeout=6)
        with socket.create_connection(("127.0.0.1", self.port), timeout=6) as raw:
            conn.sock = self.tls.wrap_socket(raw, server_hostname=self.host)
            try:
                conn.request(
                    method, path, body, headers={"Host": host or self.host, **(headers or {})}
                )
                reply = conn.getresponse()
                return reply.status, dict(reply.getheaders()), reply.read(512 * 1024)
            finally:
                conn.close()


def check(origin):
    files, paths = bundle()
    types = {
        ".html": "text/html",
        ".js": "application/javascript",
        ".css": "text/css",
        ".svg": "image/svg+xml",
        ".json": "application/json",
    }
    for path, file in paths.items():
        status, headers, body = origin.fetch(path)
        assert status == 200 and body == files[file].encode(), (path, status)
        headers = {k.lower(): v for k, v in headers.items()}
        assert headers["content-type"].split(";")[0] == types[Path(file).suffix]
        assert headers["x-content-type-options"] == "nosniff" and "set-cookie" not in headers
        assert "frame-ancestors 'none'" in headers["content-security-policy"]
    print(f"PASS {len(paths)} responses match the reviewed bytes and MIME types")
    forbidden = [
        "/employee",
        "/employee/",
        "/api/employee",
        "/assets/employee.html",
        "/assets/employee.js",
        "/assets/employee.css",
        "/mcp",
        "/catalog",
        "/admin/",
        "/realms/chain",
        "/api",
        "/api/v1/namespaces",
        "/api/guitars?debug=1",
        "/metrics",
        "/health",
        "/items",
        "/api/guitars/",
        "/guitars/GC-07",
        "/assets/index.html",
        "/openapi.json",
        "/docs",
        "/nginx.conf",
    ]
    assert len(paths) == 16
    for path in forbidden:
        assert origin.fetch(path)[0] in (400, 403, 404, 405), path
    for path in [*forbidden, *paths]:
        for method in ["POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD", "TRACE"]:
            assert origin.fetch(path, method)[0] in (400, 403, 404, 405), (path, method)
    assert origin.fetch("/", host="elsewhere.invalid")[0] in (400, 403, 404, 421)
    assert origin.fetch("/", headers={"X-HTTP-Method-Override": "PATCH"})[0] in (400, 403, 404)
    assert (
        origin.fetch(
            "/api/employee", headers={"X-Verified-User": "casey", "X-Forwarded-Host": origin.host}
        )[0]
        == 404
    )
    assert origin.fetch("/", body=b"invalid")[0] in (400, 403, 404)
    print(
        f"PASS {len(forbidden)} denied paths, {7 * (len(forbidden) + len(paths))} method checks, wrong Host, spoofed headers and GET body"
    )


def browser(origin, folder):
    from playwright.sync_api import sync_playwright, expect

    base = "https://" + origin.host
    products = json.loads(origin.fetch("/api/guitars")[2])
    with sync_playwright() as p:
        chrome = p.chromium.launch(channel="chrome", headless=True)
        for width, height in ((390, 844), (1440, 960)):
            context = chrome.new_context(
                viewport={"width": width, "height": height}, service_workers="block"
            )
            errors = []

            def transport(route):
                req = route.request
                if not req.url.startswith(base + "/") or req.method != "GET":
                    errors.append("unexpected destination or method")
                    return route.abort()
                status, headers, body = origin.fetch(req.url.removeprefix(base))
                route.fulfill(status=status, headers=headers, body=body)

            context.route("**/*", transport)
            page = context.new_page()
            page.on("pageerror", lambda error: errors.append(type(error).__name__))
            page.goto(base + "/")
            cards = page.locator(".product")
            expect(cards).to_have_count(6)
            assert not page.locator('[href*="employee"]').count()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert page.evaluate(
                "Array.from(document.images).filter(i=>i.src).every(i=>i.complete&&i.naturalWidth>0)"
            )
            page.screenshot(path=folder / f"store-{width}.png", full_page=True)
            page.locator("#query").fill("Solstice")
            expect(cards).to_have_count(1)
            cards.first.locator(".favorite").click()
            page.locator("#query").fill("")
            page.reload()
            expect(page.locator("#total")).to_have_text("1")
            page.locator("#saved").click()
            expect(cards).to_have_count(1)
            expect(cards.first).to_have_attribute("data-sku", "GC-01")
            page.locator("#saved").click()
            expect(cards).to_have_count(6)
            for item in (products[0], products[3]):
                sku = item["sku"]
                page.locator(f'.product[data-sku="{sku}"] .open').click()
                expect(page).to_have_url(base + "/guitars/" + sku)
                page.reload()
                expect(page.locator("#detail h1")).to_have_text(item["name"])
                status = f"{item['stock']} in stock" if item["stock"] else "Sold out"
                expect(page.locator("#detail .stock")).to_have_text(status)
                page.get_by_role("link", name="Back to guitars").click()
                expect(cards).to_have_count(6)
            assert not errors, errors
            print(f"PASS Chrome {width}px, search, save, both stock states, detail reload and back")
            context.close()
        chrome.close()


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without optimization")
    parser = argparse.ArgumentParser()
    parser.add_argument("host")
    parser.add_argument("ca")
    parser.add_argument("--port", type=int, default=18779)
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    origin = Origin(args.host, args.port, args.ca)
    check(origin)
    if args.screenshots:
        args.screenshots.mkdir(exist_ok=True, parents=True)
        browser(origin, args.screenshots)
