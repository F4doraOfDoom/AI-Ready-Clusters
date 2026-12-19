"""Disposable storage only. Never read credentials into the launcher or use a host kubeconfig."""

import argparse
import json
import os
import re
import secrets
import subprocess
import sys
import socket
import time
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
# Same Python index as the existing acceptance fixture.
PYTHON = "docker.io/library/python@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016"


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def check():
    docs = list(yaml.safe_load_all((HERE / "store.yaml").read_text()))
    objects = {(d["kind"], d["metadata"]["name"]): d for d in docs}
    require(len(docs) == len(objects) == 14, "Missing or duplicate manifest")
    for app in ("collector", "tempo", "grafana"):
        svc = objects["Service", app]["spec"]
        pod = objects["Deployment", app]["spec"]["template"]
        require(svc.get("type", "ClusterIP") == "ClusterIP", "External service")
        require(svc["selector"] == pod["metadata"]["labels"] == {"app": app}, "Selector mismatch")
        require(not pod["spec"]["automountServiceAccountToken"], "Unexpected token")
        container, = pod["spec"]["containers"]
        require(re.search(r"@sha256:[0-9a-f]{64}$", container["image"]), "Missing image digest")
        require(container["resources"]["limits"].keys() >= {"cpu", "memory"}, "Missing limit")
        require(objects["NetworkPolicy", app]["spec"]["podSelector"]["matchLabels"] == svc["selector"],
                "Policy mismatch")
    cfg = yaml.safe_load(objects["ConfigMap", "collector"]["data"]["config.yaml"])
    require(list(cfg["service"]["pipelines"]) == ["traces"], "Unexpected pipeline")
    require(cfg["service"]["pipelines"]["traces"]["processors"][1:3] ==
            ["filter/boundary", "transform/safe"], "Missing privacy boundary")
    require(set(cfg["exporters"]) == {"otlp_grpc"}, "Unexpected exporter")
    for key, uid in (("guitar.json", "guitar-traces"), ("detail.json", "guitar-trace")):
        dashboard = json.loads(objects["ConfigMap", "grafana"]["data"][key])
        require(dashboard["uid"] == uid and not dashboard["editable"]
                and all(panel["datasource"]["uid"] == "tempo" for panel in dashboard["panels"]),
                "Unexpected dashboard")
    return docs


def kubectl(*args, data=None, global_scope=False):
    command = [str(HERE.parent / "labctl"), "kubectl"]
    if not global_scope:
        command += ["-n", "tracing"]
    result = subprocess.run(command + list(args), input=data, capture_output=True, timeout=210)
    # Do not relay errors verbatim. Kubernetes may echo a rejected Secret.
    if args[0] == "exec" and result.returncode:
        status = re.search(rb"Grafana HTTP [0-9]{3}, expected [0-9]{3}", result.stderr)
        if status:
            raise SystemExit(status[0].decode())
    require(result.returncode == 0, f"Lab {args[0]} failed (exit {result.returncode})")
    return result.stdout


def owner(install):
    run = os.environ.get("RUN_ID", "")
    state = Path(os.environ.get("STATE", ""))
    lima = Path(os.environ.get("LIMA_HOME", ""))
    require(re.fullmatch(r"arc-[0-9a-f]{10}", run) and (state / "owner").is_file()
            and (state / "owner").read_text().strip() == run
            and state.is_absolute() and not state.is_symlink() and (state / "tagged").is_file()
            and lima == state / "vm" and not lima.is_symlink() and (lima / run).is_dir(), "Unowned lab")
    nodes = json.loads(kubectl("get", "nodes", "-o", "json", global_scope=True))
    require([n["metadata"]["name"] for n in nodes["items"]] == ["lima-" + run], "Unexpected lab node")
    for name in ("ad-test", "tracing"):
        ns = kubectl("get", "ns", name, "--ignore-not-found", "-o", "json", global_scope=True)
        if not ns and name == "tracing" and install:
            obj = {"apiVersion": "v1", "kind": "Namespace",
                   "metadata": {"name": name, "labels": {"arc-owner": run}}}
            kubectl("create", "-f", "-", data=json.dumps(obj).encode(), global_scope=True)
        else:
            require(ns and json.loads(ns)["metadata"]["labels"].get("arc-owner") == run,
                    f"Missing or foreign namespace: {name}")
    return run


def install_store(docs, run):
    # Seed credentials once. Applying the manifest again must never silently rotate them.
    for name, keys in (("grafana-admin", ("password", "signing")), ("grafana-viewer", ("password",))):
        old = kubectl("get", "secret", name, "--ignore-not-found", "-o", "name")
        if old:
            label = kubectl("get", "secret", name, "-o", "jsonpath={.metadata.labels.arc-owner}")
            require(label.decode() == run, "Foreign credentials")
            continue
        secret = {"apiVersion": "v1", "kind": "Secret", "immutable": True,
                  "metadata": {"name": name, "labels": {"arc-owner": run}},
                  "stringData": {key: secrets.token_urlsafe(36) for key in keys}}
        kubectl("create", "-f", "-", data=json.dumps(secret).encode())
    for kind in ("NetworkPolicy", "ConfigMap", "Service", "Deployment"):
        items = [d for d in docs if d["kind"] == kind]
        kubectl("apply", "-f", "-", data=yaml.safe_dump_all(items).encode())
    for app in ("collector", "tempo", "grafana"):
        kubectl("rollout", "status", f"deployment/{app}", "--timeout=180s")


