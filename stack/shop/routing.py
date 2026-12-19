import json
from library import put, verify_owner
from approved import *
from policy import ref,rule,gw,eg,oidc,issuer,httpx
def route():
 verify_owner()
 jwks=httpx.get(oidc+'certs',trust_env=False).json()
 provider=dict(name='shop',issuer=issuer,audiences=['guitar-api'],localJWKS=dict(inline=json.dumps(jwks)),claimToHeaders=[dict(claim='preferred_username',header='x-verified-user'),dict(claim='sub',header='x-verified-sub')])
 assert any(k.get('alg')=='RS256' and k.get('use')=='sig' for k in jwks['keys'])
 put('ConfigMap','employee-trust',data={'keys.json':json.dumps(jwks)})
 users=['alice','bob','casey'];agents=['service-account-slot-'+x for x in 'abc']
 for system in systems:
  targets=[]
  for op,method in ops(system):
   name='shop-'+system+'-'+op
   targets+=ref('HTTPRoute',name)
   claims=[dict(name='azp',values=['vmcp'])]
   if method=='GET':claims.append(dict(name='preferred_username',values=users+agents))
   elif system=='inventory':claims.extend([dict(name='workload',values=['slot-a']),dict(name='preferred_username',values=[agents[0]])])
   else:claims.extend([dict(name='groups',valueType='StringArray',values=['ChainWriters']),dict(name='preferred_username',values=['alice'])])
   allow=dict(action='Allow',principal=dict(jwt=dict(provider='shop',claims=claims)))
   put('SecurityPolicy',name,dict(targetRefs=ref('HTTPRoute',name),jwt=dict(providers=[provider]),authorization=dict(defaultAction='Deny',rules=[allow])),eg)
   filters=[dict(type='ResponseHeaderModifier',responseHeaderModifier=dict(set=[dict(name='X-Lab-Replica',value='%HOSTNAME%')])),dict(type='RequestHeaderModifier',requestHeaderModifier=dict(remove=['authorization','x-class','x-caller'])),dict(type='URLRewrite',urlRewrite=dict(path=dict(type='ReplaceFullPath',replaceFullPath='/'+op)))]
   put('HTTPRoute',name,dict(parentRefs=[dict(name='chain')],rules=[dict(matches=[dict(method=method,path=dict(type='Exact',value='/'+system+'/'+op))],filters=filters,backendRefs=[dict(name='guitar-'+system,port=8000)])]),gw+'/v1')
  limits=(3,8,12) if system=='catalog' else (12,24,40)
  rules=[rule(limits[0],x) for x in agents]+[rule(limits[1],x) for x in users]+[rule(limits[2])]
  put('BackendTrafficPolicy','shop-'+system,dict(targetRefs=targets,rateLimit={'type':'Global','global':dict(rules=rules)}),eg)
if __name__=='__main__':route()
