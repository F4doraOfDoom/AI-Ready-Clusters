"""Compile reviewed Guitar Co tool grants into ToolHive Cedar policies."""

import json
import re
from pathlib import Path


DEFAULT = Path(__file__).with_name("cedar-permissions.json")
HUMAN = '(principal has claim_azp && principal.claim_azp == "human")'
GROUP = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,63}")


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate Cedar permission entry: {key}")
        result[key] = value
    return result


def compile_permissions(operations, path=DEFAULT):
    """Use only approved tools; an empty grant list adds no permit."""
    grants = json.loads(path.read_text(), object_pairs_hook=_unique_object)
    if not isinstance(grants, dict) or set(grants) != set(operations):
        raise ValueError("Cedar permission entries must match approved tool names")
    policies = []
    for name, method in operations.items():
        principals = grants[name]
        if not isinstance(principals, list) or any(
            not isinstance(p, str) or not (p == "@human" or GROUP.fullmatch(p))
            for p in principals
        ):
            raise ValueError(f"Invalid Cedar grant list for {name}")
        if len(principals) != len(set(principals)) or (
            method != "GET" and "@human" in principals
        ):
            raise ValueError(f"Duplicate grant or broad human write for {name}")
        if not principals:
            continue
        tests = [HUMAN if p == "@human" else f'principal in THVGroup::"{p}"' for p in principals]
        condition = " || ".join(tests)
        if len(tests) > 1:
            condition = f"({condition})"
        policies.append(
            f'permit(principal, action == Action::"call_tool", resource == Tool::"{name}") when {{ {condition} }};'
        )
    return policies
