"""Guitar Co isolated single-node stores. Run with the lab's STATE, RUN_ID and LIMA_HOME exports."""
import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys

import yaml

DATA = "guitar-data"
APPS = "envoy-gateway-system"
CLIENTS = ("catalog", "orders", "inventory", "fulfillment", "payments", "delivery")
ACL = r"^guitar\.(events|orders|inventory|fulfillment|payments|delivery)$"
STORES = {
    # Official Alpine multi-platform image indexes, including linux/arm64.
    "postgres": ("17.12-alpine", "84962f84a57fd2e6333de040999ad81cb6497e10bbf428579955fec06c5db325", 5432, 70, 70, 72, 248, 500),
    "rabbitmq": ("4.4.2-alpine", "7238c0fb55d0f18f338b675113e8d09222a2bf9749cd3bccc74e88a8fae99151", 5672, 100, 101, 112, 300, 600),
    "redis": ("8.4.10-alpine", "0c0e8ac24792a847348f32f0f319315f450ce05b497cc5ca73aaaa60021e3b45", 6379, 999, 1000, 16, 64, 150),
}
LAB = str(Path(__file__).resolve().parent.parent / "labctl")
OWNER = os.environ.get("RUN_ID", "")
LABELS = {"arc-owner": OWNER, "app.kubernetes.io/part-of": "guitar-co-data"}


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def k(*args, data=None, timeout=45):
    # Capture both streams, including admission errors. Never echo Secret bodies or connection strings.
    p = subprocess.run([LAB, "kubectl", *args], input=data, text=True, capture_output=True, timeout=timeout)
    require(p.returncode == 0, f"kubectl {args[0]} failed, output withheld. Inspect pod status and events.")
    return p.stdout.strip()


def get(kind, name, namespace=None):
    args = ["get", kind, name, "--ignore-not-found", "-o", "json"]
    if namespace:
        args += ["-n", namespace]
    return json.loads(k(*args) or "null")


def meta(name, ns=DATA):
    return dict(name=name, labels=LABELS, **({"namespace": ns} if ns else {}))


def obj(kind, name, ns=DATA, api="v1", **extra):
    return dict(apiVersion=api, kind=kind, metadata=meta(name, ns), **extra)


def owned(resource):
    labels = resource["metadata"].get("labels", {})
    require(all(labels.get(a) == b for a, b in LABELS.items()), "Refusing an unowned resource")


def verify_lab():
    state = Path(os.environ["STATE"]).resolve()
    require((state / "owner").read_text().strip() == OWNER and
            Path(os.environ["LIMA_HOME"]).resolve() == state / "vm", "Owner or Lima state mismatch")
    nodes = json.loads(k("get", "nodes", "-o", "json"))["items"]
    require(len(nodes) == 1 and nodes[0]["metadata"]["name"] == "lima-" + OWNER
            and nodes[0]["status"]["nodeInfo"]["architecture"] == "arm64", "Unexpected cluster")
    ns = get("namespace", "ad-test")
    require(ns and ns["metadata"]["labels"].get("arc-owner") == OWNER, "ad-test owner mismatch")
    require(get("namespace", APPS), "Missing application namespace")
    print("Verified cluster node and ad-test owner", OWNER, flush=True)


def create(resource):
    k("create", "-f", "-", data=yaml.safe_dump(resource))


def secret(name, values, ns=DATA):
    return obj("Secret", name, ns, immutable=True, type="Opaque", data={
        a: base64.b64encode(b.encode()).decode() for a, b in values.items()})


def read_secret(name, ns=DATA):
    item = get("secret", name, ns)
    if item is None:
        return None
    owned(item)
    return {a: base64.b64decode(b).decode() for a, b in item["data"].items()}


def b64(raw):
    return base64.b64encode(raw).decode()


