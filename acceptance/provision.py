import logging,secrets,socket
from samba.provision import provision
from samba.auth import system_session
logging.disable(logging.CRITICAL)
provision(logging.getLogger('lab'),system_session(),targetdir='/srv/ad',realm='PILOT.TEST',domain='PILOT',hostname='dc',hostip=socket.gethostbyname('dc'),serverrole='active directory domain controller',dns_backend='NONE',adminpass='Aa9!'+secrets.token_urlsafe(38),skip_sysvolacl=True)
