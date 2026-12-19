"""Offline checks for the admission contract. No kubeconfig or network required."""

from base64 import b64decode
from copy import deepcopy
from pathlib import Path
import unittest
from unittest.mock import patch

from cryptography import x509
import yaml

if __package__:
    from . import admission
else:
    import admission


def admitted(system: str) -> dict:
    """Model the pinned injector output on a real shop template for negative tests."""
    pod = admission.probe(system)
    pod["spec"]["initContainers"] = [{"image": admission.PYTHON["image"]}]
    app = pod["spec"]["containers"][0]
    next(e for e in app["env"] if e["name"] == "PYTHONPATH")["value"] = admission.PYTHONPATH
    app["env"].extend(deepcopy(admission.PYTHON["env"]))
    app["env"].extend([
        {"name": "OTEL_EXPORTER_OTLP_ENDPOINT", "value": "http://collector.tracing.svc:4318"},
        {"name": "OTEL_PROPAGATORS", "value": "tracecontext"},
        {"name": "OTEL_TRACES_SAMPLER", "value": "parentbased_always_on"},
    ])
    return pod


class Admission(unittest.TestCase):
    def test_install_and_verification_require_an_owned_lab(self):
        with patch.object(admission, "_verify_lab", side_effect=SystemExit), \
             patch.object(admission, "_labctl") as execute, \
             patch.object(admission, "_kubectl") as kubectl:
            for run in (admission.install, admission.preflight, admission.verify):
                with self.assertRaises(SystemExit):
                    run()
            execute.assert_not_called()
            kubectl.assert_not_called()

    def test_release_rejects_untrusted_manifest_before_parsing(self):
        with patch.object(admission.os, "getenv", return_value="mirror"), \
             patch.object(Path, "read_bytes", return_value=b"not trusted"):
            with self.assertRaisesRegex(SystemExit, "checksum"):
                admission.instrumentation_crd()

    def test_both_admission_layers_match_only_shop_creates(self):
        policy, binding, config = admission.registration("test")
        self.assertEqual(binding["spec"]["policyName"], policy["metadata"]["name"])
        webhook, = config["webhooks"]
        constraints = policy["spec"]["matchConstraints"]
        self.assertEqual(constraints["resourceRules"], webhook["rules"])
        rule, = webhook["rules"]
        self.assertEqual(rule["operations"], ["CREATE"])
        self.assertEqual(rule["resources"], ["pods"])
        for selector in ("namespaceSelector", "objectSelector"):
            self.assertEqual(constraints[selector], webhook[selector])
        self.assertEqual(webhook["namespaceSelector"]["matchLabels"],
                         {"kubernetes.io/metadata.name": "envoy-gateway-system"})
        docs = yaml.safe_load_all(Path(__file__).with_name("store.yaml").read_text())
        collector = next(d for d in docs if d["kind"] == "NetworkPolicy"
                         and d["metadata"]["name"] == "collector")
        ingress = next(r for r in collector["spec"]["ingress"]
                       if r["ports"] == [{"port": 4318}])
        def labels(selector):
            return {e["key"]: set(e["values"]) for e in selector["matchExpressions"]}
        self.assertEqual(labels(ingress["from"][0]["podSelector"]), labels(webhook["objectSelector"]))
        self.assertEqual(len(labels(webhook["objectSelector"])["app"]), 6)
        for layer in (policy["spec"], webhook):
            self.assertEqual(layer["failurePolicy"], "Ignore")
            rules = {r["name"]: r["expression"] for r in layer["matchConditions"]}
            self.assertIn("c.name == 'app'", rules["shop-main"])
            self.assertIn("'services:app'", rules["shop-main"])
            self.assertIn("['system']", rules["exact-pair"])
        self.assertEqual(webhook["clientConfig"]["service"]["path"], "/mutate-v1-pod")
        self.assertLessEqual(webhook["timeoutSeconds"], 3)

    def test_no_secret_access_or_workload_writes(self):
        for doc in admission.RESOURCES:
            for rule in doc.get("rules", []):
                self.assertFalse({"secrets", "*", "pods", "deployments"} & set(rule["resources"]))
                if rule["resources"] != ["events"]:
                    self.assertLessEqual(set(rule["verbs"]), {"get", "list", "watch"})
        cert = b64decode(admission.webhook_tls()["data"]["tls.crt"])
        names = x509.load_pem_x509_certificate(cert).extensions.get_extension_for_class(
            x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName)
        self.assertEqual(names, ["guitar-injector.tracing.svc"])

    def test_trace_only_http_and_pika(self):
        env = {e["name"]: e["value"] for e in admission.PYTHON["env"]}
        self.assertEqual(env["OTEL_SERVICE_NAME"], "guitar-$(SYSTEM)")
        self.assertEqual(env["OTEL_LOGS_EXPORTER"], "none")
        self.assertEqual(env["OTEL_METRICS_EXPORTER"], "none")
        self.assertEqual(env["OTEL_EXPORTER_OTLP_PROTOCOL"], "http/protobuf")
        disabled = set(env["OTEL_PYTHON_DISABLED_INSTRUMENTATIONS"].split(","))
        self.assertFalse({"fastapi", "pika", "*"} & disabled)
        self.assertTrue({"psycopg", "redis", "starlette"} <= disabled)
        self.assertEqual({k: v for k, v in env.items() if "CAPTURE" in k},
                         {"OTEL_INSTRUMENTATION_HTTP_CAPTURE_HEADERS_SERVER_REQUEST": "x-correlation-id"})

    def test_original_templates_support_injection(self):
        for system in admission.SYSTEMS:
            with self.subTest(system=system):
                admission.check_pod(admitted(system), system)

    def test_fail_open_webhook_still_fails_tracing_acceptance(self):
        # The policy annotated the pod, but the webhook timed out and
        # Kubernetes admitted it without injecting the SDK.
        pod = admission.probe("inventory")
        pod["metadata"]["annotations"][admission.INJECT] = "guitar"
        with patch.object(admission, "_verify_lab"), \
             patch.object(admission, "dry_run", return_value=pod), \
             patch.object(admission.time, "sleep"):
            with self.assertRaisesRegex(SystemExit, "expected one native"):
                admission.preflight()

    def test_missing_duplicate_wrong_mount_and_sibling_injection_fail(self):
        original = admitted("inventory")
        with self.assertRaises(SystemExit):
            admission.check_pod(admission.probe("inventory"), "inventory")
        for mutate in (
            lambda spec: spec["initContainers"].extend(spec["initContainers"]),
            lambda spec: spec["containers"][0]["volumeMounts"].clear(),
            lambda spec: spec["containers"][0]["env"].append({"name": "PYTHONPATH", "value": "/deps"}),
            lambda spec: spec["containers"][1].update(env=[{"name": "OTEL_SERVICE_NAME"}]),
        ):
            pod = deepcopy(original)
            mutate(pod["spec"])
            with self.assertRaises(SystemExit):
                admission.check_pod(pod, "inventory")


if __name__ == "__main__":
    unittest.main()
