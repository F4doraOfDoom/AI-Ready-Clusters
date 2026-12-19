"""Require Cilium evidence for the existing unrelated-pod denial, before ring-buffer expiry."""

import json
import subprocess

if __package__:
    from .native import ENVOY_NS, LABCTL, _require, _verify_lab
else:
    from native import ENVOY_NS, LABCTL, _require, _verify_lab


def observed_drop(flow):
    src, dst = flow.get("source", {}), flow.get("destination", {})
    tcp = flow.get("l4", {}).get("TCP", {})
    return (flow.get("verdict") == "DROPPED"
            and flow.get("drop_reason_desc", flow.get("dropReasonDesc")) == "POLICY_DENIED"
            and src.get("namespace") == dst.get("namespace") == ENVOY_NS
            and src.get("pod_name", src.get("podName")) == "unrelated" and dst.get("pod_name", dst.get("podName", "")).startswith("farm-")
            and tcp.get("destination_port", tcp.get("destinationPort")) == 8000)


if __name__ == "__main__":
    _verify_lab()
    raw = subprocess.check_output([
        LABCTL, "kubectl", "-n", "kube-system", "exec", "ds/cilium", "-c", "cilium-agent",
        "--", "hubble", "observe", "--since", "3m", "--verdict", "DROPPED",
        "--from-pod", ENVOY_NS + "/unrelated", "-o", "json"
    ], timeout=30)
    _require(any(observed_drop(json.loads(line).get("flow", {})) for line in raw.splitlines() if line),
             "no matching Hubble policy verdict for the network test")
    print("PASS Hubble policy denied unrelated pod to farm on TCP 8000")
