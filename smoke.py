import asyncio
import sys
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

async def main():
    base = "http://mcp-adapter:8000"
    url = base + "/mcp/inventory"
    inactive = sys.argv[1:] == ["inactive"]
    async with httpx.AsyncClient(trust_env=False, timeout=3) as http:
        for _ in range(30):
            catalog = (await http.get(base + "/catalog")).raise_for_status().json()
            expected = [] if inactive else [{"name":"inventory", "url":url}]
            if catalog == {"servers": expected}:
                break
            await asyncio.sleep(1)
        else:
            raise AssertionError(catalog)
        if inactive:
            for method, params in [("tools/list", {}), ("tools/call", {"name":"get_item","arguments":{"sku":"basil"}})]:
                result = await http.post(url, headers={"Accept":"application/json, text/event-stream"},
                    json={"jsonrpc":"2.0","id":1,"method":method,"params":params})
                assert result.status_code == 404 and result.json() == {"error":"inactive"}, result
            print("Catalog empty, direct tools/list and tools/call revoked")
            return
    async with streamablehttp_client(url) as (r,w,_):
        async with ClientSession(r,w) as client:
            await client.initialize()
            listed = await client.list_tools()
            tools = {t.name:t for t in listed.tools}
            assert set(tools)=={"list_items","get_item"}, set(tools)
            print("Generated tools:", ", ".join(sorted(tools)))
            assert tools["get_item"].inputSchema["required"] == ["sku"]
            assert tools["list_items"].inputSchema["properties"]["limit"]["maximum"] == 20
            found = await client.call_tool("get_item", {"sku":"basil"})
            assert not found.isError and found.structuredContent == {"sku":"basil","name":"Basil","in_stock":14}, found
            print("Live upstream response:", found.structuredContent)
            listing = await client.call_tool("list_items", {"limit":1})
            assert not listing.isError and len(listing.structuredContent["items"])==1, listing
            for name, args in [("restock_item", {"sku":"basil"}),("internal_status",{}),("list_items",{"limit":21}),("get_item",{"sku":"../internal/status"})]:
                denied = await client.call_tool(name,args)
                assert denied.isError, (name, denied)
            print("Hidden GET, write route, invalid limit and invalid path were all blocked.")
asyncio.run(main())
