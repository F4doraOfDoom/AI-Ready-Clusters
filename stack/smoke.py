"""Read-only checks for a retained Guitar Co storefront on the Mac loopback forward."""

import json
import sys
from http.client import HTTPConnection, HTTPException
from pathlib import Path

HOST, PORT = "127.0.0.1", 19809
ORIGIN = f"http://{HOST}:{PORT}"
SHOP = Path(__file__).resolve().parent / "shop"
SKUS = tuple(f"GC-{number:02d}" for number in range(1, 7))
LIMIT = 128 * 1024


def get(path: str, *media_types: str) -> bytes:
    # A direct connection ignores proxy variables and never follows redirects.
    connection = HTTPConnection(HOST, PORT, timeout=6)
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        if response.status != 200:
            raise SystemExit(f"FAIL {path} returned HTTP {response.status}")
        if response.headers.get_content_type() not in media_types:
            raise SystemExit(f"FAIL {path} unexpected content type")
        body = response.read(LIMIT + 1)
        if not body or len(body) > LIMIT:
            raise SystemExit(f"FAIL {path} unexpected response size")
        return body
    except (OSError, HTTPException):
        raise SystemExit(f"FAIL {path} loopback request failed") from None
    finally:
        connection.close()


def check_catalog() -> None:
    fixture = json.loads((SHOP / "catalog.json").read_bytes())
    expected = {item["sku"]: item for item in fixture}
    rows = json.loads(get("/api/guitars", "application/json"))
    if sorted(expected) != list(SKUS) or not isinstance(rows, list) or len(rows) != len(SKUS):
        raise SystemExit("FAIL expected six catalog items")
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("sku"), str):
            raise SystemExit("FAIL malformed catalog item")
        original = expected.pop(row["sku"], None)
        if original is None or row.keys() != original.keys() | {"stock"}:
            raise SystemExit("FAIL unexpected SKU, duplicate or catalog fields")
        # Employee edits and reservations survive restarts. Only compare immutable fields.
        if any(row[key] != original[key] for key in ("category", "color", "specs")):
            raise SystemExit("FAIL product details differ from fixture")
        name, price, stock = row["name"], row["price_cents"], row["stock"]
        if not isinstance(name, str) or not name.strip() or len(name) > 60:
            raise SystemExit("FAIL invalid product name")
        if type(price) is not int or not 1 <= price <= 9_999_999:
            raise SystemExit("FAIL invalid price")
        if type(stock) is not int or stock < 0:
            raise SystemExit("FAIL invalid stock")
    print("PASS six catalog items and live stock")


def main() -> None:
    if sys.argv[1:] not in ([], ["--url", ORIGIN]):
        raise SystemExit(f"Usage: python3 stack/smoke.py [--url {ORIGIN}]")
    home = get("/", "text/html")
    markers = (b"Guitar Co", b"/assets/shop.css", b"/assets/shop.js", b'id="item"')
    if not all(marker in home for marker in markers):
        raise SystemExit("FAIL storefront HTML")
    check_catalog()
    # The browser selects the product from the URL after loading the same HTML shell.
    if get("/guitars/GC-02", "text/html") != home:
        raise SystemExit("FAIL direct product page")
    print("PASS storefront and direct product page")
    assets = {"shop.css": ("text/css",), "shop.js": ("application/javascript", "text/javascript")}
    assets.update({sku + ".svg": ("image/svg+xml",) for sku in SKUS})
    for name, types in assets.items():
        if get("/assets/" + name, *types) != (SHOP / "web" / name).read_bytes():
            raise SystemExit(f"FAIL {name} differs from checkout")
    print("PASS stylesheet, script and six illustrations")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        raise SystemExit("FAIL unreadable fixture, asset or catalog JSON") from None
