from client import *
from login import login
import socket,time
def commission(t,act,scope,code=200):
 r=httpx.post('http://127.0.0.1:19803/grant',headers={'Authorization':'Bearer '+t},json={'action':act,'scope':scope},trust_env=False)
 print('broker',act,scope,r.status_code,flush=True);assert r.status_code==code
 if code==200:return r.json().get('access_token')
async def listing(s,w=False):
 names=sorted(x.name for x in (await s.list_tools()).tools)
 print('tools',names,flush=True);assert names==(['stock_flag'] if w else [])+['stock_read','weather_read']
replicas=set()
async def invoke(s,name,actor,expected=200,value=None):
 r=await s.call_tool(name,{} if value is None else {'value':value})
 d=json.loads(r.content[0].text);code=d.get('error',200)
 print('call',actor,name,code,flush=True)
 assert code==expected and bool(r.isError)==(code!=200)
 if code==200:
  replicas.add(d['replica']);assert d['actor']==actor
  if name=='weather_read':assert d['data']=={'celsius':23}
  if name=='stock_flag':assert d['data']=={'flag':value}
  if name=='stock_read':assert d['data']=={'basil':14,'flag':False}
async def deny(t,name):
 async with httpx.AsyncClient(trust_env=False,timeout=12) as h:
  headers={'Authorization':'Bearer '+t,'Accept':'application/json, text/event-stream'}
  async def request(method,params,i):
   data=dict(jsonrpc='2.0',method=method,params=params)
   if i:data['id']=i
   return await h.post('http://127.0.0.1:19802/mcp',headers=headers,json=data)
  r=await request('initialize',dict(protocolVersion='2025-03-26',capabilities={},clientInfo=dict(name='negative',version='1')),1)
  headers['Mcp-Session-Id']=r.headers['mcp-session-id']
  await request('notifications/initialized',{},0)
  r=await request('tools/call',dict(name=name,arguments={'value':True}),2)
  print('direct',name,r.status_code,flush=True);assert r.status_code==403
  await h.delete('http://127.0.0.1:19802/mcp',headers=headers)
async def runall(a,b,h,ordinary):
 commission(b,'grant','stock.flag',403)
 A=commission(a,'grant','stock.flag');B=commission(b,'grant','reads')
 commission(A,'grant','stock.flag',403);commission(b,'grant','reads',403)
 for t in [h,ordinary]:
  async with connect(t) as s:await listing(s)
 for t in [B,ordinary]:await deny(t,'stock_flag')
 await deny(A,'weather_flag')
 aa='service-account-slot-a';bb='service-account-slot-b'
 async with connect(A) as s:
  await listing(s,True)
  await invoke(s,'stock_read',aa)
  await invoke(s,'stock_flag',aa,value=True)
  await invoke(s,'stock_flag',aa,value=False)
 A2=commission(a,'renew','stock.flag')
 assert A!=A2 and check(A,'vmcp')['sub']==check(A2,'vmcp')['sub']
 async with connect(A2) as s:await invoke(s,'weather_read',aa,429)
 async with connect(B) as s:
  await listing(s)
  await invoke(s,'stock_read',bb);await invoke(s,'weather_read',bb)
  async with connect(h) as user:
   for name in ['weather_read','stock_read']*3:await invoke(user,name,'casey')
  await invoke(s,'stock_read',bb,429)
 commission(b,'revoke','reads');commission(b,'renew','reads',403)
 async with connect(B) as s:await listing(s)
 print('existing agent token still accepted until expiry',flush=True)
 commission(a,'revoke','stock.flag')
 if '--expiry' in sys.argv:
  await asyncio.sleep(max(0,check(B,'vmcp')['exp']-time.time()+3))
  r=httpx.post('http://127.0.0.1:19802/mcp',headers={'Authorization':'Bearer '+B},json={},trust_env=False)
  print('expired',r.status_code);assert r.status_code==401
 print('distinct responding Envoy replicas',len(replicas));assert len(replicas)==2 and all(x.startswith('envoy-') for x in replicas);print('PASS chain')
def main():
 p=sp.Popen([sys.executable,'broker.py'],stdin=sp.PIPE)
 try:
  p.stdin.write(json.dumps({k:v for k,v in secret('chain-clients').items() if k.startswith('slot-')}).encode()+b'\n');p.stdin.close()
  if '--now' not in sys.argv and time.time()%60>15:time.sleep(61-time.time()%60)
  logins=login([('alice',),('bob',),('casey','human'),('bob','human')])
  assert p.poll() is None
  asyncio.run(runall(*logins))
 finally:p.terminate();p.wait()
if __name__=='__main__':
 try:main()
 except BaseException as err:safe(err);sys.exit(1)
