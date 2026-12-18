from library import *
from approved import *
from pathlib import Path
def deploy(system):
 web=system=='web'; public_items=system in ['inventory','catalog']
 name='guitar-'+system;labels={'app':name,'system':system}
 data={p.name:p.read_text() for p in ([Path('webapp.py')] if web else [Path('services.py'),Path('projection.py')]+([Path('catalog.json')] if system=='catalog' else []))}
 if web:
  for f in Path('web').iterdir():
   if f.suffix in ('.html','.css','.js','.svg'):data[f.name]=f.read_text()
 put('ConfigMap',name,data=data)
 ingress=[] if web else [{'from':[{'podSelector':{'matchLabels':proxy}}],'ports':[{'port':8000}]}]
 if system=='catalog':
  ingress.append({'from':[{'podSelector':{'matchLabels':{'app':'guitar-web'}}}],'ports':[{'port':8000}]})
 ports=[dict(name='api',port=8000)]
 if public_items:
  ingress.append({'from':[{'podSelector':{'matchLabels':{'app':'guitar-web'}}}],'ports':[{'port':8088}]})
  ports.append(dict(name='items',port=8088))
 put('NetworkPolicy',name,dict(podSelector=dict(matchLabels=labels),policyTypes=['Ingress'],ingress=ingress),'networking.k8s.io/v1')
 put('Service',name,dict(selector=labels,ports=ports))
 keys=[dict(key=k,path=('web/' if web and k!='webapp.py' else '')+k) for k in data]
 security=dict(runAsUser=65532,runAsNonRoot=True,allowPrivilegeEscalation=False,capabilities={'drop':['ALL']},readOnlyRootFilesystem=True)
 c=dict(name='app',image=py,command=['python','-B','-m','uvicorn','webapp:app' if web else 'services:app','--no-access-log','--host','0.0.0.0','--no-proxy-headers'],workingDir='/app',env=[dict(name='SYSTEM',value=system),dict(name='PYTHONPATH',value='/deps')],securityContext=security,volumeMounts=[dict(name='lib',mountPath='/deps',readOnly=True),dict(name='src',mountPath='/app',readOnly=True)],readinessProbe=dict(httpGet=dict(path='/api/guitars' if web else '/health',port=8000),periodSeconds=3,timeoutSeconds=3),resources=dict(limits={'memory':'142Mi','cpu':'600m'},requests={'memory':'45Mi','cpu':'20m'}))
 if not web:c.update(envFrom=[{'secretRef':{'name':name}}])
 p=dict(automountServiceAccountToken=False,enableServiceLinks=False,terminationGracePeriodSeconds=6,containers=[c],volumes=[dict(name='lib',persistentVolumeClaim={'claimName':'guitar-deps','readOnly':True}),dict(name='src',configMap=dict(name=name,items=keys))])
 if system=='catalog':
  p['volumes'].append(dict(name='trust',configMap=dict(name='employee-trust',optional=True)))
  c['volumeMounts'].append(dict(name='trust',mountPath='/trust',readOnly=True))
 if public_items:p['containers'].append(dict(name='items',image=py,command=['python','-B','/app/projection.py'],securityContext=security,volumeMounts=[dict(name='src',mountPath='/app',readOnly=True)],resources=dict(limits={'memory':'38Mi'})))
 put('Deployment',name,dict(strategy=dict(type='Recreate'),selector=dict(matchLabels=labels),template=dict(metadata=dict(labels=labels,annotations={'demo.hash':hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()}),spec=p)),'apps/v1')
if __name__=='__main__':
 verify_owner()
 for system in systems+['web']:deploy(system)
 for system in systems+['web']:wait('rollout','status','deploy/guitar-'+system,'--timeout=180s')
