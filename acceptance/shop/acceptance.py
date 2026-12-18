from library import verify_owner
from approved import *
from suite import commission,deny
from client import *
from login import login
import contextlib,time,os
baseline={n+'_'+reads[n] for n in systems}
async def visible(s,extra):
 actual={x.name for x in (await s.list_tools()).tools}
 print('visible',sorted(actual),flush=True)
 assert actual==baseline|extra
async def call(s,name,status=200,retries=0):
 res=await s.call_tool(name,{})
 data=json.loads(res.content[0].text)
 print(name,data.get('error',200),flush=True)
 if retries and data.get('error')==409:
  await asyncio.sleep(.5)
  return await call(s,name,status,retries-1)
 assert data.get('error',200)==status and res.isError==(status!=200)
 if status==200:return data['data']
async def poll(s,name,condition):
 for i in range(7):
  obj=await call(s,name)
  if condition(obj):return obj
  await asyncio.sleep(.7)
 raise TimeoutError(name)
def item(items):return next(x for x in items if x['sku']=='GC-01')
def storefront():return item(httpx.get('http://127.0.0.1:19809/api/guitars',trust_env=False).raise_for_status().json())
async def flow(a,b,h,op):
 commission(b,'grant','inventory.reserve',403)
 A=commission(a,'grant','inventory.reserve');B=commission(b,'grant','reads')
 commission(A,'grant','inventory.reserve',403)
 for t,name in [(B,'inventory_reserve'),(A,'payments_capture'),(A,'delivery_dispatch'),(h,'payments_authorize')]:
  await deny(t,name)
 async with contextlib.AsyncExitStack() as stack:
  reader,inventory,buyer,visitor=[await stack.enter_async_context(connect(t)) for t in [B,A,op,h]]
  await visible(reader,set());await visible(visitor,set())
  await visible(inventory,{'inventory_reserve','inventory_release'})
  await visible(buyer,{sys+'_'+x for sys in writes if sys!='inventory' for x in writes[sys]})
  f=storefront()
  assert f['price_cents']==74900 and f['stock']==3
  assert item(await call(reader,'catalog_items'))['name']==f['name']
  assert item(await call(reader,'inventory_items'))['stock']==3
  for n in ['orders','payments','delivery','fulfillment']:await call(reader,n+'_status')
  await call(buyer,'payments_capture',409)
  await call(buyer,'delivery_dispatch',409)
  created=await call(buyer,'orders_create');assert created['order_id']=='DEMO-1' and created['sku']==f['sku']
  for _ in range(2):assert (await call(inventory,'inventory_reserve',retries=3))['stock']==2
  assert storefront()['stock']==2
  await poll(reader,'fulfillment_status',lambda v:v['task_count']==1 and v['duplicate_count']>=1)
  await poll(reader,'payments_status',lambda v:v['status']=='pending')
  assert (await call(buyer,'payments_authorize'))['status']=='authorized'
  assert (await call(buyer,'payments_void'))['status']=='voided'
  assert (await call(buyer,'payments_authorize'))['status']=='authorized'
  await poll(reader,'fulfillment_status',lambda v:v['status']=='ready')
  assert (await call(buyer,'payments_capture'))['status']=='captured'
  await poll(reader,'delivery_status',lambda v:v['status']=='ready')
  tracking=await call(buyer,'delivery_dispatch')
  assert tracking['tracking_id']=='TRACK-DEMO-1'
  delivery=await poll(reader,'delivery_status',lambda v:v['cache_hit'] and v['status']=='dispatched')
  assert delivery['shipment_count']==1 and delivery['tracking_id']==tracking['tracking_id']
  await poll(reader,'orders_status',lambda v:v['status']=='shipped')
  assert (await call(buyer,'payments_refund'))['status']=='refunded'
  await poll(reader,'orders_status',lambda v:v['status']=='refunded')
  assert (await call(inventory,'inventory_release',retries=3))['stock']==3
  assert storefront()['stock']==3
  print('PASS order, reservation deduplication, authorization, capture, delivery cache, refund and stock restoration',flush=True)
  for _ in range(3):await call(inventory,'catalog_items')
  renewed=commission(a,'renew','inventory.reserve')
  async with connect(renewed) as new:await call(new,'catalog_items',429)
  await call(visitor,'catalog_items')
  await call(reader,'catalog_items')
  print('PASS agent quota across renewal, human and second agent allowed')
 for t,scope in [(a,'inventory.reserve'),(b,'reads')]:commission(t,'revoke',scope)
def main():
 verify_owner()
 p=sp.Popen([sys.executable,'../chain/broker.py','--shop'],stdin=sp.PIPE)
 try:
  p.stdin.write(json.dumps({k:v for k,v in secret('chain-clients').items() if k.startswith('slot-')}).encode()+b'\n');p.stdin.close()
  if time.time()%60>12:time.sleep(61-time.time()%60)
  args=login([('alice',),('bob',),('casey','human'),('alice','human')])
  assert p.poll() is None
  asyncio.run(flow(*args))
  print('PASS Guitar Co')
 finally:p.terminate();p.wait()
if __name__=='__main__':
 try:main()
 except BaseException as e:
  import traceback
  def show(x):
   if isinstance(x,BaseExceptionGroup):
    for sub in x.exceptions:show(sub)
   else:print(type(x).__name__,[f.lineno for f in traceback.extract_tb(x.__traceback__) if f.filename.endswith('acceptance.py')])
  show(e);sys.exit(1)
