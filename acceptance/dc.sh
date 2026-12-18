#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
k(){ ./labctl kubectl -n ad-test "$@"; }
[[ "$(k get ns ad-test -o jsonpath='{.metadata.labels.lab}')" == ad-test ]]
k apply -f - <dc.yaml
k wait --for=condition=Ready pod/dc --timeout=130s
k exec dc -- apt-get update -qq
k exec -i dc -- bash <packages.sh
k patch networkpolicy dc --type=merge -p '{"spec":{"egress":[]}}'
k exec -i dc -- bash <ca.sh
k exec dc -- cat /etc/samba/tls/ca.crt | k create configmap ad-ca --from-file=ca.crt=/dev/stdin --dry-run=client -o yaml |k apply -f -
k exec -i dc -- /usr/bin/python3 - <provision.py >/dev/null 2>&1
k exec -i dc -- bash < start.sh
python3 users.py
