"""Exercise each gate independently against the live demo's schema in memory."""
import copy

import httpx

from adapter import compile_tools
from policy import origin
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

spec = httpx.get(origin("inventory") + "/openapi.json", trust_env=False, follow_redirects=False).raise_for_status().json()
spec["paths"]["/internal/status"]["get"]["x-mcp"] = True
assert set(compile_tools(spec, "inventory")) == {"list_items", "get_item"}
for case in ("opt-out", "post", "remap", "duplicate", "reference"):
    candidate = copy.deepcopy(spec)
    paths = candidate["paths"]
    item = paths["/items"]
    if case == "opt-out":
        del item["get"]["x-mcp"]
    elif case == "post":
        item["post"] = item.pop("get")
    elif case == "remap":
        paths["/other"] = paths.pop("/items")
    elif case == "duplicate":
        paths["/other"] = item
    else:
        item["get"]["parameters"][0]["schema"]["$ref"] = "#/unapproved"
    try:
        compile_tools(candidate, "inventory")
    except RuntimeError:
        continue
    raise AssertionError(case)
print("Service, method, annotation, allowlist, path, duplicate and schema gates passed")
