"""Offline contract checks for the tracing hooks. Never invoke labctl."""

import json
import os
from pathlib import Path
from subprocess import CompletedProcess
import unittest
from unittest.mock import patch

from tracing import native


RUN = "arc-0102030405"
PROXY = "envoyproxies.gateway.envoyproxy.io/private"


class NativeTracing(unittest.TestCase):
    def setUp(self):
        self.writes = []
        self.ns = [{"metadata": {"name": name, "labels": {"arc-owner": RUN}}}
                   for name in ("ad-test", "tracing")]
        self.collector = {
            "type": "ClusterIP",
            "selector": {"app": "collector"},
            "ports": [{"protocol": "TCP", "port": p, "targetPort": p} for p in (4317, 4318)],
        }
        self.gateways = []
        self.policy = None
        self.proxy = {
            "metadata": {"resourceVersion": "42"},
            "spec": {
                "provider": {"kubernetes": {"envoyService": {"type": "ClusterIP"}}},
                "telemetry": {"accessLog": {"disable": True}},
            },
        }
        for mock in (
            patch.dict(os.environ, RUN_ID=RUN, STATE="/isolated", LIMA_HOME="/isolated/vm"),
            patch.object(Path, "is_dir", return_value=True),
            patch.object(Path, "is_symlink", return_value=False),
            patch.object(Path, "is_file", return_value=True),
            patch.object(Path, "read_text", return_value=RUN),
            patch.object(native.subprocess, "run", side_effect=self.respond),
        ):
            mock.start()
            self.addCleanup(mock.stop)

    def respond(self, argv, *, input, **kwargs):
        self.assertEqual(argv[:2], [str(native.LABCTL), "kubectl"])
        self.assertEqual(argv[-2:], ["-o", "json"])
        verb, target = argv[2:4]
        if verb == "get":
            data = {
                "nodes": {"items": [{"metadata": {"name": "lima-" + RUN}}]},
                "namespace": {"items": self.ns},
                "service/collector": {"spec": self.collector},
                "gateways.gateway.networking.k8s.io": {"items": self.gateways},
                PROXY: self.proxy,
                "networkpolicy/chain": {"spec": {
                    "podSelector": {"matchLabels": {"app": "chain"}}, "policyTypes": ["Ingress", "Egress"],
                }},
                "networkpolicy/chain-otlp": self.policy,
            }[target]
        elif verb == "create":
            self.assertEqual(argv[3:7], ["-f", "-", "-n", "ad-test"])
            self.policy = data = json.loads(input)
            self.writes.append(data)
        elif verb == "patch":
            self.assertEqual(argv[3:6], [PROXY, "-n", "envoy-gateway-system"])
            ops = json.loads(input)
            self.writes.append(ops)
            self.proxy["spec"]["telemetry"]["tracing"] = ops[1]["value"]
            data = self.proxy
        else:
            self.fail(f"Unexpected operation {verb}")
        return CompletedProcess(argv, 0, stdout=json.dumps(data) if data else "")

    def test_same_chain_policy_for_baseline_and_shop(self):
        for target in ("greenhouse", "guitar-api"):
            conf = {"outgoingAuth": {"audience": target}, "incomingAuth": {"type": "oidc"}}
            before = json.dumps(conf)
            native.enable_vmcp(conf)
            settings = conf.pop("telemetry")
            self.assertEqual(json.dumps(conf), before)
            self.assertEqual(settings["endpoint"], "collector.tracing.svc:4318")
            self.assertEqual(settings["serviceName"], "vmcp")
            self.assertTrue(settings["tracingEnabled"])
            self.assertEqual(settings["samplingRate"], "1.0")
            for flag in ("metricsEnabled", "enablePrometheusMetricsPath", "metricsOnTransportPort"):
                self.assertFalse(settings[flag])
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.policy["spec"], {
            "podSelector": {"matchLabels": {"app": "chain"}},
            "policyTypes": ["Egress"],
            "egress": [{
                "to": [{
                    "namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "tracing", "arc-owner": RUN}},
                    "podSelector": {"matchLabels": {"app": "collector"}},
                }],
                "ports": [{"protocol": "TCP", "port": 4317}, {"protocol": "TCP", "port": 4318}],
            }],
        })

    def test_envoy_only_patches_tracing_before_gateway_exists(self):
        native.enable_envoy()
        native.enable_envoy()
        self.assertEqual(self.writes, [[
            {"op": "test", "path": "/metadata/resourceVersion", "value": "42"},
            {"op": "add", "path": "/spec/telemetry/tracing", "value": {
                "samplingRate": 100,
                "provider": {"type": "OpenTelemetry", "host": "collector.tracing.svc",
                             "port": 4317, "serviceName": "envoy"},
            }},
        ]])

    def test_native_keycloak_keeps_security_settings(self):
        base = {"name": "JAVA_OPTS_APPEND", "value": "-XX:ActiveProcessorCount=1"}
        container = {"name": "keycloak", "env": [base.copy()]}
        native.enable_keycloak(container)
        self.assertEqual(container["env"][0], base)
        actual = {e["name"]: e["value"] for e in container["env"]}
        self.assertEqual(actual["KC_TRACING_ENDPOINT"], "http://collector.tracing.svc:4317")
        self.assertEqual(actual["KC_TRACING_JDBC_ENABLED"], "false")
        with self.assertRaises(SystemExit):
            native.enable_keycloak(container)
        with self.assertRaises(SystemExit):
            native.enable_keycloak({"name": "app"})

    def test_wrong_vm_home_stops_before_labctl(self):
        os.environ["LIMA_HOME"] = "/another-lab"
        with self.assertRaisesRegex(SystemExit, "owned"):
            native.enable_envoy()
        native.subprocess.run.assert_not_called()

    def test_unowned_namespace_and_external_collector_are_rejected(self):
        self.ns[1]["metadata"]["labels"].clear()
        with self.assertRaisesRegex(SystemExit, "ownership"):
            native.enable_vmcp({})
        self.ns[1]["metadata"]["labels"]["arc-owner"] = RUN
        self.collector["type"] = "LoadBalancer"
        with self.assertRaisesRegex(SystemExit, "collector"):
            native.enable_envoy()
        self.assertEqual(self.writes, [])

    def test_existing_gateway_or_other_exporters_are_left_alone(self):
        self.gateways.append({"spec": {"gatewayClassName": "eg-private"}})
        with self.assertRaisesRegex(SystemExit, "before creating"):
            native.enable_envoy()
        with self.assertRaisesRegex(SystemExit, "already configured"):
            native.enable_vmcp({"telemetry": {"endpoint": "another-collector"}})
        self.gateways.clear()
        self.proxy["spec"]["telemetry"]["tracing"] = {"provider": {"type": "Zipkin"}}
        with self.assertRaisesRegex(SystemExit, "already configured"):
            native.enable_envoy()
        self.assertEqual(self.writes, [])

    def test_no_replacement_of_unrelated_policy(self):
        self.policy = {"metadata": {"labels": {}}, "spec": {}}
        conf = {}
        with self.assertRaisesRegex(SystemExit, "chain-otlp"):
            native.enable_vmcp(conf)
        self.assertEqual(conf, {})
        self.assertEqual(self.writes, [])