def scram(pw, salt):
    salted = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 8192)
    client = hmac.digest(salted, b"Client Key", "sha256")
    stored = hashlib.sha256(client).digest()
    server = hmac.digest(salted, b"Server Key", "sha256")
    return f"SCRAM-SHA-256$8192:{b64(salt)}${b64(stored)}:{b64(server)}"


def material(seed):
    sql = ["REVOKE ALL ON DATABASE postgres, template0, template1 FROM PUBLIC;"]
    for app in CLIENTS:
        hashed = scram(seed[app], bytes.fromhex(seed[app+"Salt"]))
        sql.extend([
            f"CREATE ROLE {app} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 6 PASSWORD '{hashed}';",
            f"CREATE DATABASE {app} OWNER {app};",
            f"REVOKE ALL ON DATABASE {app} FROM PUBLIC;",
            f"GRANT CONNECT ON DATABASE {app} TO {app};",
        ])
    yield DATA, "postgres-bootstrap", {"admin": seed["pg"], "bootstrap.sql": "\n".join(sql) + "\n"}
    salt = bytes.fromhex(seed["mqSalt"])
    hashed = b64(salt + hashlib.sha256(salt + seed["mq"].encode()).digest())
    defs = {"users": [{"name": "guitar", "password_hash": hashed,
                       "hashing_algorithm": "rabbit_password_hashing_sha256", "tags": []}],
            "vhosts": [{"name": "guitar"}],
            "permissions": [{"user": "guitar", "vhost": "guitar", "configure": ACL, "read": ACL, "write": ACL}]}
    yield DATA, "rabbitmq-bootstrap", {
        "definitions.json": json.dumps(defs),
        "rabbitmq.conf": """definitions.import_backend = local_filesystem
definitions.local.path = /bootstrap/definitions.json
loopback_users.guest = true
vm_memory_high_watermark.absolute = 180MiB
disk_free_limit.absolute = 128MB
log.console.level = warning
""",
    }
    yield DATA, "redis-bootstrap", {"redis.conf": f"""bind 0.0.0.0
protected-mode yes
save ""
appendonly no
maxmemory 32mb
maxmemory-policy allkeys-lru
user default on >{seed['redis']} ~* +@read +@write +ping +client|setinfo -@dangerous
"""}
    for app in CLIENTS:
        values = {"DATABASE_URL": f"postgresql://{app}:{seed[app]}@postgres.{DATA}.svc:5432/{app}",
                  "AMQP_URL": f"amqp://guitar:{seed['mq']}@rabbitmq.{DATA}.svc:5672/guitar"}
        if app == "delivery":
            values["REDIS_URL"] = f"redis://:{seed['redis']}@redis.{DATA}.svc:6379/0"
        yield APPS, "guitar-" + app, values


def prepare_secrets(deploy):
    seed = read_secret("bootstrap-seed")
    if not seed:
        require(deploy, "No bootstrap seed")
        require(all(read_secret("guitar-"+app, APPS) is None for app in CLIENTS),
                "App secrets exist without matching seed. Refusing credential rotation.")
        require(not json.loads(k("get", "pvc", "-n", DATA, "-o", "json"))["items"], "PVCs without bootstrap seed")
        seed = {a: secrets.token_hex(28) for a in (*CLIENTS, "pg", "mq", "redis")}
        seed.update({a+"Salt": secrets.token_hex(16) for a in CLIENTS})
        seed["mqSalt"] = secrets.token_hex(4)
        create(secret("bootstrap-seed", seed))
    for ns, name, expected in material(seed):
        actual = read_secret(name, ns)
        if actual is None and deploy:
            create(secret(name, expected, ns))
        else:
            require(actual == expected, "Missing or unexpected Secret " + name)
    return seed


