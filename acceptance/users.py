import secrets,subprocess as sp,json,base64
k=['./labctl','kubectl','-n','ad-test']
assert sp.check_output(k+['get','ns','ad-test','-o','jsonpath={.metadata.labels.lab}'])==b'ad-test'
if not sp.check_output(k+['get','secret','ad-users','--ignore-not-found','-o','name']):
    d={x:'Aa8!'+secrets.token_urlsafe(24) for x in ('reader','alice','bob','casey')}
    obj=dict(apiVersion='v1',kind='Secret',metadata=dict(name='ad-users'),stringData=d)
    assert sp.run(k+['create','-f','-'],input=json.dumps(obj).encode(),capture_output=True).returncode==0
else:
    d={n:base64.b64decode(v).decode() for n,v in json.loads(sp.check_output(k+['get','secret','ad-users','-o','json']))['data'].items()}
script="""import json,os,sys
os.umask(0o077)
from samba.auth import system_session
from samba.samdb import SamDB
from samba.param import LoadParm
import logging
logging.disable(logging.CRITICAL)
lp=LoadParm()
lp.load_default()
db=SamDB(session_info=system_session(),lp=lp)
for u,p in USERS.items():
    db.newuser(u,p,surname='Synthetic',givenname=u,mailaddress=u+'@example.invalid',useusernameascn=True)
for name,u in [('ChainWriters','alice'),('CatalogEditors','casey')]:
    db.newgroup(name)
    db.add_remove_group_members(name,[u],True)
"""
p=sp.run(k+['exec','-i','dc','--','/usr/bin/python3','-'],input=script.replace('USERS',repr(d)).encode(),capture_output=True)
if p.returncode: raise SystemExit('Directory setup failed. No secret output.')
print('Synthetic users and direct memberships created')
