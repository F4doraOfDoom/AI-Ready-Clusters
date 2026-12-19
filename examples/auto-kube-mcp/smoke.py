"""Use the same Streamable HTTP endpoint for every backend, including revocation."""
import asyncio
import sys

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

EXPECTED = {
    "inventory__get_item": ({"sku": "basil"}, {"sku": "basil", "name": "Basil", "in_stock": 14}),
    "inventory__list_items": ({"limit": 1}, {"items": [{"name": "Basil", "in_stock": 14}]}),
    "nursery__list_items": ({"limit": 1}, {"seedlings": ["rosemary"]}),
    "weather__forecast": ({}, {"forecast": "sunny", "celsius": 23}),
    "orders__get_order": ({"order_id": "demo-1"}, {"order_id": "demo-1", "status": "ready"}),
    "metrics__read_metrics": ({}, {"soil_moisture_percent": 56}),
}


async def main():
    base = "http://mcp-adapter:8000"
    revoked = sys.argv[1] if len(sys.argv) > 1 else None
    expected = {k for k in EXPECTED if k.split("__")[0] != revoked and k != revoked}
    services = {k.split("__")[0] for k in expected}
    assert len(services) == (4 if revoked == "inventory" else 5)
    async with httpx.AsyncClient(trust_env=False, timeout=3) as http:
        for _ in range(180):
            try:
                catalog = (await http.get(base + "/catalog")).raise_for_status().json()
            except httpx.HTTPError as exc:
                catalog = {"error": str(exc)}
                await asyncio.sleep(1)
                continue
            if ({b["name"] for b in catalog["bindings"]} == services
                    and set(catalog["details"]) == expected):
                break
            await asyncio.sleep(1)
        else:
            raise AssertionError(catalog)
    assert catalog["endpoint"] == "/mcp"
    assert len(catalog["bindings"]) == len(services)
    for b in catalog["bindings"]:
        assert b["tools"] == sorted(k for k in expected if k.startswith(b["name"] + "__"))
    async with streamablehttp_client(base + "/mcp") as (r, w, _):
        async with ClientSession(r, w) as client:
            await client.initialize()
            listed = (await client.list_tools()).tools
            assert sorted(t.name for t in listed) == sorted(expected), listed
            print("Discovered", len(services), "Services:", sorted(expected))
            for name, (args, result) in EXPECTED.items():
                reply = await client.call_tool(name, args)
                if name not in expected:
                    assert reply.isError, name
                    print("Cached name denied:", name)
                else:
                    assert not reply.isError and reply.structuredContent == result, reply
                    print(name, result)
            for name, args in [
                ("inventory__restock_item", {"sku": "basil"}),
                ("inventory__internal_status", {}), ("nursery__private_info", {}),
                ("inventory__list_items", {"limit": 21}), ("nursery__list_items", {"limit": 11}),
                ("inventory__get_item", {"sku": "../internal/status"}), ("list_items", {}),
                ("other__forecast", {}),
            ]:
                assert (await client.call_tool(name, args)).isError, name
            if "inventory" in services:
                assert not (await client.call_tool("inventory__list_items", {"limit": 11})).isError
            print("Negative cases passed")


if __name__ == "__main__":
    asyncio.run(main())
