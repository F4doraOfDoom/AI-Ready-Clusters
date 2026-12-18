import asyncio
import json
import time
from pathlib import Path
import re
from collections import Counter
from contextlib import asynccontextmanager
from urllib.parse import quote

import httpx
from jsonschema import Draft202012Validator
import uvicorn
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.types import Tool
from policy import HTTP, SERVICES, NAMESPACE, origin
from starlette.applications import Starlette
from starlette.responses import JSONResponse, HTMLResponse
from starlette.routing import Route

PATH = re.compile(r"/(?:[a-zA-Z0-9_-]+|\{[a-zA-Z_][a-zA-Z_0-9]*\})(?:/(?:[a-zA-Z0-9_-]+|\{[a-zA-Z_][a-zA-Z_0-9]*\}))*$")
NAME = re.compile(r"[a-zA-Z_][a-zA-Z_0-9]{0,63}$")
PRIMITIVES = {"string", "integer", "number", "boolean"}
server = Server("garden-openapi-adapter")
snapshots = {}


def lease(service):
    try:
        state = json.loads((Path("/binding") / service).read_text())
        return state["grant"] if time.monotonic() < state["until"] else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def active(service):
    grant, expiry, routes = snapshots.get(service, (None, 0, {}))
    return routes if grant and grant == lease(service) and time.monotonic() < expiry else {}


def compile_tools(spec, service):
    approved = HTTP[service]
    entries = spec["paths"]
    names = Counter(op.get("operationId") for item in entries.values()
                    for method, op in item.items()
                    if method in {"get","post","put","patch","delete","head","options","trace"} and isinstance(op, dict))
    result = {}
    for path, item in entries.items():
        op = item.get("get", {})
        name = op.get("operationId")
        if (name not in approved or approved.get(name) != path or op.get("x-mcp") is not True or names[name] != 1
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
            tool = Tool(name=qualified(service, name), description=op.get("summary", name), inputSchema={
                "type":"object","properties":props,"required":required,"additionalProperties":False})
            result[name] = (tool, path, location)
    if set(result) != set(approved):
        raise RuntimeError("Approved operations missing or unsupported: "+", ".join(sorted(set(approved)-set(result))))
    return result

def qualified(service, op):
    # Service names cannot contain underscores, making this split unambiguous.
    return service + "__" + op


@server.list_tools()
async def list_tools():
    return [route[0] for service in SERVICES for route in active(service).values()]


@server.call_tool()
async def call_tool(name, arguments):
    prefix, separator, op = name.partition("__")
    service = prefix
    if not separator or service not in SERVICES or name != qualified(service, op):
        raise ValueError("Unknown tool")
    grant = lease(service)
    routes = active(service)
    if not grant or op not in routes:
        raise ValueError("Unknown or withdrawn tool")
    tool, path, locations = routes[op]
    if not Draft202012Validator(tool.inputSchema).is_valid(arguments):
        raise ValueError("Invalid arguments")
    query = {}
    for key, value in arguments.items():
        if locations[key] == "path":
            value = str(value)
            if not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", value):
                raise ValueError("Unsupported path argument")
            path = path.replace("{" + key + "}", quote(value, safe=""))
        else:
            query[key] = value
    try:
        if grant != lease(service):
            raise ValueError("Binding withdrawn")
        async with asyncio.timeout(5):
            data = await read_json(service, path, query)
    except httpx.HTTPStatusError as exc:
        raise ValueError(f"Upstream returned HTTP {exc.response.status_code}") from None
    except (httpx.RequestError, ValueError, TimeoutError):
        raise ValueError("Upstream request failed") from None
    if grant != lease(service) or not active(service):
        raise ValueError("Binding withdrawn")
    return data


manager = StreamableHTTPSessionManager(app=server, json_response=True, stateless=True)
client = httpx.AsyncClient(timeout=4, follow_redirects=False, trust_env=False,
                           limits=httpx.Limits(max_keepalive_connections=0))


async def read_json(service, path, query=None):
    async with client.stream("GET", origin(service) + path, params=query,
                             headers={"Accept-Encoding": "identity"}) as response:
        response.raise_for_status()
        if response.headers.get("content-encoding", "identity") != "identity":
            raise ValueError("Unexpected encoding")
        data = bytearray()
        async for chunk in response.aiter_raw():
            data.extend(chunk)
            if len(data) > 131072:
                raise ValueError("Response too large")
    return json.loads(data)


async def refresh(service):
    while True:
        grant = lease(service)
        if not grant or grant != snapshots.get(service, (None,))[0]:
            snapshots.pop(service, None)
        if grant:
            try:
                async with asyncio.timeout(5):
                    routes = compile_tools(await read_json(service, "/openapi.json"), service)
                if grant == lease(service):
                    snapshots[service] = (grant, time.monotonic() + 12, routes)
            except Exception as exc:
                snapshots.pop(service, None)
                print(service, "unavailable:", type(exc).__name__, flush=True)
        await asyncio.sleep(3)


@asynccontextmanager
async def lifespan(_app):
    tasks = [asyncio.create_task(refresh(service)) for service in SERVICES]
    try:
        async with manager.run():
            yield
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await client.aclose()


async def viewer(_request):
    return HTMLResponse(Path(__file__).with_name("catalog.html").read_text(),
                        headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY"})


async def catalog(_request):
    entries, details = [], {}
    for service in SERVICES:
        routes = active(service)
        if not routes:
            continue
        names = []
        for tool, _, _ in routes.values():
            names.append(tool.name)
            schema = tool.inputSchema
            details[tool.name] = {
                "summary": (tool.description or "")[:150],
                "inputs": [key + " (" + field["type"] +
                           (", required)" if key in schema["required"] else ", optional)")
                           for key, field in schema["properties"].items()],
            }
        entries.append({"name": service, "namespace": NAMESPACE, "tools": sorted(names)})
    return JSONResponse({"endpoint": "/mcp", "bindings": entries, "details": details},
                        headers={"Cache-Control": "no-store"})


async def health(_request):
    return JSONResponse({"ready": True})


class Transport:
    async def __call__(self, scope, receive, send):
        await manager.handle_request(scope, receive, send)


app = Starlette(routes=[
    Route("/", viewer),
    Route("/healthz", health),
    Route("/catalog", catalog),
    Route("/mcp", endpoint=Transport(), methods=["GET", "POST", "DELETE"]),
], lifespan=lifespan)

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)
