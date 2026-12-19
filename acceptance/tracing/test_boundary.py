"""Parser and safety checks only. Cluster evidence comes from the separate live verifier."""

import base64
from unittest import TestCase
from unittest.mock import patch

from tracing import cilium, hubble, verify


class TraceBoundary(TestCase):
    def test_pressure_or_existing_vm_stops_before_install(self):
        with patch.object(cilium.sp, "check_output", return_value=b"2"):
            with self.assertRaisesRegex(SystemExit, "memory pressure"):
                cilium.preflight()
        with patch.dict(cilium.os.environ, {"RUN_ID": "existing", "ARC_TRACING": "1"}):
            with self.assertRaisesRegex(SystemExit, "fresh"):
                cilium.owner()

    def test_only_isolated_tracing_profile_disables_flannel(self):
        profile = cilium.template()
        self.assertIn("--flannel-backend=none", profile)
        self.assertIn("--disable-network-policy", profile)
        self.assertNotIn("--disable-kube-proxy", profile)
        self.assertNotIn("--flannel-backend", (cilium.BASE / "isolated.yaml").read_text())

    def test_hubble_needs_specific_policy_drop(self):
        ns = hubble.ENVOY_NS
        flow = dict(verdict="DROPPED", drop_reason_desc="POLICY_DENIED",
                    source=dict(namespace=ns, pod_name="unrelated"),
                    destination=dict(namespace=ns, pod_name="farm-example"),
                    l4={"TCP": {"destination_port": 8000}})
        self.assertTrue(hubble.observed_drop(flow))
        self.assertFalse(hubble.observed_drop({**flow, "drop_reason_desc": "UNKNOWN"}))
        self.assertFalse(hubble.observed_drop({**flow, "verdict": "FORWARDED"}))
        self.assertFalse(hubble.observed_drop({**flow, "source": {"namespace": "unrelated"}}))

    def test_protobuf_and_hex_ids_are_identical(self):
        identifier = bytes(range(16))
        self.assertEqual(verify.decode_id(base64.b64encode(identifier).decode(), 32), identifier.hex())
        self.assertEqual(verify.decode_id(identifier.hex(), 32), identifier.hex())
        with self.assertRaises(SystemExit):
            verify.decode_id("AA==", 32)

    def test_unexpected_fields_are_rejected_before_reporting(self):
        data = {"resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "envoy"}}]},
                "scopeSpans": [{"spans": [{"attributes": [{"key": "unexpected", "value": {"stringValue": ""}}]}]}]}
        with self.assertRaisesRegex(SystemExit, "unexpected telemetry"):
            verify.spans({"batches": [data]})
