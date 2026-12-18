"""Read one Service via list/watch. Only this sidecar mounts the API token."""
import asyncio
import json
import ssl
import time
from pathlib import Path

import httpx

AUTH = Path("/var/run/demo-auth")
STATE = Path("/binding/current")
URL = "https://kubernetes.default.svc/api/v1/namespaces/fastapi-mcp-demo/services"
SELECT = {"fieldSelector": "metadata.name=inventory"}


def approved_uid(service):
    meta, spec = service["metadata"], service["spec"]
    a = meta.get("annotations", {})
    ports = spec.get("ports", [])
    if (meta["namespace"] != "fastapi-mcp-demo" or meta["name"] != "inventory"
            or meta.get("deletionTimestamp") or not meta.get("uid")
            or a.get("mcp.example.org/enabled") != "true"
            or a.get("mcp.example.org/openapi-path") != "/openapi.json"
            or a.get("mcp.example.org/port") != "http"
            or spec.get("type") != "ClusterIP" or spec.get("clusterIP") in (None, "", "None")
            or spec.get("externalIPs") or spec.get("externalName")
            or spec.get("selector") != {"app": "inventory"} or len(ports) != 1):
        return None
    port = ports[0]
    if (port.get("name"), port.get("protocol"), port.get("port"),
            port.get("targetPort")) == ("http", "TCP", 8000, 8000):
        return meta["uid"]


def publish(uid):
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps({"uid": uid, "until": time.monotonic() + 12}))
    tmp.replace(STATE)


async def reconcile(client):
    headers = {"Authorization": "Bearer " + (AUTH / "token").read_text().strip()}
    response = await client.get(URL, params=SELECT, headers=headers)
    response.raise_for_status()
    listing = response.json()
    items = listing["items"]
    publish(approved_uid(items[0]) if len(items) == 1 else None)
    params = dict(SELECT, watch="true", timeoutSeconds=5,
                  resourceVersion=listing["metadata"]["resourceVersion"])
    async with client.stream("GET", URL, params=params, headers=headers) as stream:
        stream.raise_for_status()
        async for line in stream.aiter_lines():
            event = json.loads(line)
            if event["type"] not in ("ADDED", "MODIFIED"):
                publish(None)
                return
            publish(approved_uid(event["object"]))


async def main():
    publish(None)
    context = ssl.create_default_context(cafile=str(AUTH / "ca.crt"))
    async with httpx.AsyncClient(verify=context, trust_env=False, timeout=8,
                                 follow_redirects=False) as client:
        while True:
            try:
                await reconcile(client)
            except Exception as exc:
                publish(None)
                print("Watch unavailable, relisting:", type(exc).__name__, flush=True)
                await asyncio.sleep(1)


if __name__ == "__main__":
    asyncio.run(main())
