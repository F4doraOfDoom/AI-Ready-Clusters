"""Build Guitar Co release files without kubectl, credentials or an acceptance VM."""

import argparse
import hashlib
import json
from pathlib import Path

import yaml

from chain import sidecar
from shop import approved, cedar_permissions, stores as data_stores, workloads

APPS = "guitar-shop"
STACK = Path(__file__).resolve().parent
LABELS = {
    "app.kubernetes.io/part-of": "guitar-co",
    "app.kubernetes.io/managed-by": "guitar-release",
}


def resource(kind, name, api="v1", **body):
    return {
        "apiVersion": api,
        "kind": kind,
        "metadata": {"namespace": APPS, "name": name, "labels": LABELS.copy()},
        **body,
    }


def stores():
    """Keep the tested store identities and claim names across pod replacement."""
    for name in data_stores.STORES:
        for obj in data_stores.manifests(name, LABELS):
            if obj["kind"] == "StatefulSet" and "volumeClaimTemplates" in obj["spec"]:
                obj["spec"]["persistentVolumeClaimRetentionPolicy"] = {
                    "whenDeleted": "Retain",
                    "whenScaled": "Retain",
                }
            yield obj


def dependencies():
    # This volume is replaceable, but do not reinstall over a running interpreter.
    claim, job = workloads.dependency_specs()
    claim["storageClassName"] = "local-path"
    # The installer runs before the application pods. Bound its cold-start peak
    # separately so it cannot use all memory on an otherwise idle node.
    job["template"]["spec"]["containers"][0]["resources"] = {
        "requests": {"cpu": "100m", "memory": "128Mi"},
        "limits": {"cpu": "1", "memory": "512Mi"},
    }
    yield resource("PersistentVolumeClaim", "guitar-deps", spec=claim)
    yield resource("Job", "guitar-deps", "batch/v1", spec=job)


def applications():
    for system in [*approved.systems, "web"]:
        name = "guitar-" + system
        files, service, deployment = workloads.application(system)
        yield resource("ConfigMap", name, data=files)
        yield resource("Service", name, spec=service)
        yield resource("Deployment", name, "apps/v1", spec=deployment)


def mcp():
    """Reuse the tested loopback vMCP + translator pair, without the test issuer.

    Only platform-approved bindings and OIDC/Cedar configuration are projected.
    Application code comes from the release, never an identity configuration.
    """
    pod = sidecar.runtime(shop=True)
    src = (STACK / "shop" / "translate.py").read_text()
    yield resource("ConfigMap", "guitar-translator", data={"fixture.py": src})
    for volume in pod["volumes"]:
        if volume["name"] == "fixture":
            del volume["configMap"]
            volume["projected"] = {
                "sources": [
                    {"configMap": {"name": "guitar-translator"}},
                    {
                        "configMap": {
                            "name": "chain-config",
                            "items": [
                                {"key": "bindings.json", "path": "bindings.json"}
                            ],
                        }
                    },
                ]
            }
    labels = {"app": "guitar-mcp"}
    template = {
        "metadata": {
            "labels": labels.copy(),
            "annotations": {"demo.hash": hashlib.sha256(src.encode()).hexdigest()},
        },
        "spec": pod,
    }
    yield resource(
        "Deployment",
        "guitar-mcp",
        "apps/v1",
        spec={
            "replicas": 1,
            "strategy": {"type": "Recreate"},
            "selector": {"matchLabels": labels},
            "template": template,
        },
    )


def render(destination: Path) -> None:
    destination = destination.resolve()
    if destination.is_relative_to(STACK.parent):
        raise SystemExit("Choose a new release directory outside the checkout.")
    steps = {
        "01-stores.yaml": stores,
        "02-dependencies.yaml": dependencies,
        "03-shop.yaml": applications,
        "04-mcp.yaml": mcp,
    }
    # Build everything first. A missing source must not leave a partial release.
    files = {
        name: yaml.safe_dump_all(build(), sort_keys=False).encode()
        for name, build in steps.items()
    }
    # This is reviewed input to chain-config, not a Kubernetes manifest.
    operations = {
        f"{system}_{operation}": method
        for system in approved.systems
        for operation, method in approved.ops(system)
    }
    policies = cedar_permissions.compile_permissions(operations)
    files["cedar-policies.json"] = (json.dumps(policies, indent=2) + "\n").encode()
    checksums = "".join(
        f"{hashlib.sha256(data).hexdigest()}  {name}\n" for name, data in files.items()
    )
    try:
        destination.mkdir(mode=0o700)
    except FileExistsError:
        raise SystemExit("Refusing to overwrite an existing release.") from None
    for name, data in files.items():
        (destination / name).write_bytes(data)
    (destination / "SHA256SUMS").write_text(checksums)
    print(
        "Rendered stores, dependencies, six APIs, storefront and loopback MCP workloads."
    )
    print(
        "No cluster contacted. Review stack/README.md for required isolation, identity and storage."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, required=True, help="new directory outside the checkout"
    )
    render(parser.parse_args().output)
