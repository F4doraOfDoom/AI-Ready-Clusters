#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
exec "${LABCTL:-../../../labctl}" kubectl -n fastapi-mcp-demo port-forward --address=127.0.0.1 service/mcp-adapter 18765:8000
