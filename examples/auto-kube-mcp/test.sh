#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
"${LABCTL:-../../../labctl}" kubectl -n fastapi-mcp-demo exec deploy/mcp-adapter -c app -- python /app/smoke.py
"${LABCTL:-../../../labctl}" kubectl -n fastapi-mcp-demo exec -i deploy/mcp-adapter -c app -- python - < policy_test.py
