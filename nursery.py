from fastapi import FastAPI, Query

app = FastAPI(title="Garden Nursery")


@app.get("/seedlings")
def seedlings(limit: int = Query(default=5, ge=1, le=10)):
    return {"seedlings": ["rosemary", "thyme"][:limit]}


@app.get("/private")
def private_info():
    return {"example": "Not approved by the platform"}
