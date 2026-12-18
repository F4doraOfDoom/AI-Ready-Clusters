import yaml,hashlib,subprocess as sp,copy
data=open('install.yaml','rb').read()
assert hashlib.sha256(data).hexdigest()=='fee298f4b50aecf1e61a356ca89df7efa12b07e897ed1e1a86f57e9fbe0ffb70'
ns='envoy-gateway-system'
out=[]
for d in yaml.load_all(data.replace(b'envoyproxy/gateway:v1.10.1',b'envoyproxy/gateway@sha256:2a44052a88f02ae07e693543b19f88a8b800e6487433b9ec63d3eefff05cf9fd').replace(b'envoyproxy/ratelimit:a7a61514',b'envoyproxy/ratelimit@sha256:0277b070ac7c1856d7bf430cecc413d84d7cb2023443e8560aaa12d30aba6e55'),Loader=yaml.SafeLoader):
 if not d:continue
 kind=d['kind']
 if kind=='CustomResourceDefinition' and d['spec']['group']!='gateway.envoyproxy.io':continue
 if kind.startswith(('Validating','Mutating')):continue
 if kind=='Job':d['spec']['template']['spec']['containers'][0]['command'].append('--disable-topology-injector')
 if kind.startswith('Cluster') and 'certgen' in d['metadata']['name']:continue
 if kind=='ConfigMap':
  c=yaml.safe_load(d['data']['envoy-gateway.yaml'])
  c['provider']['kubernetes']['watch']={'type':'Namespaces','namespaces':[ns]}
  # Allow brief quota-store delays beyond the default 20 ms RPC deadline.
  # Wait for the same decision, never bypass the limiter or replay a request.
  c['rateLimit']={
      'backend':{'type':'Redis','redis':{'url':'redis:6379'}},
      'timeout':'1s',
      'failClosed':True,
  }
  d['data']['envoy-gateway.yaml']=yaml.safe_dump(c)
 if kind.startswith('Cluster') and 'certgen' not in d['metadata']['name']:
  s=copy.deepcopy(d);s['kind']=kind[7:];s['metadata']['namespace']=ns
  if kind=='ClusterRole':
   s['rules']=d['rules'][3:];d['rules']=d['rules'][:3]
  else:s['roleRef']['kind']='Role'
  out.append(s)
 out.append(d)
open('system.yaml','w').write(yaml.dump_all(out,Dumper=yaml.SafeDumper))
