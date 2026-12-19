#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
kube() { "${LABCTL:-../../../labctl}" kubectl -n fastapi-mcp-demo "$@"; }
kube delete deployment nursery weather orders metrics --ignore-not-found
for file in lab.yaml approvals.yaml inventory-service.yaml nursery-service.yaml weather-service.yaml orders-service.yaml metrics-service.yaml rbac.yaml; do
    kube delete --ignore-not-found -f - < "$file"
done
kube delete configmap/demo-source --ignore-not-found
