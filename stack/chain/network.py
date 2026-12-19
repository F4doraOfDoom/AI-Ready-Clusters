from gateway import *
from probe import *
import time,ssl,socket,http.client
def direct():
 pods=json.loads(run('get','pod','-l','gateway.envoyproxy.io/owning-gateway-name=chain','-o','json',ns=ns))['items']
 assert len(pods)==2
 pem=json.loads(run('get','configmap','chain-ca','-o','json'))['data']['ca.crt']
 ctx=ssl.create_default_context(cadata=pem)
 slot='slot-b';keys=secret('chain-clients');mcp=token(slot,keys[slot]);target=token('vmcp',keys['vmcp'],mcp)
 for i,pod in enumerate(pods):
  port=19805+i
  p=sp.Popen(['../../acceptance/labctl','kubectl','-n',ns,'port-forward','--address=127.0.0.1','pod/'+pod['metadata']['name'],str(port)+':8443'],stdout=sp.DEVNULL,stderr=sp.DEVNULL)
  try:
   for _ in range(40):
    if p.poll() is not None:raise RuntimeError('gateway forward')
    try:s=socket.create_connection(('127.0.0.1',port),2);break
    except OSError:time.sleep(.25)
   else:raise RuntimeError('no listener')
   for j,(path,cred,expected) in enumerate([('/stock',mcp,(401,403)),('/stock/flag?value=true',target,(403,)),('/weather/flag',target,(404,))]):
    if j:s=socket.create_connection(('127.0.0.1',port),3)
    c=http.client.HTTPSConnection(host,8443,context=ctx,timeout=5)
    c.sock=ctx.wrap_socket(s,server_hostname=host)
    c.request('POST' if j else 'GET',path,headers={'Host':host,'Authorization':'Bearer '+cred,'x-verified-user':'alice','x-verified-sub':'fake'})
    res=c.getresponse();print('replica',i,path.split('?')[0],res.status);assert res.status in expected;res.read();c.close()
  finally:p.terminate();p.wait()
if __name__=='__main__':direct()
def bypass():
 code="""import socket
ip=socket.gethostbyname('farm')
try:socket.create_connection((ip,8000),3)
except (TimeoutError,ConnectionRefusedError):print('denied')
else:raise SystemExit(1)
"""
 put('Pod','unrelated',dict(restartPolicy='Never',automountServiceAccountToken=False,containers=[dict(name='probe',image=py,command=['python','-c',code])]))
 run('wait','--for=jsonpath={.status.phase}=Succeeded','pod/unrelated','--timeout=60s',ns=ns)
 assert run('logs','unrelated',ns=ns).strip()==b'denied'
 print('unrelated pod blocked')
if __name__=='__main__':bypass()
