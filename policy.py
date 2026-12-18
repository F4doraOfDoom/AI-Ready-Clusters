"""Platform-owned routes. Service annotations can opt out but cannot add a route."""
NAMESPACE = "fastapi-mcp-demo"
HTTP = {
    "inventory": {"list_items": "/items", "get_item": "/items/{sku}"},
    "nursery": {"list_items": "/seedlings"},
    "weather": {"forecast": "/forecast"},
    "orders": {"get_order": "/orders/{order_id}"},
    "metrics": {"read_metrics": "/metrics"},
}
SERVICES = tuple(HTTP)


def origin(service):
    if service not in SERVICES:
        raise ValueError("Unregistered Service")
    return f"http://{service}.{NAMESPACE}.svc:8000"
