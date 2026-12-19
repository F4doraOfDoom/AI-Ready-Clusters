"""Build an isolated, credential-free release of the reviewed Guitar Co fixture.

Run from a trusted checkout. This renderer writes manifests to stdout only.
Use a dedicated Envoy Gateway installation with no other routes or workloads.
"""

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

import yaml

SHOP = Path(__file__).resolve().parents[2] / "stack" / "shop"
sys.path.insert(0, str(SHOP))

NAMESPACE = "envoy-gateway-system"
NAME = "shop-origin"
LABELS = {"app": NAME}
IMAGE = "docker.io/library/nginx@sha256:83cc137be6094da4a311e2882a048eb15d463ff06250f4c05dd611d27468bdce"
GATEWAY = "gateway.networking.k8s.io/v1"
PRINCIPAL = {"gateway.envoyproxy.io/owning-gateway-name": NAME}


def bundle():
    """Publish the original fixture only, never ambient data or future employee edits."""
    from workflow import catalog, inventory

    web = SHOP / "web"
    products = catalog.initial()["items"]
    stock = inventory.initial()["stock"]
    if [p["sku"] for p in products] != list(stock):
        raise ValueError("Unexpected product set")
    fields = {"sku", "name", "category", "price_cents", "color", "specs"}
    if any(set(product) != fields for product in products):
        raise ValueError("Review the public catalog fields before releasing")
    items = [dict(p, stock=stock[p["sku"]]) for p in products]
    html = (
        (web / "index.html")
        .read_text()
        .replace('<a class="staff" href="/employee">Employee sign-in</a>', "")
        .replace("<span>Guitar Co.</span>", "<span>Guitar Co.</span> <small>Demo collection · USD</small>")
    )
    js = (web / "shop.js").read_text().replace("link.pathname === '/employee' || ", "")
    files = {
        "index.html": html,
        "guitars.json": json.dumps(items),
        "shop.js": js,
        "shop.css": (web / "shop.css").read_text(),
    }
    paths = {
        "/": "index.html",
        "/api/guitars": "guitars.json",
        "/assets/shop.css": "shop.css",
        "/assets/shop.js": "shop.js",
    }
    for sku in stock:
        asset = sku + ".svg"
        files[asset] = (web / asset).read_text()
        paths["/guitars/" + sku] = "index.html"
        paths["/assets/" + asset] = asset
    if any("/employee" in s or "/mcp" in s or "127.0.0.1" in s for s in files.values()):
        raise ValueError("Non-public asset reference")
    return files, paths


def nginx(host, paths):
    locations = []
    for path, file in paths.items():
        # Reject aliases after normalization. No filesystem path comes from the caller.
        locations.append(
            f'location = {path} {{ if ($request_uri != "{path}") {{ return 404; }} root /site; try_files /{file} =404; }}'
        )
    return """
pid /tmp/nginx.pid;
error_log /dev/null crit;
worker_processes 1;
events { worker_connections 128; }
http {
    access_log off;
    include /etc/nginx/mime.types;
    server_tokens off;
    client_body_temp_path /tmp/client;
    proxy_temp_path /tmp/proxy;
    fastcgi_temp_path /tmp/fastcgi;
    uwsgi_temp_path /tmp/uwsgi;
    scgi_temp_path /tmp/scgi;
    server {
        listen 8080;
        if ($http_host != "HOSTNAME") { return 404; }
        if ($request_method != GET) { return 405; }
        if ($http_transfer_encoding != "") { return 400; }
        if ($content_length !~ "^0?$") { return 400; }
        if ($http_x_http_method_override != "") { return 400; }
        add_header Content-Security-Policy "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'; object-src 'none'" always;
        add_header X-Content-Type-Options nosniff always;
        add_header Referrer-Policy no-referrer always;
        add_header Cache-Control no-store always;
        location / { return 404; }
        LOCATIONS
    }
}
""".replace("HOSTNAME", host).replace("LOCATIONS", "\n        ".join(locations))


def manifests(host):
    if len(host) > 253 or not re.fullmatch(
        r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", host
    ):
        raise ValueError("Expected a lowercase DNS hostname")

    def resource(kind, version="v1", name=NAME, **fields):
        return dict(
            apiVersion=version, kind=kind, metadata={"name": name, "namespace": NAMESPACE}, **fields
        )

    files, paths = bundle()
    files["nginx.conf"] = nginx(host, paths)
    digest = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
    bundle_name = f"{NAME}-{digest[:12]}"
    yield resource("ConfigMap", name=bundle_name, data=files, immutable=True)
    yield resource(
        "NetworkPolicy",
        "networking.k8s.io/v1",
        spec={
            "podSelector": {"matchLabels": LABELS},
            "policyTypes": ["Ingress", "Egress"],
            "egress": [],
            "ingress": [
                {"from": [{"podSelector": {"matchLabels": PRINCIPAL}}], "ports": [{"port": 8080}]}
            ],
        },
    )
    container = dict(
        name="static",
        image=IMAGE,
        command=["nginx", "-g", "daemon off;", "-c", "/site/nginx.conf"],
        securityContext=dict(
            runAsNonRoot=True,
            runAsUser=101,
            allowPrivilegeEscalation=False,
            readOnlyRootFilesystem=True,
            capabilities={"drop": ["ALL"]},
            seccompProfile={"type": "RuntimeDefault"},
        ),
        volumeMounts=[
            dict(name="site", mountPath="/site", readOnly=True),
            dict(name="tmp", mountPath="/tmp"),
        ],
        readinessProbe=dict(tcpSocket=dict(port=8080), periodSeconds=3),
        resources=dict(
            requests={"memory": "12Mi", "cpu": "10m"}, limits={"memory": "64Mi", "cpu": "300m"}
        ),
    )
    pod = dict(
        automountServiceAccountToken=False,
        enableServiceLinks=False,
        containers=[container],
        volumes=[
            dict(name="site", configMap=dict(name=bundle_name)),
            dict(name="tmp", emptyDir=dict(sizeLimit="8Mi")),
        ],
    )
    yield resource(
        "Deployment",
        "apps/v1",
        spec=dict(
            selector={"matchLabels": LABELS}, template=dict(metadata=dict(labels=LABELS), spec=pod)
        ),
    )
    yield resource("Service", spec=dict(type="ClusterIP", selector=LABELS, ports=[dict(port=8080)]))
    yield resource(
        "Gateway",
        GATEWAY,
        spec=dict(
            gatewayClassName="eg-private",
            listeners=[
                dict(
                    name="shop",
                    hostname=host,
                    port=8443,
                    protocol="HTTPS",
                    tls=dict(mode="Terminate", certificateRefs=[dict(name=NAME)]),
                    allowedRoutes={"namespaces": {"from": "Same"}},
                )
            ],
        ),
    )
    matches = [{"method": "GET", "path": {"type": "Exact", "value": p}} for p in paths]
    yield resource(
        "HTTPRoute",
        GATEWAY,
        spec=dict(
            parentRefs=[dict(name=NAME, sectionName="shop")],
            hostnames=[host],
            rules=[dict(matches=matches, backendRefs=[dict(name=NAME, port=8080)])],
        ),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("hostname")
    yaml.safe_dump_all(manifests(parser.parse_args().hostname), sys.stdout, sort_keys=False)
