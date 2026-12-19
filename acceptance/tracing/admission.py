"""Install native Python admission before shop/deploy.py in an owned, disposable VM.

Run 'python tracing/admission.py install' from acceptance, then 'verify'
after the unchanged rollouts. Admission timeouts must not stop the application.
The checks here deliberately fail on missed injection. A VM teardown also
removes these cluster resources and the short-lived webhook certificate.
"""

import argparse
from base64 import b64encode
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
import yaml

if __package__:
    from .native import ENVOY_NS, LABCTL, _kubectl, _require, _verify_lab
else:
    from native import ENVOY_NS, LABCTL, _kubectl, _require, _verify_lab


SYSTEMS = ["catalog", "inventory", "orders", "payments", "fulfillment", "delivery"]
APPS = ["guitar-" + name for name in SYSTEMS]
NAME = "guitar-injector"
CRD = "instrumentations.opentelemetry.io"
RELEASE = ("https://github.com/open-telemetry/opentelemetry-operator/releases/"
           "download/v0.165.0/opentelemetry-operator.yaml")
CHECKSUM = "4014168d515d74f333d9e8d6fe4371a844973f2b83e2230327dd9b74b61abc37"
RESOURCES = list(yaml.safe_load_all(Path(__file__).with_suffix(".yaml").read_text()))
PYTHON = next(d for d in RESOURCES if d["kind"] == "Instrumentation")["spec"]["python"]
SDK = "/otel-auto-instrumentation-python"
PYTHONPATH = f"{SDK}/opentelemetry/instrumentation/auto_instrumentation:/deps:{SDK}"
INJECT = "instrumentation.opentelemetry.io/inject-python"


def instrumentation_crd() -> dict:
    """Extract only the upstream schema. An offline mirror must match exactly."""
    mirror = os.getenv("OTEL_OPERATOR_MANIFEST")
    raw = Path(mirror).read_bytes() if mirror else subprocess.check_output(
        ["curl", "-fsSL", "--retry", "2", "--max-time", "60", "--proto", "=https", RELEASE]
    )
    _require(sha256(raw).hexdigest() == CHECKSUM, "Operator release checksum mismatch")
    return next(d for d in yaml.safe_load_all(raw)
                if d["kind"] == "CustomResourceDefinition" and d["metadata"]["name"] == CRD)


def webhook_tls() -> dict:
    """Ephemeral self-signed trust anchor for this one admission Service."""
    host = NAME + ".tracing.svc"
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, host)])
    now = datetime.now(timezone.utc)
    certificate = (
        x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
        .serial_number(x509.random_serial_number()).public_key(key.public_key())
        .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=2))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]), critical=False)
        .sign(key, hashes.SHA256())
    )
    pem = serialization.Encoding.PEM
    return {
        "apiVersion": "v1", "kind": "Secret", "type": "kubernetes.io/tls",
        "metadata": {"name": NAME + "-tls", "namespace": "tracing"},
        "data": {
            "tls.crt": b64encode(certificate.public_bytes(pem)).decode(),
            "tls.key": b64encode(key.private_bytes(
                pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
            )).decode(),
        },
    }


