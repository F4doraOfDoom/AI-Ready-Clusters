from setup import *
import httpx,jwt
issuer='http://127.0.0.1:19804/realms/chain'
oidc=issuer+'/protocol/openid-connect/'
url=oidc+'token'
def token(n,p,subject=None):
 d={'grant_type':'client_credentials'}
 if subject:d=dict(grant_type='urn:ietf:params:oauth:grant-type:token-exchange',subject_token=subject,subject_token_type='urn:ietf:params:oauth:token-type:access_token',audience='greenhouse')
 r=httpx.post(url,auth=(n,p),data=d,trust_env=False)
 if r.status_code!=200:
  print('provider rejection',r.status_code,r.json().get('error'));return None
 return r.json()['access_token']
def check(t,aud):
 j=jwt.PyJWKClient(oidc+'certs').get_signing_key_from_jwt(t)
 def verify():return jwt.decode(t,j.key,algorithms=['RS256'],audience=aud,issuer=issuer,options={'require':['exp','sub','iat']})
 try:c=verify()
 except jwt.ImmatureSignatureError:
  import time
  time.sleep(1.2)
  c=verify()
 assert c['aud']==aud
 return c
if __name__=='__main__':
 keys=secret('chain-clients')
 for slot in ['slot-a','slot-b']:
  t=token(slot,keys[slot]);c=check(t,'vmcp')
  print(slot,c['azp'],c.get('groups'),c['exp']-c['iat'])
  tx=token('vmcp',keys['vmcp'],t)
  if tx:
   b=check(tx,'greenhouse');print('exchange',b.get('workload'),b['azp'],b['sub']==c['sub'],b['exp']-b['iat'])
