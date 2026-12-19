#!/usr/bin/env bash
# Run only in the dedicated demo, without concurrent policy edits.
set -euo pipefail
cd "$(dirname "$0")"
kube() { "${LABCTL:-../../../labctl}" kubectl -n fastapi-mcp-demo "$@"; }
restore() { kube apply -f - < approvals.yaml; }
pods() {
    kube get pods -o json | python3 -c '
import json, sys
pods = [p["metadata"] for p in json.load(sys.stdin)["items"] if "deletionTimestamp" not in p["metadata"]]
assert len(pods) == 6
print(sorted(p["uid"] for p in pods))
'
}
./test.sh
before=$(pods)
trap restore EXIT
echo "Removing just GET /items/{sku} from platform policy"
kube get configmap platform-approvals -o json | python3 -c '
import json, sys
cm = json.load(sys.stdin)
rules = json.loads(cm["data"]["inventory"])
rules["routes"] = [r for r in rules["routes"] if r["tool"] != "get_item"]
assert [r["tool"] for r in rules["routes"]] == ["list_items"]
cm["data"]["inventory"] = json.dumps(rules)
print(json.dumps(cm))
' | kube replace -f -
kube exec deploy/mcp-adapter -c app -- python /app/smoke.py inventory__get_item
restore
trap - EXIT
./test.sh
[[ "$(pods)" == "$before" ]]
echo "Policy restored without replacing Pods"