def manifests(name):
    tag, digest, port, uid, gid, mem_req, mem_limit, cpu = STORES[name]
    labels = {"app": name, **LABELS}
    sel = {"matchLabels": labels}
    systems = list(CLIENTS) if name != "redis" else ["delivery"]
    peer = {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": APPS}},
            "podSelector": {"matchExpressions": [{"key": "system", "operator": "In", "values": systems}]}}
    yield obj("NetworkPolicy", name, api="networking.k8s.io/v1",
              spec={"podSelector": sel, "policyTypes": ["Ingress"],
                    "ingress": [{"from": [peer], "ports": [{"port": port, "protocol": "TCP"}]}]})
    yield obj("Service", name, spec={"type": "ClusterIP", "selector": labels,
                                    "ports": [{"name": name, "port": port, "targetPort": port}]})
    path = {"postgres": "/var/lib/postgresql/data", "rabbitmq": "/var/lib/rabbitmq", "redis": "/data"}[name]
    mounts = [{"name":"data", "mountPath":path}, {"name":"bootstrap", "mountPath":"/bootstrap","readOnly":True}]
    volumes = [{"name":"bootstrap","secret":{"secretName": name+"-bootstrap", "defaultMode": 0o440}}]
    args = []
    env = {}
    if name == "postgres":
        mounts.append({"name":"bootstrap","mountPath":"/docker-entrypoint-initdb.d/bootstrap.sql",
                       "subPath":"bootstrap.sql","readOnly":True})
        env = {"POSTGRES_PASSWORD_FILE":"/bootstrap/admin", "PGDATA":path+"/pgdata",
               "POSTGRES_INITDB_ARGS":"--auth-host=scram-sha-256"}
        args = ["postgres","-c","shared_buffers=32MB","-c","work_mem=1MB","-c","maintenance_work_mem=16MB",
                "-c","max_connections=42","-c","max_wal_size=256MB","-c","min_wal_size=64MB",
                "-c","log_min_error_statement=panic"]
    if name == "rabbitmq":
        env = {"RABBITMQ_CONFIG_FILE":"/bootstrap/rabbitmq.conf",
               "RABBITMQ_SERVER_ADDITIONAL_ERL_ARGS":"+S 1:1 +A 4 +SDio 1 +SDcpu 1 +sbwt none",
               "ERL_FLAGS":"+S 1:1 +A 4"}
    if name == "redis":
        args = ["redis-server", "/bootstrap/redis.conf"]
        volumes.append({"name":"data","emptyDir":{"sizeLimit":"64Mi"}})
    container = {"name":name, "image":f"docker.io/library/{name}:{tag}@sha256:{digest}",
                 "imagePullPolicy":"IfNotPresent", "ports":[{"containerPort":port}], "volumeMounts":mounts,
                 "env":[{"name":a,"value":b} for a,b in env.items()],
                 "resources":{"requests":{"cpu":"40m","memory":f"{mem_req}Mi"},
                              "limits":{"cpu":f"{cpu}m","memory":f"{mem_limit}Mi"}},
                 "securityContext":{"allowPrivilegeEscalation":False,"capabilities":{"drop":["ALL"]}},
                 "readinessProbe":{"tcpSocket":{"port":port},"periodSeconds":3,"timeoutSeconds":2}}
    if args:
        container["args"] = args
    pod = {"automountServiceAccountToken":False, "enableServiceLinks":False,
           "securityContext":{"runAsNonRoot":True,"runAsUser":uid,"runAsGroup":gid,"fsGroup":gid,
                              "seccompProfile":{"type":"RuntimeDefault"}},
           "containers":[container], "volumes":volumes}
    spec = {"replicas":1, "serviceName":name,"selector":sel,"template":{"metadata":{"labels":labels},"spec":pod}}
    if name != "redis":
        spec["volumeClaimTemplates"] = [{"metadata":{"name":"data","labels":labels},
            "spec":{"accessModes":["ReadWriteOnce"],"storageClassName":"local-path",
                    "resources":{"requests":{"storage":"1Gi" if name == "postgres" else "512Mi"}}}}]
    yield obj("StatefulSet",name,api="apps/v1",spec=spec)