def registration(ca_bundle: str) -> list[dict]:
    """Kubernetes 1.36+ applies the policy before the operator's pod webhook.

    Use identical selectors in both places. Pods with a matching app label but
    a different SYSTEM, entry point or existing SDK must not be instrumented.
    """
    rules = [{"apiGroups": [""], "apiVersions": ["v1"], "resources": ["pods"],
              "operations": ["CREATE"], "scope": "Namespaced"}]
    selectors = {
        "namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": ENVOY_NS}},
        "objectSelector": {"matchExpressions": [
            {"key": "app", "operator": "In", "values": APPS},
            {"key": "system", "operator": "In", "values": SYSTEMS},
        ]},
    }
    conditions = [
        {"name": "exact-pair", "expression":
         "object.metadata.labels['app'] == 'guitar-' + object.metadata.labels['system']"},
        {"name": "shop-template", "expression":
         "has(object.metadata.annotations) && 'demo.hash' in object.metadata.annotations && "
         "(!has(object.spec.initContainers) || size(object.spec.initContainers) == 0)"},
        {"name": "shop-main", "expression":
         "object.spec.containers.exists(c, c.name == 'app' && has(c.command) && "
         "'services:app' in c.command && has(c.env) && "
         "c.env.exists(e, e.name == 'SYSTEM' && e.value == object.metadata.labels['system']) && "
         "c.env.exists(e, e.name == 'PYTHONPATH' && e.value == '/deps') && "
         "!c.env.exists(e, e.name.startsWith('OTEL_')))"},
    ]
    common = {"apiVersion": "admissionregistration.k8s.io/v1", "metadata": {"name": NAME}}
    policy = {
        "failurePolicy": "Ignore", "reinvocationPolicy": "Never",
        "matchConditions": conditions + [{
            "name": "unconfigured",
            "expression": "!object.metadata.annotations.exists(k, "
                          "k.startsWith('instrumentation.opentelemetry.io/'))",
        }],
        "matchConstraints": {**selectors, "resourceRules": rules},
        "mutations": [{"patchType": "ApplyConfiguration", "applyConfiguration": {
            "expression": """Object{metadata: Object.metadata{annotations: {
                "instrumentation.opentelemetry.io/inject-python": "guitar",
                "instrumentation.opentelemetry.io/container-names": "app"
            }}}"""
        }}],
    }
    webhook = {
        **selectors, "name": "guitar.tracing.opentelemetry.io",
        "rules": rules, "failurePolicy": "Ignore",
        "matchConditions": conditions + [{
            "name": "platform-annotation",
            "expression": f"object.metadata.annotations['{INJECT}'] == 'guitar' && "
                          "object.metadata.annotations['instrumentation.opentelemetry.io/container-names'] == 'app'",
        }],
        "timeoutSeconds": 3, "sideEffects": "None", "admissionReviewVersions": ["v1"],
        "clientConfig": {"caBundle": ca_bundle, "service": {
            "name": NAME, "namespace": "tracing", "port": 443, "path": "/mutate-v1-pod",
        }},
    }
    return [
        {**common, "kind": "MutatingAdmissionPolicy", "spec": policy},
        {**common, "kind": "MutatingAdmissionPolicyBinding", "spec": {"policyName": NAME}},
        {**common, "kind": "MutatingWebhookConfiguration", "webhooks": [webhook]},
    ]


def _labctl(*args: str, body: dict | None = None) -> None:
    """Never copy secrets into command arguments, last-applied annotations or logs."""
    result = subprocess.run(
        [str(LABCTL), "kubectl", *args], input=json.dumps(body) if body else None,
        capture_output=True, text=True, timeout=210,
    )
    # Identify the failed phase without relaying stderr (which can echo Secret data).
    target = ", ".join(d["kind"] for d in body["items"]) if body else args[1]
    _require(result.returncode == 0, f"admission {args[0]} {target} failed")


def create(run: str, resources: list[dict]) -> None:
    # Fresh VMs only. Do not replace any pre-existing controller or webhook.
    for doc in resources:
        doc["metadata"].setdefault("labels", {})["arc-owner"] = run
    _labctl("create", "-f", "-", body={"apiVersion": "v1", "kind": "List", "items": resources})


def check_pod(pod: dict, system: str) -> None:
    name = "guitar-" + system
    spec = pod["spec"]
    init = spec.get("initContainers", [])
    _require(len(init) == 1 and init[0]["image"] == PYTHON["image"],
             f"{name} expected one native Python init container")
    app = next(c for c in spec["containers"] if c["name"] == "app")
    env = {e["name"]: e.get("value") for e in app["env"]}
    _require(len(env) == len(app["env"]) and env["SYSTEM"] == system
             and env["PYTHONPATH"] == PYTHONPATH and "services:app" in app["command"]
             and app["securityContext"]["readOnlyRootFilesystem"]
             and any(m["mountPath"] == "/deps" and m.get("readOnly") for m in app["volumeMounts"]),
             f"{name} lost its original app contract or has duplicate instrumentation")
    expected = {v["name"]: v["value"] for v in PYTHON["env"]}
    expected.update(OTEL_EXPORTER_OTLP_ENDPOINT="http://collector.tracing.svc:4318",
                    OTEL_PROPAGATORS="tracecontext", OTEL_TRACES_SAMPLER="parentbased_always_on")
    _require(all(env.get(k) == v for k, v in expected.items())
             and list(env).index("SYSTEM") < list(env).index("OTEL_SERVICE_NAME"),
             f"{name} unexpected Python telemetry settings")
    for other in spec["containers"]:
        if other["name"] != "app":
            _require(not any(e["name"].startswith("OTEL_") for e in other.get("env", []))
                     and not any(m["mountPath"] == SDK for m in other.get("volumeMounts", [])),
                     f"{name} sibling container was injected")


