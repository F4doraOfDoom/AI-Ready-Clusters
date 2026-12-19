#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
kube() { "${LABCTL:-../../../labctl}" kubectl -n fastapi-mcp-demo "$@"; }
restore() { kube apply -f - < inventory-service.yaml; }
denied() { kube exec deploy/mcp-adapter -c app -- python /app/smoke.py inventory; }
./test.sh
trap restore EXIT
for key in enabled port openapi-path; do
    echo "Removing $key"
    kube annotate svc/inventory "mcp.example.org/$key-"
    denied
    restore
    ./test.sh
done
echo "Rejecting an absolute schema URL"
kube annotate svc/inventory mcp.example.org/openapi-path=https://invalid.example/spec --overwrite
denied
restore
./test.sh
echo "Deleting the synthetic inventory Service"
kube delete svc/inventory
denied
restore
trap - EXIT
./test.sh
