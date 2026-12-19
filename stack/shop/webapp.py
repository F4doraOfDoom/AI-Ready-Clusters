"""Storefront and fixed employee API relay. Catalog owns authorization."""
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

from fastapi import Request, Response
origin = 'http://127.0.0.1:19809'

@app.middleware('http')
async def privacy(request, call_next):
    response = await call_next(request)
    response.headers.update({'Cache-Control':'no-store','Referrer-Policy':'no-referrer',
                             'X-Content-Type-Options':'nosniff','X-Frame-Options':'DENY'})
    if request.url.path == '/employee':
        response.headers['Content-Security-Policy'] = "default-src 'self'; connect-src 'self' http://127.0.0.1:19804; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
    return response

@app.get('/employee')
def portal():
    return FileResponse(root/'web/employee.html')

@app.api_route('/api/employee', methods=['GET','PATCH'])
async def relay(request:Request):
    if request.method == 'PATCH' and request.headers.get('origin') != origin:
        raise HTTPException(403)
    body = await request.body()
    if len(body) > 2048:
        raise HTTPException(413)
    async with httpx.AsyncClient(trust_env=False, timeout=5) as client:
        r = await client.request(request.method, 'http://guitar-catalog:8000/employee',
                                 headers={'authorization':request.headers.get('authorization',''),
                                          'content-type':'application/json'}, content=body)
    return Response(r.content, status_code=r.status_code, media_type='application/json')
