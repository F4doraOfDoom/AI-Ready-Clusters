"""Read each approved Service via list/watch. Only this sidecar mounts the API token."""
import asyncio
import json
import ssl
import time
import uuid
from pathlib import Path

import httpx

from policy import NAMESPACE, SERVICES

AUTH = Path("/var/run/demo-auth")
URL = f"https://kubernetes.default.svc/api/v1/namespaces/{NAMESPACE}/services"


def approved_uid(service, name):
    meta, spec = service["metadata"], service["spec"]
    a = meta.get("annotations", {})
    ports = spec.get("ports", [])
    if (name not in SERVICES or meta["namespace"] != NAMESPACE or meta["name"] != name
            or meta.get("deletionTimestamp") or not meta.get("uid")
            or a.get("mcp.example.org/enabled") != "true"
            or a.get("mcp.example.org/openapi-path") != "/openapi.json"
            or a.get("mcp.example.org/port") != "http"
            or spec.get("type") != "ClusterIP" or spec.get("clusterIP") in (None, "", "None")
            or spec.get("externalIPs") or spec.get("externalName")
            or spec.get("selector") != {"app": name} or len(ports) != 1):
        return None
    port = ports[0]
    if (port.get("name"), port.get("protocol"), port.get("port"),
            port.get("targetPort")) == ("http", "TCP", 8000, 8000):
        return meta["uid"]


grants = {}


def publish(name, uid):
    now = time.monotonic()
    previous, until, grant = grants.get(name, (None, 0, None))
    if uid != previous or now >= until:
        grant = uuid.uuid4().hex if uid else None
    grants[name] = (uid, now + 12, grant)
    state = Path("/binding") / name
    tmp = state.with_suffix(".tmp")
    tmp.write_text(json.dumps({"grant": grant, "until": now + 12}))
    tmp.replace(state)


async def reconcile(client, name):
    selector = {"fieldSelector": "metadata.name=" + name}
    headers = {"Authorization": "Bearer " + (AUTH / "token").read_text().strip()}
    response = await client.get(URL, params=selector, headers=headers)
    response.raise_for_status()
    listing = response.json()
    items = listing["items"]
    publish(name, approved_uid(items[0], name) if len(items) == 1 else None)
    params = dict(selector, watch="true", timeoutSeconds=5,
                  resourceVersion=listing["metadata"]["resourceVersion"])
    async with client.stream("GET", URL, params=params, headers=headers) as stream:
        stream.raise_for_status()
        async for line in stream.aiter_lines():
            event = json.loads(line)
            if event["type"] not in ("ADDED", "MODIFIED"):
                publish(name, None)
                return
            publish(name, approved_uid(event["object"], name))


async def watch(client, name):
    publish(name, None)
    while True:
        try:
            await reconcile(client, name)
        except Exception as exc:
            publish(name, None)
            print(name, "watch unavailable:", type(exc).__name__, flush=True)
            await asyncio.sleep(1)


async def main():
    context = ssl.create_default_context(cafile=str(AUTH / "ca.crt"))
    async with httpx.AsyncClient(verify=context, trust_env=False, timeout=8,
                                 follow_redirects=False) as client:
        await asyncio.gather(*(watch(client, name) for name in SERVICES))


if __name__ == "__main__":
    asyncio.run(main())
