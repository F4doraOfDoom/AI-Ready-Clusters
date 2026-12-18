"""Produce a portable source tarball from the explicit lab file set."""
from pathlib import Path
import tarfile,hashlib,re
here=Path(__file__).resolve().parent
files='AGENTS.md README.md Makefile .gitignore .gitattributes test-e2e labctl cleanup init.sh isolated.yaml dc.sh dc.yaml packages.sh ca.sh provision.py start.sh users.py config.yaml vmcp.yaml requirements.txt keycloak/keycloak.yaml keycloak/realm.py envoy/install.py envoy/base.yaml envoy/redis.py package.py'.split()
for pattern in ['chain/*.py','chain/forward.sh','tests/*.py']:
 files.extend(str(i.relative_to(here)) for i in here.glob(pattern))
out=here.parent/'ai-ready-clusters.tar.gz'
with tarfile.open(out,'w:gz') as tar:
 for f in sorted(files):
  p=here/f
  assert p.is_file() and not p.is_symlink()
  if f!='package.py':assert not re.search(r'-----BEGIN .*PRIVATE KEY|/U[s]ers/|[a-z0-9]+[.]dev\b|eyJ[\w-]{32,}[.]',p.read_text()),f
  def scrub(info):
   info.uid=info.gid=0
   info.uname=info.gname=''
   info.mode=0o755 if info.mode&0o100 else 0o644
   return info
  tar.add(p,arcname='ai-ready-clusters/'+f,filter=scrub)
print(len(files),'files',hashlib.sha256(out.read_bytes()).hexdigest())
