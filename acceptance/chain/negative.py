from probe import *
def negatives():
 keys=secret('chain-clients')
 original=token('slot-b',keys['slot-b'])
 exchanged=token('vmcp',keys['vmcp'],original)
 assert check(original,'vmcp')['sub']==check(exchanged,'greenhouse')['sub']
 for name,t in [('missing',None),('wrong-audience',exchanged),('malformed','bogus')]:
  headers={'Accept':'application/json, text/event-stream'}
  if t:headers['Authorization']='Bearer '+t
  r=httpx.post('http://127.0.0.1:19802/mcp',headers=headers,json={'jsonrpc':'2.0','id':1,'method':'initialize','params':{}},trust_env=False)
  print(name,r.status_code,'challenge',bool(r.headers.get('www-authenticate')))
  assert r.status_code==401 and not r.is_redirect
if __name__=='__main__':negatives()
