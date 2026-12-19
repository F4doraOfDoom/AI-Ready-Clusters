from gateway import *
from probe import issuer,oidc,httpx
gw='gateway.networking.k8s.io'
eg='gateway.envoyproxy.io/v1alpha1'
def ref(kind,name):return [dict(group=gw,kind=kind,name=name)]
def rule(limit,cls=None):
 r=dict(shared=True,limit=dict(requests=limit,unit='Minute'))
 if cls:r['clientSelectors']=[dict(headers=[dict(name='x-verified-user',type='Exact',value=cls),dict(name='x-verified-sub',type='Distinct')])]
 return r
def policies():
 jwks=httpx.get(oidc+'certs',trust_env=False).json()
 humans=['alice','bob','casey'];agents=['service-account-slot-'+s for s in 'abc']
 provider=dict(name='green',issuer=issuer,audiences=['greenhouse'],localJWKS=dict(inline=json.dumps(jwks)),claimToHeaders=[dict(claim='preferred_username',header='x-verified-user'),dict(claim='sub',header='x-verified-sub')])
 rules=[rule(3,x) for x in agents]+[rule(8,x) for x in humans]+[rule(12)]
 put('BackendTrafficPolicy','chain',dict(targetRefs=ref('Gateway','chain'),rateLimit={'type':'Global','global':dict(rules=rules)}),eg)
 for name,path,method in [('stock','/stock','GET'),('weather','/weather','GET'),('flag','/stock/flag','POST')]:
  users=agents+humans if method=='GET' else [agents[0],'alice']
  allow=dict(action='Allow',principal=dict(jwt=dict(provider='green',claims=[dict(name='azp',values=['vmcp']),dict(name='preferred_username',values=users)])))
  auth=[allow]
  if method=='POST':
   auth=[]
   for actor,role in [(agents[0],dict(name='workload',values=['slot-a'])),('alice',dict(name='groups',valueType='StringArray',values=['ChainWriters']))]:
    auth.append(dict(action='Allow',principal=dict(jwt=dict(provider='green',claims=[dict(name='azp',values=['vmcp']),dict(name='preferred_username',values=[actor]),role]))))
  put('SecurityPolicy','chain-'+name,dict(targetRefs=ref('HTTPRoute','chain-'+name),jwt=dict(providers=[provider]),authorization=dict(defaultAction='Deny',rules=auth)),eg)
  filters=[dict(type='ResponseHeaderModifier',responseHeaderModifier=dict(set=[dict(name='X-Lab-Replica',value='%HOSTNAME%')])),dict(type='RequestHeaderModifier',requestHeaderModifier=dict(remove=['authorization','x-class','x-caller']))]
  put('HTTPRoute','chain-'+name,dict(parentRefs=[dict(name='chain')],rules=[dict(matches=[dict(method=method,path=dict(type='Exact',value=path))],filters=filters,backendRefs=[dict(name='farm',port=8000)])]),gw+'/v1')
if __name__=='__main__':policies()
