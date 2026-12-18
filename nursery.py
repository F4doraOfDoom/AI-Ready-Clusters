from fastapi import FastAPI, Query

app = FastAPI(title="Garden Nursery")


@app.get("/seedlings", operation_id="list_items", summary="List nursery seedlings",
         openapi_extra={"x-mcp": True})
def seedlings(limit: int = Query(default=5, ge=1, le=10)):
    return {"seedlings": ["rosemary", "thyme"][:limit]}


@app.get("/private", operation_id="private_info", openapi_extra={"x-mcp": True})
def private_info():
    return {"example": "Not approved by the platform"}
