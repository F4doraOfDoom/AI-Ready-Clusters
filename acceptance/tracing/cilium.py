"""Bootstrap Cilium only between creation and initialization of a new acceptance VM."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess as sp
import time

import yaml

BASE = Path(__file__).resolve().parents[1]
CHART = "https://helm.cilium.io/cilium-1.20.6.tgz"
SHA256 = "f7039072dc5b78e038aa6327deb37f6e74f9a0a659b9a2113e9616aab750d46a"
FLAGS = "--flannel-backend=none --disable-network-policy"
SETTINGS = (
    "ipam.mode=kubernetes,operator.replicas=1,kubeProxyReplacement=false,"
    "hubble.enabled=true,hubble.relay.enabled=false,hubble.ui.enabled=false,"
    "hubble.listenAddress=127.0.0.1:4244,l7Proxy=false,envoy.enabled=false"
)


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def template():
    """Derive the *new* guest from the pinned base image. No live CNI conversion."""
    base = yaml.safe_load((BASE / "isolated.yaml").read_text())
    provision, = base["provision"]
    tail = "--disable=metrics-server'"
    require(provision["script"].count(tail) == 1, "Unexpected K3s bootstrap")
    provision["script"] = provision["script"].replace(tail, "--disable=metrics-server " + FLAGS + "'")
    base.update(memory="7GiB", disk="24GiB")
    return yaml.safe_dump(base)


def render(chart):
    require(hashlib.sha256(chart.read_bytes()).hexdigest() == SHA256, "Unexpected Cilium chart")
    # Helm may generate TLS material. Keep the complete stream in memory.
    raw = sp.check_output(["helm", "template", "cilium", str(chart), "--namespace", "kube-system",
                           "--kube-version", "1.37.4", "--include-crds", "--set", SETTINGS])
    docs = list(yaml.safe_load_all(raw))
    cm, = [d["data"] for d in docs if d and d["kind"] == "ConfigMap" and d["metadata"]["name"] == "cilium-config"]
    for k, expected in {"enable-hubble": "true", "kube-proxy-replacement": "false",
                        "enable-l7-proxy": "false", "ipam": "kubernetes", "enable-policy": "default",
                        "hubble-listen-address": "127.0.0.1:4244"}.items():
        require(cm.get(k) == expected, "Check rendered Cilium setting " + k)
    agents = {d["metadata"]["name"]: d["spec"]["template"]["spec"] for d in docs
              if d and d["kind"] in {"DaemonSet", "Deployment"}}
    require(set(agents) == {"cilium", "cilium-operator"}, "Unexpected Cilium workloads")
    for a in agents.values():
        for c in a.get("initContainers", []) + a["containers"]:
            require("@sha256:" in c["image"], "Unpinned Cilium image")
    return raw


def owner():
    run = os.environ.get("RUN_ID", "")
    state = Path(os.environ.get("STATE", ""))
    lima = state / "vm"
    require(os.environ.get("ARC_TRACING") == "1" and re.fullmatch("arc-[a-f0-9]{10}", run)
            and state.is_absolute() and state.resolve() == state and state.parent == Path.home()
            and state.name.startswith(".arc.") and os.environ.get("LIMA_HOME") == str(lima)
            and lima.is_dir() and not lima.is_symlink()
            and (state / "owner").read_text().strip() == run and not (state / "tagged").exists(),
            "Requires fresh, owned acceptance lab")
    return state, run


def preflight():
    level = int(sp.check_output(["sysctl", "-n", "kern.memorystatus_vm_pressure_level"]))
    require(level == 1, "Elevated host memory pressure. Do not start the 7 GiB tracing VM.")
    print("Check that 7 GiB is available for this fresh VM. Normal pressure alone cannot establish capacity.")


def kube(*args):
    return sp.check_output([BASE / "labctl", "kubectl", *args], timeout=380)


def install(state, run):
    guest = state / "vm" / run
    require(guest.is_dir() and not guest.is_symlink()
            and (state / "fresh.yaml").read_text() == template(), "Guest bootstrap mismatch")
    shell = ["limactl", "shell", "--workdir", "/tmp", run, "sudo"]
    # K3s may publish its node seconds after the provisioning script returns.
    for _ in range(80):
        try:
            nodes = json.loads(kube("get", "nodes", "-o", "json"))["items"]
            if nodes:
                break
        except sp.CalledProcessError:
            pass
        time.sleep(2)
    else:
        raise SystemExit("K3s failed to register the new node")
    require(len(nodes) == 1 and nodes[0]["metadata"]["name"] == "lima-" + run
            and not any(c["type"] == "Ready" and c["status"] == "True" for c in nodes[0]["status"]["conditions"]),
            "Expected a single new node waiting for CNI")
    for flag in FLAGS.split():
        sp.run([*shell, "grep", "-Fq", "--", flag, "/etc/systemd/system/k3s.service"], check=True)
    sp.run([*shell, "sh", "-ec", 'for f in /etc/cni/net.d/*.conf*; do test ! -e "$f"; done'], check=True)
    require(not kube("get", "ds", "-A", "-o", "name").strip(), "Unexpected existing DaemonSet")
    raw = render(state / "cilium.tgz")
    sp.run([BASE / "labctl", "kubectl", "apply", "--server-side", "-f", "-"],
           input=raw, check=True, stdout=sp.DEVNULL)
    for controller in ("ds/cilium", "deploy/cilium-operator"):
        kube("-n", "kube-system", "rollout", "status", controller, "--timeout=360s")
    kube("wait", "node", "--all", "--for=condition=Ready", "--timeout=100s")
    sp.run([*shell, "grep", "-Fq", "cilium-cni", "/etc/cni/net.d/05-cilium.conflist"], check=True)
    status = kube("-n", "kube-system", "exec", "ds/cilium", "-c", "cilium-agent",
                  "--", "cilium-dbg", "status", "--wait", "--wait-duration", "90s")
    require(re.search(rb"Hubble:\s+Ok", status, re.I), "Hubble is not ready")
    print("PASS new node Ready with Cilium CNI and Hubble")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "install", "check"))
    parser.add_argument("--chart", type=Path)
    args = parser.parse_args()
    if args.action == "check":
        require(args.chart, "Check requires --chart path/to/cilium-1.20.6.tgz")
        template()
        render(args.chart)
        print("PASS offline K3s template and digest-verified Cilium rendering")
    else:
        state, run = owner()
        if args.action == "prepare":
            require(not any((state / "vm").iterdir()), "Requires a new empty LIMA_HOME")
            preflight()
            chart = state / "cilium.tgz"
            sp.run(["curl", "-fsSL", "--retry", "3", CHART, "-o", chart], check=True)
            render(chart)
            (state / "fresh.yaml").write_text(template())
        else:
            install(state, run)
