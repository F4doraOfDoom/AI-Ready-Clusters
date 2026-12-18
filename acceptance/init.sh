#!/bin/bash
set -eu
cd "$(dirname "$0")"
k(){ ./labctl kubectl -n ad-test "$@"; }
for i in {1..80};do
 if k get nodes >/dev/null 2>&1;then break;fi
 sleep 3
done
k wait node --all --for=condition=Ready --timeout=120s
k create namespace ad-test
k label ns ad-test lab=ad-test pod-security.kubernetes.io/enforce=baseline
for i in {1..45};do if k get serviceaccount default >/dev/null 2>&1;then break;fi;sleep 1;done
k get serviceaccount default >/dev/null
./labctl kubectl -n kube-system rollout status deploy/coredns --timeout=120s
./dc.sh
