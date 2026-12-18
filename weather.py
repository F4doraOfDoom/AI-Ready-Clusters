from fastapi import FastAPI

app = FastAPI(title="Synthetic garden weather")


@app.get("/forecast", operation_id="forecast", summary="Read tomorrow's garden forecast",
         openapi_extra={"x-mcp": True})
def forecast():
    return {"forecast": "sunny", "celsius": 23}
