"""Generate a credential-free import template for the isolated Samba AD test."""
import json
import sys

users_dn = 'CN=Users,DC=pilot,DC=test'
def component(name,provider,config):
    return dict(name=name,providerId=provider,config={k:[str(v)] for k,v in config.items()})

def attribute(local,ad):
    return component(local,'user-attribute-ldap-mapper',{
        'user.model.attribute':local,'ldap.attribute':ad,'read.only':'true',
        'always.read.value.from.ldap':'true',
        'is.mandatory.in.ldap':'true' if local=='username' else 'false'})

provider=component('Samba Active Directory','ldap',{
    'vendor':'ad','enabled':'true','priority':'0','cachePolicy':'NO_CACHE',
    'editMode':'READ_ONLY','importEnabled':'false','syncRegistrations':'false',
    'fullSyncPeriod':'-1','changedSyncPeriod':'-1',
    'connectionUrl':'ldaps://dc.ad-test.svc:636','useTruststoreSpi':'always',
    'authType':'simple','startTls':'false','connectionPooling':'false',
    'bindDn':'CN=reader,'+users_dn, 'bindCredential':'${PILOT_AD_READER}',
    'connectionTimeout':'4000','readTimeout':'5000','referral':'ignore',
    'usernameLDAPAttribute':'sAMAccountName','rdnLDAPAttribute':'cn',
    'uuidLDAPAttribute':'objectGUID','userObjectClasses':'person,organizationalPerson,user',
    'usersDn':users_dn,'searchScope':'1','pagination':'false',
    'allowKerberosAuthentication':'false','connectionTrace':'false',
    'customUserSearchFilter':'(|(sAMAccountName=alice)(sAMAccountName=bob)(sAMAccountName=casey))'})
provider['subComponents']={'org.keycloak.storage.ldap.mappers.LDAPStorageMapper':[
    attribute('username','sAMAccountName'),attribute('firstName','givenName'),
    attribute('lastName','sn'),attribute('email','mail'),
    component('Account status','msad-user-account-control-mapper',{
        'always.read.enabled.value.from.ldap':'true'}),
    component('Direct readers','group-ldap-mapper',{
        'mode':'READ_ONLY','groups.dn':users_dn,'groups.path':'/',
        'groups.ldap.filter':'(|(cn=inventory-reader)(cn=metrics-reader))',
        'group.name.ldap.attribute':'cn','group.object.classes':'group',
        'preserve.group.inheritance':'false','ignore.missing.groups':'true',
        'membership.ldap.attribute':'member','membership.attribute.type':'DN',
        'user.roles.retrieve.strategy':'LOAD_GROUPS_BY_MEMBER_ATTRIBUTE'})]}
def protocol(name,kind,config):
    return dict(name=name,protocol='openid-connect',protocolMapper=kind,consentRequired=False,
        config={'access.token.claim':'true','id.token.claim':'false',
                'userinfo.token.claim':'false',**config})
client=dict(clientId='browser',protocol='openid-connect',publicClient=True,enabled=True,
    standardFlowEnabled=True,implicitFlowEnabled=False,directAccessGrantsEnabled=False,
    serviceAccountsEnabled=False,fullScopeAllowed=False,
    attributes={'pkce.code.challenge.method':'S256'},
    redirectUris=['http://127.0.0.1:19801/callback'],webOrigins=[],
    defaultClientScopes=['basic'],optionalClientScopes=[],
    protocolMappers=[
        protocol('MCP audience','oidc-audience-mapper',{'included.custom.audience':'pilot-mcp'}),
        protocol('Direct AD groups','oidc-group-membership-mapper',{'claim.name':'groups','full.path':'false'})])
realm=dict(realm='ad',enabled=True,sslRequired='none',accessTokenLifespan=75,
    registrationAllowed=False,resetPasswordAllowed=False,loginWithEmailAllowed=False,
    editUsernameAllowed=False,verifyEmail=False,eventsEnabled=False,adminEventsEnabled=False,
    defaultDefaultClientScopes=[],defaultOptionalClientScopes=[],
    requiredActions=[{'alias':'VERIFY_PROFILE','providerId':'VERIFY_PROFILE','name':'Verify Profile',
                      'enabled':False,'defaultAction':False,'priority':90,'config':{}}],
    components={'org.keycloak.storage.UserStorageProvider':[provider]},clients=[client])
if __name__=='__main__':
    config=dict(apiVersion='v1',kind='ConfigMap',metadata={'name':'keycloak-ad-realm','namespace':'ad-test'},
                data={'ad-realm.json':json.dumps(realm)})
    if sys.argv[1:]==['check']:
        decoded=json.loads(config['data']['ad-realm.json'])
        assert decoded==realm and provider['config']['bindCredential']==['${PILOT_AD_READER}']
        assert not realm.get('users') and not realm.get('groups')
        assert 'secret' not in client and client['attributes']['pkce.code.challenge.method']=='S256'
        assert len(client['redirectUris'])==1 and '*' not in client['redirectUris'][0]
        print('Credential-free realm template, no local identities, PKCE S256, one exact callback.')
    else:
        print(json.dumps(config))