def probe(system: str) -> dict:
    # Render the actual team template from its normal working directory.
    code = ("import deploy, json, sys; s = sys.argv[1]; "
            "print(json.dumps(deploy.build_pod(s, 'guitar-' + s, deploy.sources(s))))")
    raw = subprocess.check_output([sys.executable, "-B", "-c", code, system],
                                  cwd=LABCTL.parent / "shop")
    return {
        "apiVersion": "v1", "kind": "Pod",
        "metadata": {"name": NAME + "-probe", "namespace": ENVOY_NS,
                     "labels": {"app": "guitar-" + system, "system": system},
                     "annotations": {"demo.hash": "dry-run"}},
        "spec": json.loads(raw),
    }


def dry_run(pod: dict) -> dict:
    return _kubectl("create", "--dry-run=server", "-f", "-", body=pod)


def preflight() -> None:
    _verify_lab()
    # A running webhook is insufficient. Wait for the admission policy,
    # operator cache and webhook registration to converge at the API server.
    inventory = probe("inventory")
    for _ in range(20):
        admitted = dry_run(inventory)
        if admitted["spec"].get("initContainers"):
            break
        time.sleep(2)
    _require(admitted["metadata"].get("annotations", {}).get(INJECT) == "guitar",
             "MutatingAdmissionPolicy did not mark the Inventory probe")
    check_pod(admitted, "inventory")
    configured = probe("catalog")
    configured["spec"]["containers"][0]["env"].append({"name": "OTEL_SERVICE_NAME", "value": "owned"})
    inventory["metadata"]["labels"]["app"] = "guitar-orders"
    for excluded in (inventory, configured, probe("web")):
        admitted = dry_run(excluded)
        _require(not admitted["spec"].get("initContainers")
                 and INJECT not in admitted["metadata"]["annotations"],
                 "dry-run injected an excluded workload")
    print("PASS admission preflight: native SDK, /deps, sibling, web, existing SDK and label exclusions")


def install() -> None:
    run = _verify_lab()
    create(run, [instrumentation_crd()])
    _labctl("wait", f"crd/{CRD}", "--for=condition=Established", "--timeout=60s")
    tls = webhook_tls()
    create(run, [tls, *RESOURCES])
    _labctl("rollout", "status", f"deployment/{NAME}", "-n", "tracing", "--timeout=180s")
    create(run, registration(tls["data"]["tls.crt"]))
    preflight()


def verify() -> None:
    _verify_lab()
    pods = _kubectl("get", "pods", "-n", ENVOY_NS, "-l", "app in (" + ",".join(APPS) + ")")
    for system in SYSTEMS:
        name = "guitar-" + system
        matches = [p for p in pods["items"] if p["metadata"]["labels"]["app"] == name]
        _require(len(matches) == 1 and any(
            c["type"] == "Ready" and c["status"] == "True"
            for c in matches[0]["status"].get("conditions", [])
        ), f"expected one ready {name} pod")
        pod = matches[0]
        check_pod(pod, system)
        # -S bypasses sitecustomize in the verifier. No second SDK or test exporter.
        _labctl("exec", pod["metadata"]["name"], "-n", ENVOY_NS, "-c", "app", "--",
                "python", "-BS", "-c", """
from importlib.metadata import distributions, entry_points
import os, sys
names = {ep.name for ep in entry_points(group='opentelemetry_instrumentor')}
sdk_count = sum(d.name.replace("_", "-") == 'opentelemetry-sdk' for d in distributions())
sys.exit(not (os.environ['OTEL_SERVICE_NAME'] == sys.argv[1] and
              {'fastapi', 'pika'} <= names and sdk_count == 1))
""", name)
    print("PASS admission: six ready apps, one SDK each, FastAPI and Pika plugins installed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    actions = {"install": install, "preflight": preflight, "verify": verify}
    parser.add_argument("action", choices=actions)
    args = parser.parse_args()
    actions[args.action]()