def deploy_stores():
    resources = [obj("NetworkPolicy","deny-default",api="networking.k8s.io/v1",
                     spec={"podSelector":{},"policyTypes":["Ingress","Egress"]})]
    resources.extend(r for name in STORES for r in manifests(name))
    for r in resources:
        existing = get(r["kind"], r["metadata"]["name"], DATA)
        if existing:
            owned(existing)
    k("apply", "--server-side", "--field-manager=guitar-infra","-f","-",
      data=yaml.safe_dump_all(resources),timeout=90)
    print("Applied three private stores, policies and persistent claims",flush=True)


def ready(seed):
    for name in STORES:
        k("rollout","status","-n",DATA,"statefulset/"+name,"--timeout=180s",timeout=200)
        print(name,"ready",flush=True)
    for name in ("postgres","rabbitmq"):
        pvc = get("pvc", "data-"+name+"-0", DATA)
        require(pvc and pvc["status"]["phase"]=="Bound",name+" persistence unavailable")
        owned(pvc)
    # Pass credentials via stdin, never command arguments or logs. A successful
    # login verifies the password before each batch of cross-database denials.
    probe = """
read -r PGPASSWORD
export PGPASSWORD PGCONNECT_TIMEOUT=3
role="$1"
shift
psql -XwAt -h 127.0.0.1 -U "$role" -d "$role" -c \
  "SELECT string_agg(datname,',' ORDER BY datname) FROM pg_database WHERE datallowconn AND has_database_privilege(current_user,datname,'CONNECT')"
for db do
    [ "$db" != "$role" ] || continue
    if msg=$(psql -XwAt -h 127.0.0.1 -U "$role" -d "$db" -c 'SELECT 1' 2>&1); then exit 1; fi
    case "$msg" in *"permission denied for database"*) ;; *) exit 1 ;; esac
done
"""
    for app in CLIENTS:
        result = k("exec","-i","-n",DATA,"postgres-0","--","sh","-ec",
                   probe,"probe",app,*CLIENTS,data=seed[app]+"\n")
        require(result == app, "Unexpected database access for "+app)
    print("Six successful service logins, 30 cross-database connection attempts denied",flush=True)
    users = k("exec","-n",DATA,"rabbitmq-0","--","rabbitmqctl","-q","list_users","--formatter=json")
    rows = json.loads(users)
    require(len(rows)==1 and rows[0]["user"]=="guitar" and not rows[0]["tags"], "Unexpected AMQP role")
    perms = json.loads(k("exec","-n",DATA,"rabbitmq-0","--","rabbitmqctl","-q",
                         "list_permissions","-p","guitar","--formatter=json"))
    require(perms == [{"user":"guitar","configure":ACL,"read":ACL,"write":ACL}], "Unexpected AMQP permissions")
    print("RabbitMQ sole user guitar has no administrative tags and scoped permissions",flush=True)
    anon = k("exec","-n",DATA,"redis-0","--","redis-cli","--raw","ping")
    require(anon.startswith("NOAUTH"),"Redis allowed anonymous access")
    result = k("exec","-i","-n",DATA,"redis-0","--","sh","-ec",
               "read -r REDISCLI_AUTH; export REDISCLI_AUTH; exec redis-cli --raw ping", data=seed["redis"]+"\n")
    require(result=="PONG","Redis authentication failed")
    print("Delivery-only Redis authenticated PONG. Total requests 200Mi, 120m. Limits 612Mi, 1250m.",flush=True)


def main():
    require(sys.argv[1:] in (["deploy"],["check"]), "Usage: python infra.py deploy|check")
    deploy = sys.argv[1]=="deploy"
    verify_lab()
    ns = get("namespace",DATA)
    if ns is None and deploy:
        ns = obj("Namespace",DATA,None)
        ns["metadata"]["labels"] = {**LABELS,"pod-security.kubernetes.io/enforce":"restricted"}
        create(ns)
    require(ns, "Missing data namespace")
    owned(ns)
    seed = prepare_secrets(deploy)
    if deploy:
        deploy_stores()
    ready(seed)


if __name__ == "__main__":
    main()
