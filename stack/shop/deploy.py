"""Install the shared application workloads in an owned disposable VM."""

from pathlib import Path
import os
import yaml

from approved import systems
from library import proxy, put, verify_owner, wait
from workloads import application


def expose(system: str, name: str, labels: dict[str, str]) -> None:
    """Allow Envoy to reach the workflow APIs. NetworkPolicy filters ports,
    not paths. Web can reach the two projections on 8088 and Catalog on
    8000, where the employee endpoint independently verifies each edit.
    """
    ingress = (
        []
        if system == "web"
        else [
            {
                "from": [{"podSelector": {"matchLabels": proxy}}],
                "ports": [{"port": 8000}],
            }
        ]
    )
    if system == "catalog":
        ingress.append(
            {
                "from": [{"podSelector": {"matchLabels": {"app": "guitar-web"}}}],
                "ports": [{"port": 8000}],
            }
        )
    if system in ("inventory", "catalog"):
        ingress.append(
            {
                "from": [{"podSelector": {"matchLabels": {"app": "guitar-web"}}}],
                "ports": [{"port": 8088}],
            }
        )
    put(
        "NetworkPolicy",
        name,
        dict(
            podSelector=dict(matchLabels=labels),
            policyTypes=["Ingress"],
            ingress=ingress,
        ),
        "networking.k8s.io/v1",
    )


def release_workloads(path: Path):
    """Only accept the current checkout's fixed application bundle.

    Use the same pod templates as the retained shop. The fixture supplies
    its own namespace and isolation before any workload may start.
    """
    objects = list(yaml.safe_load_all(path.read_text()))
    if len(objects) != 3 * (len(systems) + 1):
        raise ValueError("Unexpected number of application resources")
    result = {}
    for index, system in enumerate([*systems, "web"]):
        name = "guitar-" + system
        group = objects[index * 3 : index * 3 + 3]
        for obj, kind in zip(group, ("ConfigMap", "Service", "Deployment")):
            if obj["kind"] != kind or obj["metadata"]["name"] != name:
                raise ValueError("Unexpected application resource")
        payload = group[0]["data"], group[1]["spec"], group[2]["spec"]
        if payload != application(system):
            raise ValueError("Workload diverged from the current checkout")
        result[system] = payload
    return result


if __name__ == "__main__":
    verify_owner()
    workloads = release_workloads(
        Path(os.environ["STATE"]) / "release" / "03-shop.yaml"
    )
    for system, (data, service, deployment) in workloads.items():
        name = "guitar-" + system
        put("ConfigMap", name, data=data)
        expose(system, name, service["selector"])
        put("Service", name, service)
        put("Deployment", name, deployment, "apps/v1")
    for system in workloads:
        wait("rollout", "status", "deploy/guitar-" + system, "--timeout=180s")
