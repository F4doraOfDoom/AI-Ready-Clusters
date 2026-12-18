from fastapi import FastAPI

app = FastAPI(title="Synthetic garden weather")


@app.get("/forecast")
def forecast():
    return {"forecast": "sunny", "celsius": 23}
