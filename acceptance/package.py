"""Produce a portable source tarball from the explicit lab file set."""

import hashlib
import re
import tarfile
from pathlib import Path

here = Path(__file__).resolve().parent
files = """
.gitattributes
.gitignore
AGENTS.md
Makefile
README.md
ca.sh
cleanup
config.yaml
dc.sh
dc.yaml
envoy/base.yaml
envoy/install.py
envoy/redis.py
init.sh
isolated.yaml
keycloak/keycloak.yaml
keycloak/realm.py
labctl
package.py
packages.sh
preview
provision.py
requirements.txt
shop/acceptance.py
shop/activate
shop/approved.py
shop/catalog.json
shop/configure.py
shop/deploy.py
shop/employee.py
shop/employee_check.py
shop/events.py
shop/infra.py
shop/library.py
shop/projection.py
shop/routing.py
shop/runtime_check.py
shop/services.py
shop/stop-forward
shop/storage.py
shop/translate.py
shop/warm.py
shop/web/GC-01.svg
shop/web/GC-02.svg
shop/web/GC-03.svg
shop/web/GC-04.svg
shop/web/GC-05.svg
shop/web/GC-06.svg
shop/web/employee.css
shop/web/employee.html
shop/web/employee.js
storefront/.gitignore
storefront/README.md
storefront/release.py
storefront/verify.py
shop/web/index.html
shop/web/shop.css
shop/web/shop.js
shop/web_check.py
shop/webapp.py
shop/workflow.py
start.sh
test-e2e
users.py
vmcp.yaml
""".split()
for pattern in ["chain/*.py", "chain/forward.sh", "tests/*.py"]:
    files.extend(str(i.relative_to(here)) for i in here.glob(pattern))
out = here.parent / "ai-ready-clusters.tar.gz"
with tarfile.open(out, "w:gz") as tar:
    for f in sorted(files):
        p = here / f
        assert p.is_file() and not p.is_symlink()
        if f != "package.py":
            assert not re.search(
                r"-----BEGIN .*PRIVATE KEY|/U[s]ers/|[a-z0-9]+[.]dev\b|eyJ[\w-]{32,}[.]",
                p.read_text(),
            ), f

        def scrub(info):
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            info.mode = 0o755 if info.mode & 0o100 else 0o644
            return info

        tar.add(p, arcname="ai-ready-clusters/" + f, filter=scrub)
print(len(files), "files", hashlib.sha256(out.read_bytes()).hexdigest())
