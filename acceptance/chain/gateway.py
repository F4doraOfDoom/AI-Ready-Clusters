from setup import *
import tempfile,pathlib
ns='envoy-gateway-system'
host='chain-edge.envoy-gateway-system.svc'
proxy={'gateway.envoyproxy.io/owning-gateway-name':'chain'}
py='docker.io/library/python@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016'
def put(kind,name,spec=None,api='v1',**kw):
 d=dict(kind=kind,apiVersion=api,metadata=dict(name=name),**kw)
 if spec:d['spec']=spec
 apply(d,ns)
def network(name,labels,source,port):
 put('NetworkPolicy',name,dict(podSelector=dict(matchLabels=labels),policyTypes=['Ingress'],ingress=[{'from':[source],'ports':[{'port':port}]}]),'networking.k8s.io/v1')
def issue():
 if run('get','secret','chain-cert','--ignore-not-found','-o','name',ns=ns):return
 with tempfile.TemporaryDirectory() as td:
  p=pathlib.Path(td)
  sp.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','2','-subj','/CN='+host,'-addext','subjectAltName=DNS:'+host,'-keyout','key','-out','crt'],cwd=p,capture_output=True,check=True)
  crt=(p/'crt').read_text()
  put('Secret','chain-cert',type='kubernetes.io/tls',stringData={'tls.crt':crt,'tls.key':(p/'key').read_text()})
  add('ConfigMap','chain-ca',data={'ca.crt':crt})
def gateway():
 issue()
 network('chain-private',proxy,dict(namespaceSelector=dict(matchLabels={'kubernetes.io/metadata.name':'ad-test'}),podSelector=dict(matchLabels={'app':'chain'})),8443)
 network('farm',{'app':'farm'},dict(podSelector=dict(matchLabels=proxy)),8000)
 put('Gateway','chain',dict(gatewayClassName='eg-private',listeners=[dict(name='private',protocol='HTTPS',port=8443,hostname=host,tls=dict(mode='Terminate',certificateRefs=[dict(name='chain-cert')]),allowedRoutes=dict(namespaces={'from':'Same'}))]),'gateway.networking.k8s.io/v1')
 put('Service','chain-edge',dict(selector=proxy,ports=[dict(port=8443)]))
 put('Service','farm',dict(selector={'app':'farm'},ports=[dict(port=8000)]))
 put('ConfigMap','farm',data={'app.py':open('app.py').read()})
 spec=dict(automountServiceAccountToken=False,containers=[dict(name='app',image=py,command=['sh','-ec','cd /app && pip install -q --target /tmp/lib fastapi==0.116.1 uvicorn==0.35.0 && PYTHONPATH=/tmp/lib exec python -m uvicorn app:app --no-access-log --host 0.0.0.0'],securityContext=dict(runAsUser=65532,allowPrivilegeEscalation=False,capabilities={'drop':['ALL']}),volumeMounts=[dict(name='app',mountPath='/app')],readinessProbe=dict(tcpSocket=dict(port=8000)))],volumes=[dict(name='app',configMap=dict(name='farm'))])
 put('Deployment','farm',dict(selector=dict(matchLabels={'app':'farm'}),template=dict(metadata=dict(labels={'app':'farm'}),spec=spec)),'apps/v1')
if __name__=='__main__':gateway()
