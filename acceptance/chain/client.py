from probe import *
import asyncio,logging
logging.disable(logging.CRITICAL)
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
from contextlib import asynccontextmanager
@asynccontextmanager
async def connect(t):
 async with streamablehttp_client('http://127.0.0.1:19802/mcp',headers={'Authorization':'Bearer '+t,'X-Verified-User':'alice','X-Verified-Sub':'fred','X-Class':'human'},timeout=12) as (r,w,_):
  async with ClientSession(r,w) as s:
   await s.initialize()
   yield s
async def smoke(t):
 async with connect(t) as s:
  print('list',[x.name for x in (await s.list_tools()).tools])
  r=await s.call_tool('stock_read',{})
  print('error?',r.isError)
  if r.content:
   try:d=json.loads(r.content[0].text);print(d.get('actor'),d.get('error'),d.get('transport'))
   except Exception:print('no json')
def safe(e):
 for x in getattr(e,'exceptions',[e]):
  if isinstance(x,BaseExceptionGroup):safe(x)
  else:print(type(x).__name__,getattr(getattr(x,'response',None),'status_code',None))
if __name__=='__main__':
 try:asyncio.run(smoke(token('slot-b',secret('chain-clients')['slot-b'])))
 except BaseException as err:safe(err)
