from fastapi import FastAPI, HTTPException

app = FastAPI(title="Synthetic garden orders")


@app.get("/orders/{order_id}", operation_id="get_order", summary="Look up a sample order",
         openapi_extra={"x-mcp": True})
def get_order(order_id: str):
    if order_id != "demo-1":
        raise HTTPException(404, "Unknown order")
    return {"order_id": order_id, "status": "ready"}
