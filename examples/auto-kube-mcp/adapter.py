import asyncio
import json
import time
from pathlib import Path
import re
from contextlib import asynccontextmanager
from urllib.parse import quote

import httpx
from jsonschema import Draft202012Validator
import uvicorn
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.types import Tool
from policy import SERVICES, NAMESPACE, approvals, origin, unique
from starlette.applications import Starlette
from starlette.responses import JSONResponse, HTMLResponse
from starlette.routing import Route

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


def authorization(service):
    grant = lease(service)
    rules = approvals(service) if grant else {}
    return (grant, rules) if rules else None


def active(service):
    auth, expiry, routes = snapshots.get(service, (None, 0, {}))
    if auth and time.monotonic() < expiry and auth == authorization(service):
        return routes
    snapshots.pop(service, None)
    return {}


def overlaps(left, right):
    """A parameter can match a literal from a different unapproved handler."""
    a, b = left.split("/"), right.split("/")
    return len(a) == len(b) and all(
        x == y or "{" in x or "{" in y for x, y in zip(a, b)
    )


def compile_tools(spec, service, approved):
    # Match the exact template. The OpenAPI operationId is not an authorization key.
    result = {}
    for name, path in approved.items():
        if any(other != path and "get" in entry and overlaps(path, other)
               for other, entry in spec["paths"].items()):
            raise RuntimeError("Ambiguous GET template")
        item = spec["paths"].get(path, {})
        op = item.get("get")
        if (not isinstance(op, dict) or not op or "requestBody" in op
                or "parameters" in item or "$ref" in item or "$ref" in op):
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
    auth = authorization(service)
    routes = active(service)
    if not auth or op not in routes:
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
        if auth != authorization(service) or active(service).get(op) != routes[op]:
            raise ValueError("Binding withdrawn")
        async with asyncio.timeout(5):
            data = await read_json(service, path, query)
    except httpx.HTTPStatusError as exc:
        raise ValueError(f"Upstream returned HTTP {exc.response.status_code}") from None
    except (httpx.RequestError, ValueError, TimeoutError):
        raise ValueError("Upstream request failed") from None
    if auth != authorization(service) or active(service).get(op) != routes[op]:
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
    return json.loads(data, object_pairs_hook=unique)


async def refresh(service):
    while True:
        auth = authorization(service)
        if not auth or auth != snapshots.get(service, (None,))[0]:
            snapshots.pop(service, None)
        if auth:
            try:
                async with asyncio.timeout(5):
                    routes = compile_tools(await read_json(service, "/openapi.json"), service, auth[1])
                if auth == authorization(service):
                    snapshots[service] = (auth, time.monotonic() + 12, routes)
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
