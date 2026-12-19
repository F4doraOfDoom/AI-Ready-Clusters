import json,sys,subprocess as sp,secrets,yaml,base64,copy
sys.path.insert(0,'../keycloak')
from realm import realm,client,provider,protocol
def run(*a,ns='ad-test',obj=None):
 r=sp.run(['../../acceptance/labctl','kubectl','-n',ns,*a],input=json.dumps(obj).encode() if obj else None,capture_output=True)
 if r.returncode:raise SystemExit('kubectl failed '+str(a[:2]))
 return r.stdout
def apply(d,ns='ad-test'):
 run('apply','--server-side','-f','-',ns=ns,obj=d)
def secret(name):
 return {k:base64.b64decode(v).decode() for k,v in json.loads(run('get','secret',name,'-o','json'))['data'].items()}
def add(kind,name,**kw):
 apply(dict(kind=kind,apiVersion='v1',metadata=dict(name=name),**kw))
def build(shop=False):
 target='guitar-api' if shop else 'greenhouse'
 write_role='Reservations' if shop else 'ChainWriters' 
 assert run('get','ns','ad-test','-o','jsonpath={.metadata.labels.lab}')==b'ad-test'
 if not run('get','secret','chain-clients','--ignore-not-found','-o','name'):
  add('Secret','chain-clients',stringData={n:secrets.token_urlsafe(35) for n in ['vmcp','slot-a','slot-b','slot-c']})
 keys=secret('chain-clients')
 provider['subComponents']['org.keycloak.storage.ldap.mappers.LDAPStorageMapper'][-1]['config']['groups.ldap.filter']=['(|(cn=ChainWriters)(cn=CatalogEditors))' if shop else '(cn=ChainWriters)']
 realm.update(realm='chain',accessTokenLifespan=90,users=[],ssoSessionIdleTimeout=300,ssoSessionMaxLifespan=600)
 def audience(a):return protocol(a,'oidc-audience-mapper',{'included.custom.audience':a})
 def fixed(claim,value,typ='String'):return protocol(claim,'oidc-hardcoded-claim-mapper',{'claim.name':claim,'claim.value':value,'jsonType.label':typ})
 def attr(key):return protocol(key,'oidc-usermodel-attribute-mapper',{'user.attribute':key,'claim.name':key,'jsonType.label':'String','multivalued':'false'})
 client['protocolMappers'][0]=audience('commission')
 client['protocolMappers'].append(protocol('user','oidc-usermodel-property-mapper',{'user.attribute':'username','claim.name':'preferred_username','jsonType.label':'String'}))
 human=copy.deepcopy(client);human['clientId']='human';human['protocolMappers'][0]=audience('vmcp')
 realm['clients'].append(human)
 if shop:
  staff=copy.deepcopy(client)
  staff.update(clientId='employee',redirectUris=['http://127.0.0.1:19809/employee'],webOrigins=['http://127.0.0.1:19809'])
  staff['protocolMappers']=[audience('catalog-edit'),protocol('Catalog role','oidc-group-membership-mapper',{'claim.name':'employee_roles','full.path':'false'})]
  realm['clients'].append(staff)
 for n,p in keys.items():
  slot=n!='vmcp'
  c=dict(clientId=n,secret=p,protocol='openid-connect',enabled=True,publicClient=False,standardFlowEnabled=False,directAccessGrantsEnabled=False,serviceAccountsEnabled=True,fullScopeAllowed=False,defaultClientScopes=['basic'],optionalClientScopes=[])
  if slot:
   groups=['AllReads']+([write_role] if n=='slot-a' else [])
   c['protocolMappers']=[audience('vmcp'),fixed('groups',json.dumps(groups),'JSON')]
  else:
   c['attributes']={'standard.token.exchange.enabled':'true','access.token.lifespan':'30'}
   c['protocolMappers']=[audience(target),attr('workload'),copy.deepcopy(client['protocolMappers'][-1]),copy.deepcopy(client['protocolMappers'][1])]
  realm['clients'].append(c)
  realm['users'].append(dict(username='service-account-'+n,enabled=True,serviceAccountClientId=n,attributes={'workload':[n]}))
 realm['clients'].append(dict(clientId=target,protocol='openid-connect',enabled=True,bearerOnly=True))
 add('Secret','chain-realm',stringData={'chain-realm.json':json.dumps(realm)})
 apply(dict(apiVersion='networking.k8s.io/v1',kind='NetworkPolicy',metadata=dict(name='chain-dc'),spec={'podSelector':{'matchLabels':{'app':'dc'}},'policyTypes':['Ingress'],'ingress':[{'from':[{'podSelector':{'matchLabels':{'app':'chain'}}}],'ports':[{'port':636}]}]}))
 net,_,dep=list(yaml.safe_load_all(open('../keycloak/keycloak.yaml')))
 for d in [net,dep]:d['metadata']['name']='chain'
 net['spec']['ingress']=[];net['spec']['podSelector']['matchLabels']['app']='chain'
 net['spec']['egress'].append({'to':[{'namespaceSelector':{'matchLabels':{'kubernetes.io/metadata.name':'envoy-gateway-system'}},'podSelector':{'matchLabels':{'gateway.envoyproxy.io/owning-gateway-name':'chain'}}}],'ports':[{'port':8443}]})
 apply(net)
 dep['spec']['selector']['matchLabels']['app']='chain'
 pod=dep['spec']['template'];pod['metadata']['labels']['app']='chain'
 kc=pod['spec']['containers'][0];kc['args']=[a.replace('19800','19804') for a in kc['args']]+['--http-host=127.0.0.1']
 del kc['readinessProbe']
 pod['spec']['volumes'][1]={'name':'realm','secret':{'secretName':'chain-realm'}}
 from sidecar import attach
 attach(pod,add,shop)
 apply(dep)
if __name__=='__main__':build()
