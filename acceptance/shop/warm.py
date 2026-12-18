from library import verify_owner
from client import *
from approved import *
import time
async def verify():
 t=token('slot-c',secret('chain-clients')['slot-c'])
 async with connect(t) as s:
  names={i.name for i in (await s.list_tools()).tools}
  print('Authenticated read-only probe',sorted(names),flush=True)
  assert names=={n+'_'+reads[n] for n in systems}
  for name in sorted(names):
   for i in range(3):
    r=await s.call_tool(name,{})
    d=json.loads(r.content[0].text)
    print('probe',name,d.get('error',200),flush=True)
    if 'data' in d:break
    if d.get('error') not in (500,502,503,504):raise RuntimeError(name)
    await asyncio.sleep(2)
   else:raise RuntimeError(name)
if __name__=='__main__':
 verify_owner()
 try:asyncio.run(verify())
 except BaseException as err:safe(err);sys.exit(1)
