"""Test the real product entry point with no Kubernetes client or cluster."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[2]
SHOP = ROOT / "stack" / "shop"
sys.path.insert(0, str(SHOP))
from approved import ops, systems
from bindings import compile_directory


class Release(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.home = Path(temp.name)
        # An application distribution must not depend on the test harness.
        source = cls.home / "product"
        # Exclude disposable identity, install scripts and tests, too. The retained
        # builder can only depend on runtime files and pure manifest templates.
        (source / "stack" / "chain").mkdir(parents=True)
        for name in ("render.py", "vmcp.yaml", "chain/sidecar.py"):
            shutil.copy2(ROOT / "stack" / name, source / "stack" / name)
        shutil.copytree(
            SHOP,
            source / "stack" / "shop",
            ignore=shutil.ignore_patterns(
                "acceptance.py",
                "activate",
                "*_check.py",
                "configure.py",
                "deploy.py",
                "infra.py",
                "library.py",
                "routing.py",
                "stop-forward",
                "warm.py",
                "__pycache__",
            ),
        )
        shutil.copy2(ROOT / "deploy", source / "deploy")
        cls.output = cls.home / "release"
        cls.command = [str(source / "deploy"), "--output", str(cls.output)]
        cls.env = {
            "HOME": str(cls.home),
            "PATH": str(Path(sys.executable).parent) + ":/bin:/usr/bin",
        }
        subprocess.run(
            cls.command, cwd=cls.home, env=cls.env, check=True, capture_output=True
        )
        cls.resources = {}
        for file in cls.output.glob("*.yaml"):
            for obj in yaml.safe_load_all(file.read_text()):
                key = (obj["kind"], obj["metadata"]["name"])
                if key in cls.resources:
                    raise ValueError("Repeated workload")
                cls.resources[key] = obj

    def test_standalone_release_and_overwrite_protection(self):
        sums = (self.output / "SHA256SUMS").read_text().splitlines()
        self.assertEqual(len(sums), 5)
        attempt = subprocess.run(
            self.command, cwd=self.home, env=self.env, capture_output=True
        )
        self.assertNotEqual(attempt.returncode, 0)
        for line in sums:
            digest, name = line.split()
            self.assertEqual(
                hashlib.sha256((self.output / name).read_bytes()).hexdigest(), digest
            )

    def test_persistence_and_scope(self):
        self.assertEqual(
            {k for k, _ in self.resources},
            {
                "Deployment",
                "Service",
                "ConfigMap",
                "PersistentVolumeClaim",
                "StatefulSet",
                "Job",
            },
        )
        for (kind, name), obj in self.resources.items():
            self.assertIn(obj["metadata"]["namespace"], ("guitar-shop", "guitar-data"))
            if kind == "Service":
                self.assertEqual(obj["spec"].get("type", "ClusterIP"), "ClusterIP")
                self.assertNotIn("externalIPs", obj["spec"])
            if kind in {"Deployment", "StatefulSet", "Job"}:
                spec = obj["spec"]["template"]["spec"]
                self.assertFalse(spec["automountServiceAccountToken"])
                for c in spec["containers"]:
                    self.assertIn("@sha256:", c["image"])
        for name in ("postgres", "rabbitmq"):
            spec = self.resources["StatefulSet", name]["spec"]
            self.assertEqual(
                spec["persistentVolumeClaimRetentionPolicy"],
                {"whenDeleted": "Retain", "whenScaled": "Retain"},
            )
            self.assertEqual(
                spec["volumeClaimTemplates"][0]["metadata"]["name"], "data"
            )
        self.assertNotIn(
            "volumeClaimTemplates", self.resources["StatefulSet", "redis"]["spec"]
        )
        self.assertIn(("PersistentVolumeClaim", "guitar-deps"), self.resources)
        for name in ("postgres", "rabbitmq", "redis"):
            selector = self.resources["Service", name]["spec"]["selector"]
            spec = self.resources["StatefulSet", name]["spec"]
            self.assertEqual(spec["selector"]["matchLabels"], selector)
            self.assertEqual(spec["template"]["metadata"]["labels"], selector)
            self.assertNotIn("arc-owner", selector)

    def test_apps_use_release_sources_and_private_mcp(self):
        for system in [*systems, "web"]:
            name = "guitar-" + system
            data = self.resources["ConfigMap", name]["data"]
            pod = self.resources["Deployment", name]["spec"]["template"]["spec"]
            expected = "webapp.py" if system == "web" else "services.py"
            self.assertEqual(data[expected], (SHOP / expected).read_text())
            self.assertEqual(
                pod["volumes"][0]["persistentVolumeClaim"]["claimName"], "guitar-deps"
            )
            self.assertEqual(pod["containers"][0]["env"][0]["value"], system)
        vmcp = self.resources["Deployment", "guitar-mcp"]["spec"]["template"]["spec"]
        self.assertNotIn(("Service", "guitar-mcp"), self.resources)
        self.assertEqual(vmcp["containers"][1]["args"][4], "127.0.0.1")
        self.assertEqual(len([k for k in self.resources if k[0] == "Deployment"]), 8)
        code = """from pathlib import Path
from deploy import release_workloads
import sys
if len(release_workloads(Path(sys.argv[1]))) != 7:
    raise SystemExit("Missing fixture workload")
"""
        subprocess.run(
            [sys.executable, "-B", "-c", code, self.output / "03-shop.yaml"],
            cwd=SHOP,
            check=True,
        )

    def test_approved_bindings_are_fixed_and_parameter_free(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for system in systems:
                paths = {"/" + op: {method.lower(): {}} for op, method in ops(system)}
                paths["/unlisted"] = {"get": {}}
                (root / (system + ".json")).write_text(json.dumps({"paths": paths}))
            tools = compile_directory(root)
            self.assertEqual(list(tools), systems)
            self.assertEqual(sum(map(len, tools.values())), 14)
            self.assertEqual(tools["inventory"]["inventory_reserve"]["method"], "POST")
            self.assertNotIn("catalog_unlisted", tools["catalog"])
            (root / "catalog.json").write_text(
                '{"paths":{"/items":{"get":{"requestBody":{"x":1}}}}}'
            )
            with self.assertRaises(ValueError):
                compile_directory(root)


if __name__ == "__main__":
    unittest.main()
