import os
import sys
from pathlib import Path

import yaml


def attach(pod,add,shop=False):
 conf=yaml.safe_load(open('../config.yaml'))
 inc=conf['incomingAuth']
 oidc='http://127.0.0.1:8080/realms/chain/protocol/openid-connect/'
 inc['oidc'].update(issuer='http://127.0.0.1:19804/realms/chain',jwksUrl=oidc+'certs',audience='vmcp',clientId='vmcp',resource='http://127.0.0.1:19802/mcp')
 names=['stock_read','weather_read','stock_flag']
 inc['authz']['policies']=[]
 for n in names:
  test='principal in THVGroup::"ChainWriters"' if n=='stock_flag' else '(principal in THVGroup::"AllReads" || (principal has claim_azp && principal.claim_azp == "human"))'
  inc['authz']['policies'].append(f'permit(principal, action == Action::"call_tool", resource == Tool::"{n}") when {{ {test} }};')
 conf['aggregation']['tools'][0]['filter']=names
 conf['outgoingAuth']['default']=dict(type='token_exchange',tokenExchange=dict(tokenUrl=oidc+'token',clientId='vmcp',clientSecretEnv='EXCHANGE',audience='greenhouse'))
 if shop:
  from configure import configure
  data=configure(conf)
 else:data={'fixture.py':open('adapter.py').read()}
 if os.environ.get("ARC_TRACING") == "1":
  sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
  from tracing.native import enable_keycloak, enable_vmcp
  enable_vmcp(conf)
  enable_keycloak(pod['spec']['containers'][0])
 data['config.yaml']=yaml.safe_dump(conf)
 add('ConfigMap','chain-config',data=data)
 if shop:
  import hashlib,json
  pod['metadata']['annotations']={'shop.auth':'employee-v1','shop.hash':hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()}
 spec=pod['spec']
 v=list(yaml.safe_load_all(open('../vmcp.yaml')))[-1]['spec']['template']['spec']
 for vol in v['volumes']:
  vol['configMap']['name']='chain-config'
 spec['volumes']+=v['volumes']+[dict(name='trust',configMap=dict(name='chain-ca'))]
 app,vm=v['containers']
 if shop:app['resources']['limits']['memory']='84Mi'
 app['volumeMounts'].append(dict(name='trust',mountPath='/trust',readOnly=True))
 vm['env'].append(dict(name='EXCHANGE',valueFrom=dict(secretKeyRef=dict(name='chain-clients',key='vmcp'))))
 vm['args'][4]='127.0.0.1'
 del vm['readinessProbe']
 spec['containers']+=[app,vm]
