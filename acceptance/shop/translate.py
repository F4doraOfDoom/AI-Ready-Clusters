"""Loopback-only MCP backends. Only approved, parameter-free contracts are admitted."""
import http.server,http.client,json,ssl,threading,uuid
host='chain-edge.envoy-gateway-system.svc'
ctx=ssl.create_default_context(cafile='/trust/ca.crt')
def invoke(tools,p,bearer):
 name=p['name'];operation=tools.get(name)
 if not operation or not bearer.startswith('Bearer ') or p.get('arguments'):return {'error':403}
 c=http.client.HTTPSConnection(host,8443,context=ctx,timeout=6)
 try:
  c.request(operation['method'],operation['path'],headers={'Authorization':bearer,'X-Correlation-ID':uuid.uuid4().hex})
  r=c.getresponse();data=r.read(65536)
  if r.status!=200:return {'error':r.status}
  return {'replica':r.getheader('X-Lab-Replica'),'data':json.loads(data)}
 except Exception:return {'error':502}
 finally:c.close()
class Handler(http.server.BaseHTTPRequestHandler):
 def log_message(self,*a):pass
 def do_GET(self):self.send_error(405)
 def do_POST(self):
  if self.path!='/mcp':return self.send_error(404)
  size=int(self.headers.get('content-length','0'))
  if not 0<size<32768:return self.send_error(400)
  m=json.loads(self.rfile.read(size))
  if 'id' not in m:
   self.send_response(202);self.end_headers();return
  method=m['method'];result={};tools=self.server.tools
  if method=='initialize':result=dict(protocolVersion=m['params']['protocolVersion'],capabilities=dict(tools={}),serverInfo=dict(name=self.server.system,version='1'))
  if method=='tools/list':result=dict(tools=[dict(name=k,description=v['description'],inputSchema=dict(type='object',properties={},additionalProperties=False),annotations=dict(readOnlyHint=v['method']=='GET')) for k,v in tools.items()])
  if method=='tools/call':
   out=invoke(tools,m['params'],self.headers.get('Authorization',''))
   result=dict(isError='error' in out,content=[dict(type='text',text=json.dumps(out))])
  data=json.dumps(dict(jsonrpc='2.0',id=m['id'],result=result)).encode()
  self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
for i,(system,tools) in enumerate(json.load(open('/fixture/bindings.json')).items()):
 server=http.server.ThreadingHTTPServer(('127.0.0.1',8100+i),Handler);server.tools=tools;server.system=system
 threading.Thread(target=server.serve_forever,daemon=True).start()
threading.Event().wait()
