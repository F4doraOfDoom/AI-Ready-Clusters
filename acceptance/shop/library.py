import sys,hashlib,os
sys.path.insert(0,'../chain')
from gateway import *
def verify_owner():
 assert os.environ['RUN_ID'].startswith('arc-') and run('get','ns','ad-test','-o','jsonpath={.metadata.labels.arc-owner}').decode()==os.environ['RUN_ID']
def wait(*args):print(run(*args,ns=ns).decode().strip())
def deps():
 verify_owner()
 put('PersistentVolumeClaim','guitar-deps',dict(accessModes=['ReadWriteOnce'],resources={'requests':{'storage':'320Mi'}}))
 if not run('get','job','guitar-deps','--ignore-not-found','-o','name',ns=ns):
  deps=['fastapi==0.116.1','uvicorn==0.35.0','psycopg[binary]==3.2.13','pika==1.3.2','redis==6.4.0','httpx==0.28.1','pyjwt==2.10.1','cryptography==51.0.1']
  container=dict(name='install',image=py,command=['python','-m','pip','install','--disable-pip-version-check','--no-cache-dir','--target','/libapp']+deps,volumeMounts=[dict(name='lib',mountPath='/libapp')])
  spec=dict(restartPolicy='Never',automountServiceAccountToken=False,containers=[container],volumes=[dict(name='lib',persistentVolumeClaim={'claimName':'guitar-deps'})])
  put('Job','guitar-deps',dict(backoffLimit=1,template=dict(spec=spec)),'batch/v1')
 wait('wait','--for=condition=complete','job/guitar-deps','--timeout=240s')
if __name__=='__main__':deps()
