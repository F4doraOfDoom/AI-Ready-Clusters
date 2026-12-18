#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
labctl=${LABCTL:-../labctl}
ns=fastapi-mcp-demo
kube() { "$labctl" kubectl -n "$ns" "$@"; }

if [[ -z "$(kube get namespace "$ns" --ignore-not-found -o name)" ]]; then
    kube create namespace "$ns"
fi

# Only stdin crosses into Lima. Never resolve project paths in the guest.
python3 - <<'PY' | kube apply -f -
import json
from pathlib import Path
files = ("api.py", "adapter.py", "watcher.py", "smoke.py")
print(json.dumps({"apiVersion": "v1", "kind": "ConfigMap",
                  "metadata": {"name": "demo-source"},
                  "data": {name: Path(name).read_text() for name in files}}))
PY

kube apply -f - < rbac.yaml
kube apply -f - < inventory-service.yaml
python3 - <<'PY' | kube apply -f -
import hashlib
from pathlib import Path
digest = hashlib.sha256()
for name in ("api.py", "adapter.py", "watcher.py", "smoke.py", "lab.yaml"):
    digest.update(Path(name).read_bytes())
print(Path("lab.yaml").read_text().replace("  template:\n    metadata:\n",
      '  template:\n    metadata:\n      annotations:\n        demo-source-sha: "' + digest.hexdigest() + '"\n'))
PY
for app in inventory mcp-adapter; do
    kube rollout status "deployment/$app" --timeout=240s
done
