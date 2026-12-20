# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["mcp==1.26.0", "httpx==0.29.0"]
# ///
"""Check the public Guitar Co MCP endpoint from outside the cluster.

Run with --anonymous for the challenge and any advertised metadata.
Otherwise enter a fresh 90-second read token at the hidden terminal prompt.
The optional --quota check consumes a fresh Catalog allowance. This client
never renews a token, retries an operation or prints a response body.
"""

import asyncio
import getpass
import json
import logging
import os
import re
import sys
import time
import warnings

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

HOST = "mcp.uklisty.dev"
ORIGIN = f"https://{HOST}"
URL = ORIGIN + "/mcp"
RESOURCE_METADATA = ORIGIN + "/.well-known/oauth-protected-resource/mcp"
AUTH_METADATA = ORIGIN + "/.well-known/oauth-authorization-server/realms/agents"
ISSUER = ORIGIN + "/realms/agents"
OIDC = ISSUER + "/protocol/openid-connect/"
READS = {
    "catalog_items",
    "inventory_items",
    "orders_status",
    "payments_status",
    "fulfillment_status",
    "delivery_status",
}


def require(condition):
    if not condition:
        raise ValueError("Unexpected MCP response")


def client(posts, token=None):
    async def pin(request):
        require(request.headers["host"] == HOST)
        if token is None:
            require("authorization" not in request.headers)
            require(
                (request.method, str(request.url))
                in {("POST", URL), ("GET", RESOURCE_METADATA), ("GET", AUTH_METADATA)}
            )
        else:
            require(str(request.url) == URL and request.method in {"GET", "POST", "DELETE"})
        request.headers.pop("cookie", None)

    async def record(response):
        require(not response.is_redirect and "location" not in response.headers)
        if response.request.method == "POST":
            posts.append(response.status_code)

    headers = {"Accept": "application/json, text/event-stream"}
    if token:
        headers["Authorization"] = "Bearer " + token
    return httpx.AsyncClient(
        verify=True,
        trust_env=False,
        follow_redirects=False,
        headers=headers,
        timeout=12,
        event_hooks={"request": [pin], "response": [record]},
    )


def unique_fields(pairs):
    fields = dict(pairs)
    require(len(fields) == len(pairs))
    return fields


def advertises_metadata(headers):
    # Only two supported challenges. Neither permits commas or escapes inside
    # quoted values, additional authentication schemes, or repeated parameters.
    values = headers.get_list("www-authenticate")
    require(len(values) == 1)
    scheme, _, params = values[0].partition(" ")
    require(scheme.lower() == "bearer")
    fields = []
    for part in params.split(","):
        match = re.fullmatch(r'(realm|resource_metadata)\s*=\s*"([^"]*)"', part.strip())
        require(match)
        fields.append(match.groups())
    attrs = unique_fields(fields)
    require(attrs.get("realm") == "Guitar Co MCP")
    if "resource_metadata" not in attrs:
        return False
    require(attrs["resource_metadata"] == RESOURCE_METADATA)
    return True


async def document(http, url):
    async with http.stream("GET", url, headers={"Accept": "application/json"}) as response:
        require(response.status_code == 200)
        media_type = response.headers.get("content-type", "").split(";", 1)[0]
        require(media_type.strip().lower() == "application/json")
        raw = bytearray()
        async for chunk in response.aiter_bytes():
            require(len(raw) + len(chunk) <= 32768)
            raw.extend(chunk)
    data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_fields)
    require(isinstance(data, dict))
    return data


