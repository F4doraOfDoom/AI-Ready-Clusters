import time
from client import *
async def warm():
 t=token('slot-c',secret('chain-clients')['slot-c'])
 for attempt in range(3):
  async with connect(t) as s:
   r=await s.call_tool('stock_read',{})
   d=json.loads(r.content[0].text)
   if d.get('actor')=='service-account-slot-c' and d['data']=={'basil':14,'flag':False}:
    print('readiness passed, waiting for an unused fixed quota window',flush=True)
    await asyncio.sleep(61-time.time()%60);return
   if d.get('error') not in [500,502,503,504]:raise RuntimeError('readiness')
   print('readiness upstream status',d['error'],flush=True)
   await asyncio.sleep(3)
 raise RuntimeError('no successful gateway read')
if __name__=='__main__':
 try:asyncio.run(warm())
 except BaseException as e:safe(e);sys.exit(1)
