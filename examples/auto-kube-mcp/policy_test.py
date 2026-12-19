"""Exercise each gate independently against the live demo's schema in memory."""
import copy
import asyncio
import json
import time
from unittest.mock import patch

import adapter

import httpx

from adapter import compile_tools
from policy import origin, approvals, parse_policy, SERVICES
from watcher import approved_uid

service = {
    "metadata": {"name": "inventory", "namespace": "fastapi-mcp-demo", "uid": "test",
                 "annotations": {"mcp.example.org/enabled": "true",
                                 "mcp.example.org/port": "http",
                                 "mcp.example.org/openapi-path": "/openapi.json"}},
    "spec": {"type": "ClusterIP", "clusterIP": "192.0.2.1", "selector": {"app": "inventory"},
             "ports": [{"name": "http", "protocol": "TCP", "port": 8000, "targetPort": 8000}]},
}
assert approved_uid(service, "inventory") == "test"
assert approved_uid(service, "nursery") is None
unknown = copy.deepcopy(service)
unknown["metadata"]["name"] = unknown["spec"]["selector"]["app"] = "unknown"
assert approved_uid(unknown, "unknown") is None
foreign = copy.deepcopy(service)
foreign["metadata"]["namespace"] = "other"
assert approved_uid(foreign, "inventory") is None
for change in [{"selector": {}}, {"type": "ExternalName"}, {"clusterIP": "None"},
               {"externalIPs": ["192.0.2.2"]}, {"ports": []}]:
    altered = copy.deepcopy(service)
    altered["spec"].update(change)
    assert approved_uid(altered, "inventory") is None

for service_name in SERVICES:
    doc = httpx.get(origin(service_name) + "/openapi.json", trust_env=False,
                    follow_redirects=False).raise_for_status().json()
    rules = approvals(service_name)
    assert rules and "x-mcp" not in json.dumps(doc)
    for path in rules.values():
        assert doc["paths"][path]["get"]["operationId"].endswith("_get")
    generated = compile_tools(doc, service_name, rules)
    assert set(generated) == set(rules)
    print(service_name, "generated IDs:", [doc["paths"][p]["get"]["operationId"] for p in rules.values()])
    if service_name == "inventory":
        spec = doc

approved = approvals("inventory")
assert approved == {"get_item": "/items/{sku}", "list_items": "/items"}
for replacement in (None, "renamed_or_duplicated"):
    candidate = copy.deepcopy(spec)
    for item in candidate["paths"].values():
        for operation in item.values():
            if replacement:
                operation["operationId"] = replacement
            else:
                operation.pop("operationId", None)
    candidate["paths"]["/internal/status"]["get"]["x-mcp"] = True
    assert set(compile_tools(candidate, "inventory", approved)) == set(approved)

for case in ("post", "remap", "overlap", "reference"):
    candidate = copy.deepcopy(spec)
    paths = candidate["paths"]
    item = paths["/items"]
    if case == "post":
        item["post"] = item.pop("get")
    elif case == "remap":
        paths["/other"] = paths.pop("/items")
    elif case == "overlap":
        paths["/items/private"] = item
    else:
        item["get"]["parameters"][0]["schema"]["$ref"] = "#/unapproved"
    try:
        compile_tools(candidate, "inventory", approved)
    except RuntimeError:
        continue
    raise AssertionError(case)

route = {"method": "GET", "path": "/items", "tool": "list_items"}
document = {"namespace": "fastapi-mcp-demo", "service": "inventory", "routes": [route]}
for edit in [{"namespace": "other"}, {"service": "weather"}, {"routes": [route, route]},
             {"routes": [dict(route, method="POST")]}, {"routes": [dict(route, path="//other")]},
             {"routes": [dict(route, path="/../private")]}, {"url": "https://invalid.example"}]:
    try:
        parse_policy("inventory", json.dumps({**document, **edit}))
    except ValueError:
        continue
    raise AssertionError(edit)


async def test_inflight():
    started = asyncio.Event()
    finish = asyncio.Event()

    async def held_response(*_):
        started.set()
        await finish.wait()
        return {"sku": "basil"}

    routes = compile_tools(spec, "inventory", approved)
    auth = ("test-grant", approved)
    with patch.object(adapter, "authorization", return_value=auth) as policy, \
            patch.object(adapter, "read_json", held_response):
        adapter.snapshots["inventory"] = auth, time.monotonic() + 10, routes
        task = asyncio.create_task(adapter.call_tool("inventory__get_item", {"sku": "basil"}))
        await asyncio.wait_for(started.wait(), timeout=2)
        policy.return_value = ("test-grant", {"list_items": "/items"})
        finish.set()
        try:
            await task
        except ValueError as exc:
            assert "withdrawn" in str(exc)
        else:
            raise AssertionError("Returned a withdrawn result")


asyncio.run(test_inflight())
print("Policy, namespace, automatic IDs, hidden routes, collisions and in-flight revocation passed")
