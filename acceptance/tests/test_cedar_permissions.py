import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "stack"))
from shop import approved, cedar_permissions


OPERATIONS = {
    f"{system}_{op}": method
    for system in approved.systems
    for op, method in approved.ops(system)
}


class TestCedarPermissions(unittest.TestCase):
    def test_policy_parity(self):
        expected = []
        for name, method in OPERATIONS.items():
            if method == "GET":
                condition = '(principal in THVGroup::"AllReads" || (principal has claim_azp && principal.claim_azp == "human"))'
            else:
                group = "Reservations" if name.startswith("inventory_") else "ChainWriters"
                condition = f'principal in THVGroup::"{group}"'
            expected.append(
                f'permit(principal, action == Action::"call_tool", resource == Tool::"{name}") when {{ {condition} }};'
            )
        self.assertEqual(cedar_permissions.compile_permissions(OPERATIONS), expected)

    def test_empty_grant_denies_and_invalid_grants_fail_render(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "permissions.json"
            original = json.loads(cedar_permissions.DEFAULT.read_text())
            for update in (
                {"unknown_tool": ["ChainWriters"]},
                {"orders_create": ["@human"]},
                {"orders_create": ['x"']},
                {"orders_create": ["ChainWriters", "ChainWriters"]},
            ):
                with self.subTest(update=update):
                    path.write_text(json.dumps(original | update))
                    with self.assertRaises(ValueError):
                        cedar_permissions.compile_permissions(OPERATIONS, path)
            path.write_text(json.dumps(original | {"orders_create": []}))
            self.assertFalse(any(
                'Tool::"orders_create"' in p
                for p in cedar_permissions.compile_permissions(OPERATIONS, path)
            ))
