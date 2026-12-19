#!/bin/bash
set -eu
for i in {1..90}; do
 if ../../acceptance/labctl kubectl -n ad-test exec deploy/chain -c keycloak -- bash -c 'echo >/dev/tcp/127.0.0.1/8080 && echo >/dev/tcp/127.0.0.1/4483' 2>/dev/null; then
 exec ../../acceptance/labctl kubectl -n ad-test port-forward --address=127.0.0.1 deploy/chain 19804:8080 19802:4483
 fi
 sleep 2
done
exit 1
