"""Single source of workload specifications for persistent and disposable Guitar Co."""

import hashlib
import json
from pathlib import Path

SHOP = Path(__file__).resolve().parent
PYTHON = "docker.io/library/python@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016"
DEPENDENCIES = (
    "fastapi==0.116.1",
    "uvicorn==0.35.0",
    "psycopg[binary]==3.2.13",
    "pika==1.3.2",
    "redis==6.4.0",
    "httpx==0.28.1",
    "pyjwt==2.10.1",
    "cryptography==51.0.1",
)


def dependency_specs() -> tuple[dict, dict]:
    """Install once onto a node-local claim, then mount it read-only in every app."""
    claim = dict(
        accessModes=["ReadWriteOnce"], resources={"requests": {"storage": "320Mi"}}
    )
    container = dict(
        name="install",
        image=PYTHON,
        command=[
            "python",
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "--no-cache-dir",
            "--target",
            "/libapp",
            *DEPENDENCIES,
        ],
        volumeMounts=[dict(name="lib", mountPath="/libapp")],
    )
    spec = dict(
        restartPolicy="Never",
        automountServiceAccountToken=False,
        containers=[container],
        volumes=[dict(name="lib", persistentVolumeClaim={"claimName": "guitar-deps"})],
    )
    return claim, dict(backoffLimit=1, template=dict(spec=spec))


def sources(system: str) -> dict[str, str]:
    if system == "web":
        files = [
            SHOP / "webapp.py",
            *(
                SHOP / "web" / file
                for file in (
                    "index.html",
                    "shop.js",
                    "shop.css",
                    "employee.html",
                    "employee.js",
                    "employee.css",
                    *(f"GC-{sku:02d}.svg" for sku in range(1, 7)),
                )
            ),
        ]
    else:
        files = [
            SHOP / name
            for name in ("services.py", "workflow.py", "events.py", "storage.py")
        ]
        if system == "catalog":
            files.extend([SHOP / "catalog.json", SHOP / "employee.py"])
        if system in ("catalog", "inventory"):
            files.append(SHOP / "projection.py")
    if any(file.resolve() != file for file in files):
        raise ValueError("Refusing linked application sources")
    return {file.name: file.read_text() for file in files}


def build_pod(system: str, name: str, data: dict[str, str]) -> dict:
    web = system == "web"
    keys = [
        dict(key=key, path=("web/" if web and key != "webapp.py" else "") + key)
        for key in data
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
        image=PYTHON,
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
            limits={"memory": "142Mi", "cpu": "600m"},
            requests={"memory": "45Mi", "cpu": "20m"},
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
            dict(
                name="lib",
                persistentVolumeClaim={"claimName": "guitar-deps", "readOnly": True},
            ),
            dict(name="src", configMap=dict(name=name, items=keys)),
        ],
    )
    if system == "catalog":
        pod_spec["volumes"].append(
            dict(name="trust", configMap=dict(name="employee-trust", optional=True))
        )
        app_container["volumeMounts"].append(
            dict(name="trust", mountPath="/trust", readOnly=True)
        )
    if system in ("inventory", "catalog"):
        pod_spec["containers"].append(
            dict(
                name="items",
                image=PYTHON,
                command=["python", "-B", "/app/projection.py"],
                securityContext=security,
                volumeMounts=[dict(name="src", mountPath="/app", readOnly=True)],
                resources=dict(limits={"memory": "38Mi"}),
            )
        )

    return pod_spec


def application(system: str) -> tuple[dict, dict, dict]:
    """Return the projected sources, Service spec and Deployment spec as one release."""
    name = "guitar-" + system
    labels = {"app": name, "system": system}
    data = sources(system)
    ports = [dict(name="api", port=8000)]
    if system in ("inventory", "catalog"):
        ports.append(dict(name="items", port=8088))
    digest = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    deployment = dict(
        strategy=dict(type="Recreate"),
        selector=dict(matchLabels=labels),
        template=dict(
            metadata=dict(labels=labels, annotations={"demo.hash": digest}),
            spec=build_pod(system, name, data),
        ),
    )
    return data, dict(selector=labels, ports=ports), deployment
