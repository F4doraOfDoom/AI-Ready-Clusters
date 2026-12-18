"""Materialize only the selected application files in a flat, read-only /app."""

import hashlib
import json
from pathlib import Path

from approved import systems
from library import proxy, put, py, verify_owner, wait


def sources(system: str) -> dict[str, str]:
    if system == "web":
        files = [
            Path("webapp.py"),
            *(f for f in Path("web").iterdir() if f.suffix in (".html", ".css", ".js", ".svg")),
        ]
    else:
        files = [Path(name) for name in ("services.py", "workflow.py", "events.py", "storage.py")]
        if system == "catalog":
            files.extend([Path("catalog.json"), Path("employee.py")])
        if system in ("catalog", "inventory"):
            files.append(Path("projection.py"))
    return {file.name: file.read_text() for file in files}


def expose(system: str, name: str, labels: dict[str, str]) -> None:
    """Allow Envoy to reach the workflow APIs. NetworkPolicy filters ports,
    not paths. Web can reach the two projections on 8088 and Catalog on
    8000, where the employee endpoint independently verifies each edit.
    """
    ingress = (
        []
        if system == "web"
        else [{"from": [{"podSelector": {"matchLabels": proxy}}], "ports": [{"port": 8000}]}]
    )
    if system == "catalog":
        ingress.append(
            {
                "from": [{"podSelector": {"matchLabels": {"app": "guitar-web"}}}],
                "ports": [{"port": 8000}],
            }
        )
    ports = [dict(name="api", port=8000)]
    if system in ("inventory", "catalog"):
        ingress.append(
            {
                "from": [{"podSelector": {"matchLabels": {"app": "guitar-web"}}}],
                "ports": [{"port": 8088}],
            }
        )
        ports.append(dict(name="items", port=8088))
    put(
        "NetworkPolicy",
        name,
        dict(podSelector=dict(matchLabels=labels), policyTypes=["Ingress"], ingress=ingress),
        "networking.k8s.io/v1",
    )
    put("Service", name, dict(selector=labels, ports=ports))


def build_pod(system: str, name: str, data: dict[str, str]) -> dict:
    web = system == "web"
    keys = [
        dict(key=key, path=("web/" if web and key != "webapp.py" else "") + key) for key in data
    ]
    security = dict(
        runAsUser=65532,
        runAsNonRoot=True,
        allowPrivilegeEscalation=False,
        capabilities={"drop": ["ALL"]},
        readOnlyRootFilesystem=True,
    )
    app_container = dict(
        name="app",
        image=py,
        command=[
            "python",
            "-B",
            "-m",
            "uvicorn",
            "webapp:app" if web else "services:app",
            "--no-access-log",
            "--host",
            "0.0.0.0",
            "--no-proxy-headers",
        ],
        workingDir="/app",
        env=[dict(name="SYSTEM", value=system), dict(name="PYTHONPATH", value="/deps")],
        securityContext=security,
        volumeMounts=[
            dict(name="lib", mountPath="/deps", readOnly=True),
            dict(name="src", mountPath="/app", readOnly=True),
        ],
        readinessProbe=dict(
            httpGet=dict(path="/api/guitars" if web else "/health", port=8000),
            periodSeconds=3,
            timeoutSeconds=3,
        ),
        resources=dict(
            limits={"memory": "142Mi", "cpu": "600m"}, requests={"memory": "45Mi", "cpu": "20m"}
        ),
    )
    if not web:
        app_container.update(envFrom=[{"secretRef": {"name": name}}])
    pod_spec = dict(
        automountServiceAccountToken=False,
        enableServiceLinks=False,
        terminationGracePeriodSeconds=6,
        containers=[app_container],
        volumes=[
            dict(name="lib", persistentVolumeClaim={"claimName": "guitar-deps", "readOnly": True}),
            dict(name="src", configMap=dict(name=name, items=keys)),
        ],
    )
    if system == "catalog":
        pod_spec["volumes"].append(
            dict(name="trust", configMap=dict(name="employee-trust", optional=True))
        )
        app_container["volumeMounts"].append(dict(name="trust", mountPath="/trust", readOnly=True))
    if system in ("inventory", "catalog"):
        pod_spec["containers"].append(
            dict(
                name="items",
                image=py,
                command=["python", "-B", "/app/projection.py"],
                securityContext=security,
                volumeMounts=[dict(name="src", mountPath="/app", readOnly=True)],
                resources=dict(limits={"memory": "38Mi"}),
            )
        )

    return pod_spec


def deploy(system: str) -> None:
    name = "guitar-" + system
    labels = {"app": name, "system": system}
    data = sources(system)
    put("ConfigMap", name, data=data)
    expose(system, name, labels)
    digest = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    put(
        "Deployment",
        name,
        dict(
            strategy=dict(type="Recreate"),
            selector=dict(matchLabels=labels),
            template=dict(
                metadata=dict(
                    labels=labels,
                    annotations={"demo.hash": digest},
                ),
                spec=build_pod(system, name, data),
            ),
        ),
        "apps/v1",
    )


if __name__ == "__main__":
    verify_owner()
    for system in systems + ["web"]:
        deploy(system)
    for system in systems + ["web"]:
        wait("rollout", "status", "deploy/guitar-" + system, "--timeout=180s")
