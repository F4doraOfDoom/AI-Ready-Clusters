"""Read-only storefront BFF. The internal read projections reject non-GETs."""
from pathlib import Path
import asyncio,httpx
from fastapi import FastAPI,HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
root=Path(__file__).parent
app.mount('/assets',StaticFiles(directory=root/'web'),name='assets')
@app.get('/')
@app.get('/guitars/{sku}')
def home():return FileResponse(root/'web/index.html',headers={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})
@app.get('/api/guitars')
async def guitars():
 try:
  async with httpx.AsyncClient(trust_env=False,timeout=3) as c:
   facts,counts=await asyncio.gather(*(c.get('http://guitar-'+n+':8088/items') for n in ('catalog','inventory')))
  stock={x['sku']:x['stock'] for x in counts.raise_for_status().json()}
  return [dict(x,stock=stock[x['sku']]) for x in facts.raise_for_status().json()]
 except Exception:raise HTTPException(503,'Catalog temporarily unavailable')