def run_probe(run, action, queries):
    # Only bootstrap can mount the admin password. The client is short-lived even
    # if the host goes away. Its only application egress is the Grafana service.
    accounts = ["viewer"] + (["admin"] if action == "install" else [])
    name = "viewer-check-" + secrets.token_hex(5)
    client = {
        "name": "probe", "image": PYTHON, "command": ["python", "-B", "-c", "import time;time.sleep(300)"],
        "securityContext": {"allowPrivilegeEscalation": False, "readOnlyRootFilesystem": True,
                            "capabilities": {"drop": ["ALL"]}},
        "resources": {"requests": {"memory": "16Mi", "cpu": "5m"}, "limits": {"memory": "64Mi", "cpu": "200m"}},
        "volumeMounts": [{"name": role, "mountPath": "/" + role, "readOnly": True} for role in accounts],
    }
    pod = {
        "apiVersion": "v1", "kind": "Pod",
        "metadata": {"name": name, "labels": {"app": "viewer-check", "arc-owner": run}},
        "spec": {
            "restartPolicy": "Never", "automountServiceAccountToken": False,
            "activeDeadlineSeconds": 300, "terminationGracePeriodSeconds": 1,
            "securityContext": {"runAsNonRoot": True, "runAsUser": 65532, "fsGroup": 65532,
                                "seccompProfile": {"type": "RuntimeDefault"}},
            "containers": [client],
            "volumes": [{"name": r, "secret": {"secretName": "grafana-" + r, "defaultMode": 0o440,
                        "items": [{"key": "password", "path": "password"}]}} for r in accounts],
        },
    }
    kubectl("create", "-f", "-", data=json.dumps(pod).encode())
    try:
        kubectl("wait", "--for=condition=Ready", "pod/" + name, "--timeout=90s")
        program = (HERE / "store-probe.py").read_text()
        start = int(os.environ.get("ARC_SHOP_START", "0"))
        program += f"\nSHOP_START = {start}\nrun({action!r}, {queries!r})\n"
        result = kubectl("exec", "-i", name, "--", "python", "-B", "-", data=program.encode())
        return json.loads(result)
    finally:
        kubectl("delete", "pod", name, "--ignore-not-found", "--wait=false")


def open_viewer(run):
    """Ephemeral Playwright profile. 19808 is inside the lab's Lima loopback range."""
    from playwright.sync_api import sync_playwright

    require(not os.environ.get("DEBUG") and not os.environ.get("PWDEBUG"), "Disable browser debug logs")
    origin = "http://127.0.0.1:19808"
    with socket.socket() as check_port:
        check_port.bind(("127.0.0.1", 19808))
    forward = subprocess.Popen([str(HERE.parent / "labctl"), "kubectl", "-n", "tracing",
                                "port-forward", "--address=127.0.0.1", "svc/grafana", "19808:3000"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(60):
            require(forward.poll() is None, "Forward failed")
            try:
                with socket.create_connection(("127.0.0.1", 19808), timeout=1):
                    break
            except OSError:
                time.sleep(0.5)
        else:
            raise SystemExit("Forward timed out")
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome", headless=False)
            ctx = browser.new_context(service_workers="block")
            ctx.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin + "/")
                      else route.abort())
            session = run_probe(run, "open", [])
            require(forward.poll() is None, "Forward stopped")
            ctx.add_cookies([{"name": "grafana_session", "value": session,
                              "domain": "127.0.0.1", "path": "/",
                              "httpOnly": True, "secure": True, "sameSite": "Strict"}])
            page = ctx.new_page()
            page.goto(origin + "/d/guitar-traces/guitar-co-traces")
            require(page.evaluate("async () => (await (await fetch('/api/user')).json()).login")
                    == "trace-viewer", "Browser viewer sign-in failed")
            print("Viewer authenticated. Close this tab to end the loopback forward.", flush=True)
            page.wait_for_event("close", timeout=0)
    except Exception:
        # Playwright exceptions can include request/cookie parameters.
        raise SystemExit("Private viewer unavailable. Check Chrome and the retained lab.") from None
    finally:
        forward.terminate()
        forward.wait(timeout=10)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("check", "install", "verify", "query", "trace", "batch", "collect", "open"))
    parser.add_argument("query", nargs="?")
    args = parser.parse_args()
    docs = check()
    if args.action == "check":
        print("PASS offline manifest invariants")
        sys.exit(0)
    queries = json.load(sys.stdin) if args.action == "batch" else [args.query] if args.query else []
    require(isinstance(queries, list) and len(queries) <= 40 and
            all(isinstance(q, str) and 0 < len(q) <= 2048 for q in queries), "Invalid query list")
    if args.action in ("trace", "query", "collect"):
        require(len(queries) == 1, "Supply a TraceQL expression or trace ID")
    if args.action == "trace":
        require(re.fullmatch("[a-fA-F0-9]{32}", queries[0]), "Invalid trace ID")
    run_id = owner(args.action == "install")
    if args.action == "install":
        install_store(docs, run_id)
    if args.action == "open":
        open_viewer(run_id)
    else:
        print(json.dumps(run_probe(run_id, args.action, queries)))
