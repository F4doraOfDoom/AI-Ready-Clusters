from fastapi import FastAPI

app = FastAPI(title="Synthetic greenhouse metrics")


@app.get("/metrics", operation_id="read_metrics", summary="Read greenhouse sensors",
         openapi_extra={"x-mcp": True})
def read_metrics():
    return {"soil_moisture_percent": 56}
