#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
labctl=${LABCTL:-../../../labctl}
ns=fastapi-mcp-demo
kube() { "$labctl" kubectl -n "$ns" "$@"; }

[[ -x "$labctl" ]] || { echo "Set LABCTL to the absolute path of the lab wrapper" >&2; exit 1; }
existing=$(kube get namespace "$ns" --ignore-not-found -o name)
if [[ -z "$existing" ]]; then
    kube create namespace "$ns"
fi

# Only stdin crosses into Lima. Never resolve project paths in the guest.
python3 - <<'PY' | kube apply -f -
import json
from pathlib import Path
files = ("catalog.html", "api.py", "nursery.py", "weather.py", "orders.py", "metrics.py", "policy.py", "adapter.py", "watcher.py", "smoke.py")
print(json.dumps({"apiVersion": "v1", "kind": "ConfigMap",
                  "metadata": {"name": "demo-source"},
                  "data": {name: Path(name).read_text() for name in files}}))
PY

kube apply -f - < rbac.yaml
kube apply -f - < approvals.yaml
for service in inventory nursery weather orders metrics; do
    kube apply -f - < "$service-service.yaml"
done
python3 - <<'PY' | kube apply -f -
import hashlib
from pathlib import Path
digest = hashlib.sha256()
for name in ("catalog.html", "api.py", "nursery.py", "weather.py", "orders.py", "metrics.py", "policy.py", "adapter.py", "watcher.py", "smoke.py", "lab.yaml"):
    digest.update(Path(name).read_bytes())
template, adapter = Path("lab.yaml").read_text().split("---\n", 1)
deployments = [template]
for service in ("nursery", "weather", "orders", "metrics"):
    deployments.append(template.replace("inventory", service).replace("api:app", service + ":app"))
print("---\n".join(deployments + [adapter]).replace("  template:\n    metadata:\n",
      '  template:\n    metadata:\n      annotations:\n        demo-source-sha: "' + digest.hexdigest() + '"\n'))
PY
for app in inventory nursery weather orders metrics mcp-adapter; do
    kube rollout status "deployment/$app" --timeout=240s
done
