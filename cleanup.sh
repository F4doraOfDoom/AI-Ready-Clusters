#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
kube() { "${LABCTL:-../labctl}" kubectl -n fastapi-mcp-demo "$@"; }
for file in lab.yaml inventory-service.yaml rbac.yaml; do
    kube delete --ignore-not-found -f - < "$file"
done
kube delete configmap/demo-source --ignore-not-found
