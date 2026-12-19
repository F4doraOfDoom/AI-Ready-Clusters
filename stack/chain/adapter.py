import http.server,http.client,json,ssl
host='chain-edge.envoy-gateway-system.svc'
ctx=ssl.create_default_context(cafile='/trust/ca.crt')
tools={'stock_read':('GET','/stock'),'weather_read':('GET','/weather'),'stock_flag':('POST','/stock/flag')}
def tool(n):
 schema={'type':'object','additionalProperties':False,'properties':{}}
 if n=='stock_flag':schema.update(properties={'value':dict(type='boolean')},required=['value'])
 return dict(name=n,description=n,inputSchema=schema,annotations=dict(readOnlyHint=n.endswith('_read')))
def invoke(p,bearer):
 name=p['name'];args=p.get('arguments',{})
 if name not in tools or not bearer.startswith('Bearer '):return {'error':403}
 method,path=tools[name]
 if name=='stock_flag':
  if set(args)!={'value'} or type(args['value'])!=bool:return {'error':400}
  path+='?value='+str(args['value']).lower()
 elif args:return {'error':400}
 c=http.client.HTTPSConnection(host,8443,context=ctx,timeout=6)
 try:
  c.request(method,path,headers={'Authorization':bearer})
  r=c.getresponse();data=r.read(4096)
  if r.status!=200:return {'error':r.status}
  return {'replica':r.getheader('X-Lab-Replica'),'actor':r.getheader('x-proof'),'data':json.loads(data)}
 except Exception as ex:return {'error':502,'transport':type(ex).__name__}
 finally:c.close()
class Handler(http.server.BaseHTTPRequestHandler):
 def log_message(self,*a):pass
 def do_GET(self):self.send_error(405)
 def do_POST(self):
  if self.path!='/mcp':return self.send_error(404)
  m=json.loads(self.rfile.read(int(self.headers['content-length'])))
  if 'id' not in m:
   self.send_response(202);self.end_headers();return
  method=m['method'];result={}
  if method=='initialize':result=dict(protocolVersion=m['params']['protocolVersion'],capabilities=dict(tools={}),serverInfo=dict(name='farm',version='1'))
  if method=='tools/list':result=dict(tools=list(map(tool,tools)))
  if method=='tools/call':
   out=invoke(m['params'],self.headers.get('Authorization',''))
   result=dict(isError='error' in out,content=[dict(type='text',text=json.dumps(out))])
  data=json.dumps(dict(jsonrpc='2.0',id=m['id'],result=result)).encode()
  self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
http.server.ThreadingHTTPServer(('127.0.0.1',8000),Handler).serve_forever()
