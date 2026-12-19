"""Runs in a short-lived, network-restricted pod. No redirects or credential output."""

import base64
import http.client
import json
import re
import time
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import urlencode

PROXY = "/api/datasources/proxy/uid/tempo/api/"
ACCOUNTS = {"admin": "local-bootstrap", "viewer": "trace-viewer"}


def password(role):
    return Path("/" + role + "/password").read_text().strip()


def request(path, role="viewer", *, create=None, expected=200):
    headers = {"Accept": "application/json"}
    if role:
        auth = (ACCOUNTS[role] + ":" + password(role)).encode()
        headers["Authorization"] = "Basic " + base64.b64encode(auth).decode()
    if create:
        headers["Content-Type"] = "application/json"
    conn = http.client.HTTPConnection("grafana.tracing.svc", 3000, timeout=10)
    try:
        conn.request("POST" if create else "GET", path,
                     json.dumps(create) if create else None, headers)
        response = conn.getresponse()
        if response.status != expected:
            raise RuntimeError(f"Grafana HTTP {response.status}, expected {expected}")
        if path == "/login":
            # This value goes only to the launcher's private pipe. Neither
            # projected password is ever sent to the browser or console.
            for key, value in response.getheaders():
                if key.lower() == "set-cookie":
                    cookie = SimpleCookie(value).get("grafana_session")
                    if cookie and cookie["httponly"] and cookie["secure"]:
                        return cookie.value
            raise RuntimeError("Secure session missing")
        if expected == 200:
            blob = response.read(2**21 + 1)
            if len(blob) > 2**21:
                raise ValueError("Oversize response")
            return json.loads(blob)
    finally:
        conn.close()


def provision():
    # The Viewer secret is seeded once and survives Grafana pod replacement.
    # Never change an existing account whose identity/credentials don't match.
    users = request("/api/org/users", "admin")
    if not any(u["login"] == ACCOUNTS["viewer"] for u in users):
        request("/api/admin/users", "admin", create={
            "login": ACCOUNTS["viewer"], "name": "Trace Viewer",
            "email": "trace-viewer@example.invalid", "password": password("viewer"),
            "OrgId": 1,
        })


def authorize():
    user = request("/api/user")
    if user["login"] != ACCOUNTS["viewer"] or user["isGrafanaAdmin"] is not False:
        raise RuntimeError("Not a restricted viewer")
    if [o["role"] for o in request("/api/user/orgs")] != ["Viewer"]:
        raise RuntimeError("Unexpected organization access")
    ds = request("/api/datasources/uid/tempo")
    if ds["type"] != "tempo" or ds["access"] != "proxy" or ds["url"] != "http://tempo.tracing.svc:3200":
        raise RuntimeError("Unexpected datasource")
    for uid in ("guitar-traces", "guitar-trace"):
        board = request("/api/dashboards/uid/" + uid)
        if board["dashboard"]["uid"] != uid or any(
            board["meta"][key] for key in ("canSave", "canEdit", "canDelete", "canAdmin")
        ):
            raise RuntimeError("Unexpected dashboard grants")
    request("/api/user", None, expected=401)
    request(PROXY + "search", None, expected=401)
    request("/api/admin/settings", expected=403)


def query(expression):
    if re.fullmatch("[0-9a-fA-F]{1,32}", expression):
        for delay in (0, 2, 4, 8):
            time.sleep(delay)
            try:
                return request(PROXY + "traces/" + expression.zfill(32))
            except RuntimeError as exc:
                if str(exc) != "Grafana HTTP 404, expected 200" or delay == 8:
                    raise
    now = int(time.time())
    params = urlencode({"q": expression, "limit": 20, "start": max(SHOP_START, now - 1800), "end": now})
    return request(PROXY + "search?" + params)


def matches(trace):
    for group in trace.get("batches", trace.get("resourceSpans", [])):
        if not any(a["key"] == "service.name" and a["value"].get("stringValue") == "guitar-inventory"
                   for a in group["resource"]["attributes"]):
            continue
        for scope in group.get("scopeSpans", group.get("instrumentationLibrarySpans", [])):
            for span in scope["spans"]:
                if span["name"] == "inventory.reserve" and any(
                    a["key"] == "inventory.outcome" and a["value"].get("stringValue") == "reserved"
                    for a in span.get("attributes", [])
                ):
                    return True
    return False


def run(action, queries):
    if action == "install":
        provision()
    authorize()
    if action in ("install", "verify"):
        result = {"viewer": True, "anonymousDenied": True, "adminDenied": True}
        if action == "verify":
            found = query('{resource.service.name="guitar-inventory" && name="inventory.reserve"}')
            for item in found.get("traces", []):
                if matches(query(item["traceID"])):
                    result["inventory"] = item["traceID"]
                    break
            else:
                raise RuntimeError("No successful reservation in last 30 minutes")
    elif action == "open":
        result = request("/login", role=None, create={"user": ACCOUNTS["viewer"],
                                                     "password": password("viewer")})
    elif action == "batch":
        result = [query(q) for q in queries]
    elif action == "collect":
        result = [query(t["traceID"]) for t in query(queries[0]).get("traces", [])[:20]]
    else:
        result = query(queries[0])
    print(json.dumps(result))
