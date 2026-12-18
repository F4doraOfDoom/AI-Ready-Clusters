"""Fixed pool, owner-bound token vending. Never accept client IDs, arbitrary roles or lifetimes."""
from probe import check,token
import http.server,json,sys,time
WRITE='inventory.reserve' if '--shop' in sys.argv else 'stock.flag'
ROLE='Reservations' if '--shop' in sys.argv else 'ChainWriters'
class Broker:
 def __init__(self,keys):self.keys=keys;self.active={}
 def perform(self,t,action,scope):
  c=check(t,'commission')
  if c['azp']!='browser':raise PermissionError
  owner=c['preferred_username']
  slot={'alice':'slot-a','bob':'slot-b','casey':'slot-c'}[owner]
  policy=WRITE if slot=='slot-a' else 'reads'
  uid=c['sub'];grant=self.active.get(uid)
  if action=='revoke':
   self.active.pop(uid,None);return {}
  if grant and time.time()>=grant[1]:
   self.active.pop(uid,None);grant=None
  if scope!=policy or (scope==WRITE and 'ChainWriters' not in c.get('groups',[])):raise PermissionError
  if action=='grant':
   if grant:raise PermissionError
   self.active[uid]=(slot,c['exp'])
  elif action!='renew' or not grant or grant[0]!=slot or time.time()>=grant[1]:raise PermissionError
  access=token(slot,self.keys[slot]);issued=check(access,'vmcp')
  if issued['azp']!=slot or set(issued.get('groups',[]))!=({'AllReads',ROLE} if scope==WRITE else {'AllReads'}) or issued['exp']-issued['iat']>90:raise PermissionError
  return {'access_token':access}
class H(http.server.BaseHTTPRequestHandler):
 def log_message(self,*args):pass
 def do_POST(self):
  try:
   if self.headers.get('Origin') or self.path!='/grant' or self.headers['Host']!='127.0.0.1:19803' or not self.headers['Authorization'].startswith('Bearer '):raise ValueError
   n=int(self.headers['Content-Length'])
   if not 0<n<512:raise ValueError
   obj=json.loads(self.rfile.read(n))
   result=broker.perform(self.headers['Authorization'][7:],**obj)
   b=json.dumps(result).encode();self.send_response(200);self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(b)
  except Exception:self.send_error(403)
if __name__=='__main__':
 broker=Broker(json.loads(sys.stdin.readline()))
 http.server.HTTPServer(('127.0.0.1',19803),H).serve_forever()
