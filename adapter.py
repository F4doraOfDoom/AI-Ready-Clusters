import asyncio
import os
import json
import time
from pathlib import Path
import re
from collections import Counter
from contextlib import asynccontextmanager
from urllib.parse import quote

import httpx
import uvicorn
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.types import Tool
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

BASE = "http://inventory.fastapi-mcp-demo.svc:8000"
PATHS = {"list_items": "/items", "get_item": "/items/{sku}"}
APPROVAL = frozenset(os.environ["APPROVED_OPERATIONS"].split(","))
PATH = re.compile(r"/(?:[a-zA-Z0-9_-]+|\{[a-zA-Z_][a-zA-Z_0-9]*\})(?:/(?:[a-zA-Z0-9_-]+|\{[a-zA-Z_][a-zA-Z_0-9]*\}))*$")
NAME = re.compile(r"[a-zA-Z_][a-zA-Z_0-9]{0,63}$")
PRIMITIVES = {"string", "integer", "number", "boolean"}
server = Server("garden-openapi-adapter")
snapshot = (None, 0, {})


def lease():
    try:
        state = json.loads(Path("/binding/current").read_text())
        return state["uid"] if time.monotonic() < state["until"] else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def active():
    uid, expiry, routes = snapshot
    return routes if uid and uid == lease() and time.monotonic() < expiry else {}

client = httpx.AsyncClient(base_url=BASE, timeout=4.0, follow_redirects=False, trust_env=False)

def compile_tools(spec):
    entries = spec["paths"]
    names = Counter(op.get("operationId") for item in entries.values()
                    for method, op in item.items()
                    if method in {"get","post","put","patch","delete","head","options","trace"} and isinstance(op, dict))
    result = {}
    for path, item in entries.items():
        op = item.get("get", {})
        name = op.get("operationId")
        if (name not in APPROVAL or PATHS.get(name) != path or op.get("x-mcp") is not True or names[name] != 1
            or not NAME.fullmatch(name) or not PATH.fullmatch(path) or "requestBody" in op
            or "parameters" in item):
            continue
        props, required, location = {}, [], {}
        for p in op.get("parameters", []):
            key, where, schema = p.get("name", ""), p.get("in"), p.get("schema", {})
            if (where not in {"path","query"} or not NAME.fullmatch(key) or key in location
                or schema.get("type") not in PRIMITIVES
                or set(schema) - {"type", "minimum", "maximum", "default", "title"}
                or any(isinstance(v, (dict, list)) for v in schema.values())
                or (where == "path" and not p.get("required"))):
                break
            props[key], location[key] = schema, where
            if p.get("required"):
                required.append(key)
        else:
            if set(re.findall(r"\{([a-zA-Z_0-9]+)\}",path)) != {k for k in location if location[k]=="path"}:
                continue
            tool = Tool(name=name, description=op.get("summary", name), inputSchema={
                "type":"object","properties":props,"required":required,"additionalProperties":False})
            result[name] = (tool, path, location)
    if set(result) != APPROVAL:
        raise RuntimeError("Approved operations missing or unsupported: "+", ".join(sorted(APPROVAL-set(result))))
    return result

@server.list_tools()
async def list_tools():
    return [x[0] for x in active().values()]

@server.call_tool()
async def call_tool(name, arguments):
    uid = lease()
    routes = active()
    if name not in routes:
        raise ValueError("Unknown tool")
    _, path, location = routes[name]
    query = {}
    for name, value in arguments.items():
        if location[name] == "path":
            value = str(value)
            if not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", value):
                raise ValueError("Unsupported path argument")
            path = path.replace("{"+name+"}", quote(value, safe=""))
        else:
            query[name] = value
    try:
        response = await client.get(path, params=query)
        response.raise_for_status()
        if uid != lease() or not active():
            raise ValueError("Binding withdrawn")
        return response.json()
    except httpx.HTTPStatusError as e:
        raise ValueError(f"Upstream returned HTTP {e.response.status_code}") from None
    except (httpx.RequestError, ValueError):
        raise ValueError("Upstream request failed") from None

manager = StreamableHTTPSessionManager(app=server, json_response=True, stateless=True)

async def refresh():
    global snapshot
    while True:
        uid = lease()
        if not uid or uid != snapshot[0]:
            snapshot = (None, 0, {})
        if uid:
            try:
                async with asyncio.timeout(4):
                    async with client.stream("GET", "/openapi.json",
                                             headers={"Accept-Encoding": "identity"}) as r:
                        r.raise_for_status()
                        if r.headers.get("content-encoding", "identity") != "identity":
                            raise ValueError("Unexpected encoding")
                        data = bytearray()
                        async for chunk in r.aiter_raw():
                            data.extend(chunk)
                            if len(data) > 131072:
                                raise ValueError("Schema too large")
                    routes = compile_tools(json.loads(data))
                if uid == lease():
                    snapshot = (uid, time.monotonic() + 8, routes)
            except Exception as exc:
                snapshot = (None, 0, {})
                print("Schema unavailable:", type(exc).__name__, flush=True)
        await asyncio.sleep(1)


@asynccontextmanager
async def lifespan(_app):
    task = asyncio.create_task(refresh())
    try:
        async with manager.run():
            yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await client.aclose()


async def catalog(_request):
    servers = [{"name": "inventory", "url": "http://mcp-adapter:8000/mcp/inventory"}]
    return JSONResponse({"servers": servers if active() else []},
                        headers={"Cache-Control": "no-store"})


async def health(_request):
    return JSONResponse({"tools": list(active())})


# Starlette treats bound methods with an ASGI signature as request handlers;
# install the transport via a small ASGI callable object instead.
class Transport:
    async def __call__(self, scope, receive, send):
        if not active():
            await JSONResponse({"error": "inactive"}, status_code=404)(scope, receive, send)
            return
        await manager.handle_request(scope,receive,send)

app = Starlette(routes=[Route("/healthz", health), Route("/catalog", catalog), Route("/mcp/inventory", endpoint=Transport(), methods=["GET","POST","DELETE"])], lifespan=lifespan)

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)
