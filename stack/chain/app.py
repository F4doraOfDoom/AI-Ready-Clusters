from fastapi import FastAPI,Request,HTTPException
app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
flag=False
@app.middleware('http')
async def proof(request:Request,call):
 if 'authorization' in request.headers or not request.headers.get('x-verified-user') or not request.headers.get('x-verified-sub'):
  from starlette.responses import Response
  return Response(status_code=403)
 response=await call(request)
 response.headers['x-proof']=request.headers['x-verified-user']
 return response
@app.get('/stock')
def stock():return {'basil':14,'flag':flag}
@app.get('/weather')
def weather():return {'celsius':23}
@app.post('/stock/flag')
def mark(value:bool,request:Request):
 global flag
 if request.headers.get('x-verified-user') not in ('alice','service-account-slot-a'):raise HTTPException(403)
 flag=value
 return {'flag':flag}
@app.post('/weather/flag')
def forbidden():raise HTTPException(403)
