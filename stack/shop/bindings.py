"""Compile reviewed operations from supplied OpenAPI documents, without a cluster."""

import argparse
import json
from pathlib import Path

from approved import ops, systems


def compile_system(system: str, spec: dict) -> dict:
    """Routes are platform-owned. OpenAPI supplies a compatible shape and summary."""
    if system not in systems:
        raise ValueError("Unknown Guitar Co backend")
    tools = {}
    for op, method in ops(system):
        route = spec["paths"]["/" + op]
        operation = route[method.lower()]
        if (
            route.get("parameters")
            or operation.get("parameters")
            or operation.get("requestBody")
        ):
            raise ValueError(f"Expected a parameter-free route for {system}/{op}")
        tools[system + "_" + op] = {
            "method": method,
            "path": f"/{system}/{op}",
            "description": operation.get("summary", op)[:90],
        }
    return tools


def compile_directory(directory: Path) -> dict:
    """Preserve the port order consumed by the translator's loopback servers."""
    bindings = {}
    for system in systems:
        path = directory / (system + ".json")
        if not path.is_file() or path.is_symlink() or path.stat().st_size > 1048576:
            raise ValueError(f"Missing or invalid schema for {system}")
        bindings[system] = compile_system(system, json.loads(path.read_bytes()))
    return bindings


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    print(json.dumps(compile_directory(parser.parse_args().directory), indent=2))
