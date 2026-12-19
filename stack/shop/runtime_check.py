"""Local FastAPI and transport contracts with the pod dependencies, no live stores.

Run from stack/shop. The independent platform policy is the expected
surface. Only the files in a deployment's projected volume enter its process.
"""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

import approved
import workloads
import events
import storage
import workflow


def mounted_schema(system: str) -> dict:
    name = "guitar-" + system
    sources = workloads.sources(system)
    spec = workloads.build_pod(system, name, sources)
    volume = next(v for v in spec["volumes"] if v["name"] == "src")
    with TemporaryDirectory() as directory:
        for item in volume["configMap"]["items"]:
            Path(directory, item["path"]).write_text(sources[item["key"]])
        # Don't leak imports from the checkout, user site or PYTHONPATH.
        code = """
import json, sys
sys.path.insert(0, '.')
from services import app
print(json.dumps(app.openapi()))
"""
        result = subprocess.check_output(
            [sys.executable, "-I", "-c", code], cwd=directory, env={"SYSTEM": system}
        )
        return json.loads(result)


class ServiceContracts(unittest.TestCase):
    def test_mounted_operations(self):
        for system in approved.systems:
            with self.subTest(system=system):
                paths = mounted_schema(system)["paths"]
                operations = {(path, method.upper()) for path in paths for method in paths[path]}
                expected = {("/" + op, method) for op, method in approved.ops(system)}
                for path, method in expected:
                    operation = paths[path][method.lower()]
                    self.assertFalse(operation.get("parameters"))
                    self.assertNotIn("requestBody", operation)
                expected.add(("/health", "GET"))
                if system == "catalog":
                    expected.update({("/employee", "GET"), ("/employee", "PATCH")})
                self.assertEqual(operations, expected)

    def test_ack_waits_for_committed_inbox(self):
        channel, method, props = MagicMock(), MagicMock(), MagicMock()
        body = json.dumps({"order_id": workflow.ORDER, "sku": workflow.SKU})
        with patch.object(events, "consume", side_effect=RuntimeError("rollback")):
            with self.assertRaises(RuntimeError):
                events.receive(workflow.orders, MagicMock(), channel, method, props, body)
        channel.basic_ack.assert_not_called()

    def test_no_sent_marker_without_confirmation(self):
        db, channel = MagicMock(), MagicMock()
        db.execute.return_value.fetchone.return_value = (1, "event", "stock.reserved", "cid", {})
        channel.basic_publish.side_effect = RuntimeError("no confirmation")
        with self.assertRaises(RuntimeError):
            events.publish(workflow.inventory, db, channel)
        self.assertEqual(db.execute.call_count, 1)
        self.assertIn("SELECT", db.execute.call_args.args[0])

    def test_repeated_reservation_reuses_the_message_id(self):
        db = MagicMock()
        for cid in ("initial", "retry"):
            storage.enqueue(db, "stock.reserved", cid, {"price_cents": 100})
        first, retry = db.execute.call_args_list
        self.assertEqual(first.args[1][0], retry.args[1][0])
        self.assertNotEqual(first.args[1][2], retry.args[1][2])

    def test_lifespan_resources_are_not_reused(self):
        from fastapi.testclient import TestClient

        with patch.dict(os.environ, SYSTEM="orders"):
            import services
        app = services.create_app(workflow.orders)
        with patch.object(services, "run_worker") as worker:
            with TestClient(app):
                first = app.state.ready
            self.assertTrue(worker.call_args.args[2].is_set())
            with TestClient(app):
                self.assertIsNot(first, app.state.ready)
        self.assertEqual(worker.call_count, 2)


if __name__ == "__main__":
    unittest.main()
