from fastapi import FastAPI, HTTPException, Query

app = FastAPI(title="Garden Inventory")
ITEMS = {"basil": {"name": "Basil", "in_stock": 14}, "mint": {"name": "Mint", "in_stock": 8}}

@app.get("/items", operation_id="list_items", summary="List inventory items",
         openapi_extra={"x-mcp": True})
def list_items(limit: int = Query(default=10, ge=1, le=20)):
    return {"items": list(ITEMS.values())[:limit]}

@app.get("/items/{sku}", operation_id="get_item", summary="Look up inventory by SKU",
         openapi_extra={"x-mcp": True})
def get_item(sku: str):
    if sku not in ITEMS:
        raise HTTPException(404, "Unknown SKU")
    return {"sku": sku, **ITEMS[sku]}

@app.get("/internal/status", operation_id="internal_status")
def internal_status():
    return {"status": "ok"}

@app.post("/items/{sku}/restock", operation_id="restock_item")
def restock_item(sku: str):
    # Intentionally a stub: the demo performs no writes.
    return {"sku": sku, "changed": False}