async def verify_metadata(http):
    # Compare advertised URLs as data. Never follow URLs from a response.
    resource = await document(http, RESOURCE_METADATA)
    require(
        resource
        == {
            "resource": URL,
            "authorization_servers": [ISSUER],
            "scopes_supported": ["openid"],
            "bearer_methods_supported": ["header"],
        }
    )
    server = await document(http, AUTH_METADATA)
    expected = {
        "issuer": ISSUER,
        "authorization_endpoint": OIDC + "auth",
        "token_endpoint": OIDC + "token",
        "jwks_uri": OIDC + "certs",
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "response_types_supported": ["code"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none"],
        "scopes_supported": ["openid"],
    }
    # The issuer may advertise several subject types and signing algorithms.
    # No registration, administration or additional endpoint is permitted.
    for key, needed in (
        ("id_token_signing_alg_values_supported", "RS256"),
        ("subject_types_supported", "public"),
    ):
        values = server.pop(key, None)
        require(isinstance(values, list) and all(isinstance(item, str) for item in values))
        require(needed in values and len(values) == len(set(values)))
    require(server.pop("authorization_response_iss_parameter_supported", None) is True)
    require(server == expected)


async def challenge():
    # Use a separate, anonymous client before asking the user for any token.
    async with client([]) as http:
        async with http.stream(
            "POST", URL, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
        ) as response:
            require(response.status_code == 401)
            metadata = advertises_metadata(response.headers)
            require(
                "no-store"
                in {
                    value.strip().lower()
                    for value in response.headers.get("cache-control", "").split(",")
                }
            )
        if metadata:
            await verify_metadata(http)
            print(
                "PASS protected resource and authorization server metadata match the approved configuration."
            )
        print("PASS anonymous request received the Guitar Co MCP bearer challenge (401).")


async def read(session, posts, tool, expected):
    before = len(posts)
    result = await session.call_tool(tool, {})
    require(posts[before:] == [200])
    require(len(result.content) == 1 and result.content[0].type == "text")
    body = json.loads(result.content[0].text)
    # A downstream rate limit is an MCP tool error inside a successful HTTP POST.
    if expected == 429:
        require(result.isError and body.get("error") == 429)
        return
    require(not result.isError and "error" not in body)
    rows = body["data"]
    require(len(rows) == 6 and {row["sku"] for row in rows} == {f"GC-{i:02}" for i in range(1, 7)})
    field = "stock" if tool == "inventory_items" else "price_cents"
    require(all(type(row[field]) is int for row in rows))


async def authenticated(token, quota_window):
    posts = []
    async with (
        client(posts, token) as http,
        streamable_http_client(URL, http_client=http) as (rx, tx, session_id),
        ClientSession(rx, tx) as session,
    ):
        init = await session.initialize()
        listing = await session.list_tools()
        require(not listing.nextCursor and len(listing.tools) == len(READS))
        require({t.name for t in listing.tools} == READS)
        print("PASS initialized and discovered exactly six approved read tools.")
        await read(session, posts, "inventory_items", 200)
        print("PASS inventory_items returned six guitars.")

        # Test a known unauthorized name without sending a valid reservation.
        # The translator rejects nonempty arguments before invoking FastAPI.
        sid = session_id()
        require(sid)
        denied = await http.post(
            URL,
            headers={"Mcp-Session-Id": sid, "MCP-Protocol-Version": init.protocolVersion},
            json={
                "jsonrpc": "2.0",
                "id": 903,
                "method": "tools/call",
                "params": {"name": "inventory_reserve", "arguments": {"value": True}},
            },
        )
        require(denied.status_code == 403)
        print("PASS inventory_reserve was refused (403).")

        if quota_window is not None:
            # Do not spill checks into a second minute or retry on contention.
            for expected in (200, 200, 200, 429):
                require(quota_window <= time.time() < quota_window + 46)
                await read(session, posts, "catalog_items", expected)
            require(time.time() < quota_window + 60)
            print("PASS three Catalog reads, then upstream 429 inside MCP HTTP 200.")


def main():
    logging.disable(logging.CRITICAL)
    os.environ.pop("SSLKEYLOGFILE", None)
    args = sys.argv[1:]
    if args not in ([], ["--anonymous"], ["--quota"]):
        print("Usage: check.py [--anonymous | --quota]", file=sys.stderr)
        return 2
    try:
        asyncio.run(asyncio.wait_for(challenge(), timeout=15))
        if args == ["--anonymous"]:
            return 0
        window = None
        if args == ["--quota"]:
            print("Waiting for a fresh minute. Obtain a new token when prompted.", flush=True)
            window = (int(time.time()) // 60 + 1) * 60
            time.sleep(max(0, window + 2 - time.time()))
        with warnings.catch_warnings():
            # Fail closed if getpass cannot suppress terminal echo.
            warnings.simplefilter("error", getpass.GetPassWarning)
            token = getpass.getpass("Private 90-second read token (hidden): ")
        require(
            0 < len(token) <= 12000
            and re.fullmatch(r"[A-Za-z0-9_-]+(?:[.][A-Za-z0-9_-]+){2}", token)
        )
        asyncio.run(asyncio.wait_for(authenticated(token, window), timeout=55))
        return 0
    except (Exception, KeyboardInterrupt):  # noqa: BLE001 — redact errors at the CLI boundary
        # HTTP and SDK exceptions can contain URLs, session metadata or headers.
        print(
            "Check stopped. Verify connectivity, token lifetime and shared quota.", file=sys.stderr
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
