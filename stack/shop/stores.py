"""Shared stateful workloads. No test owner, kubeconfig, Secret values or policy changes."""

DATA = "guitar-data"
STORES = {
    # Official Alpine multi-platform image indexes, including linux/arm64.
    "postgres": (
        "17.12-alpine",
        "84962f84a57fd2e6333de040999ad81cb6497e10bbf428579955fec06c5db325",
        5432,
        70,
        70,
        72,
        248,
        500,
    ),
    "rabbitmq": (
        "4.4.2-alpine",
        "7238c0fb55d0f18f338b675113e8d09222a2bf9749cd3bccc74e88a8fae99151",
        5672,
        100,
        101,
        112,
        300,
        600,
    ),
    "redis": (
        "8.4.10-alpine",
        "0c0e8ac24792a847348f32f0f319315f450ce05b497cc5ca73aaaa60021e3b45",
        6379,
        999,
        1000,
        16,
        64,
        150,
    ),
}


def manifests(name: str, owner_labels: dict[str, str]):
    """Preserve the pod hostname, data mount and volumeClaimTemplate on updates."""
    tag, digest, port, uid, gid, mem_req, mem_limit, cpu = STORES[name]
    labels = {"app": name, **owner_labels}
    sel = {"matchLabels": labels}

    def resource(kind, version, spec):
        return {
            "apiVersion": version,
            "kind": kind,
            "metadata": {
                "name": name,
                "namespace": DATA,
                "labels": owner_labels.copy(),
            },
            "spec": spec,
        }

    yield resource(
        "Service",
        "v1",
        {
            "type": "ClusterIP",
            "selector": labels,
            "ports": [{"name": name, "port": port, "targetPort": port}],
        },
    )
    path = {
        "postgres": "/var/lib/postgresql/data",
        "rabbitmq": "/var/lib/rabbitmq",
        "redis": "/data",
    }[name]
    mounts = [
        {"name": "data", "mountPath": path},
        {"name": "bootstrap", "mountPath": "/bootstrap", "readOnly": True},
    ]
    volumes = [
        {
            "name": "bootstrap",
            "secret": {"secretName": name + "-bootstrap", "defaultMode": 0o440},
        }
    ]
    args = []
    env = {}
    if name == "postgres":
        mounts.append(
            {
                "name": "bootstrap",
                "mountPath": "/docker-entrypoint-initdb.d/bootstrap.sql",
                "subPath": "bootstrap.sql",
                "readOnly": True,
            }
        )
        env = {
            "POSTGRES_PASSWORD_FILE": "/bootstrap/admin",
            "PGDATA": path + "/pgdata",
            "POSTGRES_INITDB_ARGS": "--auth-host=scram-sha-256",
        }
        args = [
            "postgres",
            "-c",
            "shared_buffers=32MB",
            "-c",
            "work_mem=1MB",
            "-c",
            "maintenance_work_mem=16MB",
            "-c",
            "max_connections=42",
            "-c",
            "max_wal_size=256MB",
            "-c",
            "min_wal_size=64MB",
            "-c",
            "log_min_error_statement=panic",
        ]
    if name == "rabbitmq":
        env = {
            "RABBITMQ_CONFIG_FILE": "/bootstrap/rabbitmq.conf",
            "RABBITMQ_SERVER_ADDITIONAL_ERL_ARGS": "+S 1:1 +A 4 +SDio 1 +SDcpu 1 +sbwt none",
            "ERL_FLAGS": "+S 1:1 +A 4",
        }
    if name == "redis":
        args = ["redis-server", "/bootstrap/redis.conf"]
        volumes.append({"name": "data", "emptyDir": {"sizeLimit": "64Mi"}})
    container = {
        "name": name,
        "image": f"docker.io/library/{name}:{tag}@sha256:{digest}",
        "imagePullPolicy": "IfNotPresent",
        "ports": [{"containerPort": port}],
        "volumeMounts": mounts,
        "env": [{"name": a, "value": b} for a, b in env.items()],
        "resources": {
            "requests": {"cpu": "40m", "memory": f"{mem_req}Mi"},
            "limits": {"cpu": f"{cpu}m", "memory": f"{mem_limit}Mi"},
        },
        "securityContext": {
            "allowPrivilegeEscalation": False,
            "capabilities": {"drop": ["ALL"]},
        },
        "readinessProbe": {
            "tcpSocket": {"port": port},
            "periodSeconds": 3,
            "timeoutSeconds": 2,
        },
    }
    if args:
        container["args"] = args
    pod = {
        "automountServiceAccountToken": False,
        "enableServiceLinks": False,
        "securityContext": {
            "runAsNonRoot": True,
            "runAsUser": uid,
            "runAsGroup": gid,
            "fsGroup": gid,
            "seccompProfile": {"type": "RuntimeDefault"},
        },
        "containers": [container],
        "volumes": volumes,
    }
    spec = {
        "replicas": 1,
        "serviceName": name,
        "selector": sel,
        "template": {"metadata": {"labels": labels}, "spec": pod},
    }
    if name != "redis":
        spec["volumeClaimTemplates"] = [
            {
                "metadata": {"name": "data", "labels": labels},
                "spec": {
                    "accessModes": ["ReadWriteOnce"],
                    "storageClassName": "local-path",
                    "resources": {
                        "requests": {
                            "storage": "1Gi" if name == "postgres" else "512Mi"
                        }
                    },
                },
            }
        ]
    yield resource("StatefulSet", "apps/v1", spec)
