"""Opt-in OTLP exporters for the disposable acceptance platform.

Run `python tracing/native.py envoy` after installing the private EnvoyProxy
and before creating the Gateway. Call enable_vmcp while building the platform
ConfigMap, before hashing it. Neither hook restarts a running workload.
"""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess


LABCTL = Path(__file__).resolve().parents[1] / "labctl"
ENVOY_NS = "envoy-gateway-system"
COLLECTOR = "collector.tracing.svc"


def _require(condition: bool, reason: str) -> None:
    if not condition:
        raise SystemExit(f"Tracing refused: {reason}")


def _kubectl(*args: str, body: dict | list | None = None) -> dict | None:
    # Never use a host kubeconfig or relay API error bodies to test logs.
    result = subprocess.run(
        [str(LABCTL), "kubectl", *args, "-o", "json"],
        input=json.dumps(body) if body is not None else None,
        capture_output=True, text=True, timeout=45,
    )
    _require(result.returncode == 0, f"labctl {args[0]} {args[1]} failed")
    return json.loads(result.stdout) if result.stdout.strip() else None


def _verify_lab() -> str:
    run = os.environ.get("RUN_ID", "")
    state = Path(os.environ.get("STATE", ""))
    lima = Path(os.environ.get("LIMA_HOME", ""))
    _require(re.fullmatch(r"arc-[0-9a-f]{10}", run) is not None, "invalid RUN_ID")
    _require(
        state.is_absolute() and lima == state / "vm" and not lima.is_symlink()
        and (lima / run).is_dir() and (state / "tagged").is_file()
        and (state / "owner").is_file() and (state / "owner").read_text().strip() == run,
        "expected an owned, tagged acceptance VM",
    )
    nodes = _kubectl("get", "nodes")["items"]
    _require(len(nodes) == 1 and nodes[0]["metadata"]["name"] == f"lima-{run}", "unexpected cluster")
    namespaces = _kubectl("get", "namespace", "ad-test", "tracing")["items"]
    owners = {n["metadata"]["name"]: n["metadata"].get("labels", {}).get("arc-owner") for n in namespaces}
    _require(owners == {"ad-test": run, "tracing": run}, "namespace ownership mismatch")
    service = _kubectl("get", "service/collector", "-n", "tracing")["spec"]
    ports = {p["port"] for p in service["ports"]
             if p["protocol"] == "TCP" and p["targetPort"] == p["port"]}
    _require(
        service["type"] == "ClusterIP" and service.get("selector") == {"app": "collector"}
        and {4317, 4318} <= ports and not service.get("externalIPs"),
        "unexpected collector Service",
    )
    return run


def _allow_chain_exports(run: str) -> None:
    # NetworkPolicy applies to the whole shared Pod. Keycloak uses gRPC and
    # vMCP uses HTTP. A separate rule preserves DNS, LDAPS and gateway egress.
    selector = {"matchLabels": {"app": "chain"}}
    base = _kubectl("get", "networkpolicy/chain", "-n", "ad-test")["spec"]
    _require(base["podSelector"] == selector and "Egress" in base["policyTypes"],
             "chain egress isolation must already exist")
    peer = {
        "namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "tracing", "arc-owner": run}},
        "podSelector": {"matchLabels": {"app": "collector"}},
    }
    ports = [{"protocol": "TCP", "port": number} for number in (4317, 4318)]
    spec = {"podSelector": selector, "policyTypes": ["Egress"], "egress": [{"to": [peer], "ports": ports}]}
    name = "chain-otlp"
    current = _kubectl("get", f"networkpolicy/{name}", "-n", "ad-test", "--ignore-not-found")
    if current is None:
        current = _kubectl("create", "-f", "-", "-n", "ad-test", body={
            "apiVersion": "networking.k8s.io/v1", "kind": "NetworkPolicy",
            "metadata": {"name": name, "namespace": "ad-test", "labels": {"arc-owner": run}},
            "spec": spec,
        })
    _require(current["metadata"].get("labels", {}).get("arc-owner") == run and current["spec"] == spec,
             "unexpected existing chain-otlp policy")


def enable_vmcp(conf: dict) -> None:
    """Configure the v0.81.0 standalone server without changing auth or backends."""
    # Sampling at 100% and plaintext OTLP are only for this isolated lab.
    # The collector must discard session IDs, arguments and URL attributes.
    telemetry = {
        "serviceName": "vmcp",
        "endpoint": f"{COLLECTOR}:4318",
        "insecure": True,
        "tracingEnabled": True,
        "samplingRate": "1.0",
        "metricsEnabled": False,
        "enablePrometheusMetricsPath": False,
        "metricsOnTransportPort": False,
        "useLegacyAttributes": False,
    }
    _require("telemetry" not in conf or conf["telemetry"] == telemetry, "vMCP telemetry already configured")
    _allow_chain_exports(_verify_lab())
    conf["telemetry"] = telemetry


def enable_keycloak(container: dict) -> None:
    """Send native 26.8.3 spans without JDBC, cache or header capture."""
    settings = {
        "KC_TRACING_ENABLED": "true",
        "KC_TRACING_ENDPOINT": f"http://{COLLECTOR}:4317",
        "KC_TRACING_PROTOCOL": "grpc",
        "KC_TELEMETRY_SERVICE_NAME": "guitar-identity",
        "KC_TRACING_SAMPLER_RATIO": "1.0",
        "KC_TRACING_JDBC_ENABLED": "false",
        "KC_TRACING_INFINISPAN_ENABLED": "false",
    }
    _require(container.get("name") == "keycloak", "wrong container")
    env = container["env"]
    _require(not any(entry["name"] in settings for entry in env), "existing tracing settings")
    env.extend({"name": key, "value": value} for key, value in settings.items())


def enable_envoy() -> None:
    """Modify only the private proxy template before any Gateway uses it."""
    _verify_lab()
    gateways = _kubectl("get", "gateways.gateway.networking.k8s.io", "--all-namespaces")["items"]
    _require(not any(g["spec"]["gatewayClassName"] == "eg-private" for g in gateways),
             "install Envoy tracing before creating the private Gateway")
    resource = "envoyproxies.gateway.envoyproxy.io/private"
    proxy = _kubectl("get", resource, "-n", ENVOY_NS)
    provider = proxy["spec"]["provider"]
    telemetry = proxy["spec"]["telemetry"]
    _require(provider["kubernetes"]["envoyService"]["type"] == "ClusterIP"
             and telemetry["accessLog"]["disable"] is True, "unexpected private proxy settings")
    # Gateway v1.10.1 accepts host/port. This avoids granting its namespace-
    # scoped controller access to tracing. Revisit before v1.11 removes them.
    tracing = {
        "samplingRate": 100,
        "provider": {"type": "OpenTelemetry", "host": COLLECTOR, "port": 4317, "serviceName": "envoy"},
    }
    if "tracing" in telemetry:
        _require(telemetry["tracing"] == tracing, "proxy tracing already configured")
        return
    patch = [
        {"op": "test", "path": "/metadata/resourceVersion", "value": proxy["metadata"]["resourceVersion"]},
        {"op": "add", "path": "/spec/telemetry/tracing", "value": tracing},
    ]
    updated = _kubectl("patch", resource, "-n", ENVOY_NS, "--type=json", "--patch-file=/dev/stdin", body=patch)
    _require(updated["spec"]["telemetry"].get("tracing") == tracing, "Envoy tracing was not accepted")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=["envoy"])
    parser.parse_args()
    enable_envoy()
