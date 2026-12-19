import subprocess as sp,secrets,json
def k(*args,data=None):
 p=sp.run(['../../acceptance/labctl','kubectl','-n','envoy-gateway-system',*args],input=json.dumps(data).encode() if data else None,capture_output=True)
 if p.returncode:raise SystemExit('failed '+args[0])
 return p.stdout
def add(kind,name,api='v1',**kw):k('create','-f','-',data=dict(apiVersion=api,kind=kind,metadata=dict(name=name),**kw))
def pod(name,image,port,peer=None,mount=None,**kw):
 labels=dict(app=name)
 spec=dict(automountServiceAccountToken=False,containers=[dict(name=name,image=image,**kw)])
 if mount:
  spec['volumes']=[dict(name='input',**mount[0])]
  spec['containers'][0]['volumeMounts']=[dict(name='input',mountPath=mount[1],readOnly=True)]
 add('NetworkPolicy',name,'networking.k8s.io/v1',spec=dict(podSelector=dict(matchLabels=labels),policyTypes=['Ingress'],ingress=[{'from':[dict(podSelector=dict(matchLabels=peer))],'ports':[dict(port=port)]}] if peer else []))
 add('Deployment',name,'apps/v1',spec=dict(selector=dict(matchLabels=labels),template=dict(metadata=dict(labels=labels),spec=spec)))
 if peer:add('Service',name,spec=dict(selector=labels,ports=[dict(port=port)]))
if __name__=='__main__':
 pod('redis','docker.io/library/redis@sha256:02f2cc4882f8bf87c79a220ac958f58c700bdec0dfb9b9ea61b62fb0e8f1bfcf',6379,{'app.kubernetes.io/name':'envoy-ratelimit'},args=['redis-server','--save','','--appendonly','no'])
