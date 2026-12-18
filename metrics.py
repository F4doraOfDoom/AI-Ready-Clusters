from fastapi import FastAPI

app = FastAPI(title="Synthetic greenhouse metrics")


@app.get("/metrics")
def read_metrics():
    return {"soil_moisture_percent": 56}
