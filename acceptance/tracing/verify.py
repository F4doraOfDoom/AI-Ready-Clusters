"""Check HTTP parentage, broker delivery and decision traces through the Grafana Viewer."""

import base64
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time
from uuid import UUID, uuid4

if __package__:
    from .native import ENVOY_NS, LABCTL, _require, _verify_lab
else:
    from native import ENVOY_NS, LABCTL, _require, _verify_lab


STORE = Path(__file__).with_name("store-lab.py")
SERVICES = ["guitar-" + x for x in ("catalog", "orders", "inventory", "fulfillment", "delivery", "payments")]
DECISIONS = '{resource.service.name="guitar-inventory" && name="inventory.reserve"}'
RESERVED = '{span.messaging.message.id="DEMO-1:reserved"}'


def decode_id(value: str, length: int) -> str:
    """Tempo JSON uses base64 for protobuf bytes, TraceQL results use hex."""
    if not value:
        return ""
    if re.fullmatch(f"[0-9a-fA-F]{{{length}}}", value):
        return value.lower()
    decoded = base64.b64decode(value, validate=True).hex()
    _require(len(decoded) == length, "invalid identifier length")
    return decoded


def attributes(obj: dict) -> dict:
    return {a["key"]: next(iter(a["value"].values())) for a in obj.get("attributes", [])}


def spans(doc: dict) -> list[dict]:
    results = []
    for batch in doc.get("batches", doc.get("resourceSpans", [])):
        resource = attributes(batch["resource"])
        _require(set(resource) == {"service.name"}, "unexpected resource fields")
        for scope in batch.get("scopeSpans", batch.get("instrumentationLibrarySpans", [])):
            for span in scope["spans"]:
                attrs = attributes(span)
                _require(not span.get("events") and not span.get("links")
                         and not span.get("status", {}).get("message") and not span.get("traceState")
                         and set(attrs) <= {"inventory.outcome", "messaging.message.id", "messaging.system",
                                           "messaging.conversation_id", "correlation_id",
                                           "http.response.status_code", "db.system.name"},
                         "unexpected telemetry content")
                results.append(dict(service=resource["service.name"], name=span["name"], attrs=attrs,
                                    kind=span.get("kind"), trace=decode_id(span["traceId"], 32),
                                    id=decode_id(span["spanId"], 16),
                                    parent=decode_id(span.get("parentSpanId", ""), 16)))
    return results


def batch(queries):
    # The in-cluster probe authenticates with its mounted viewer secret. No
    # password, cookies, trace documents or application responses in evidence.
    return json.loads(subprocess.check_output([sys.executable, STORE, "batch"],
                                              input=json.dumps(queries).encode(), timeout=240))


def check_interleaved(lab):
    ids = [(secrets.token_hex(16), secrets.token_hex(8), str(uuid4())) for _ in range(2)]
    # No second auto-instrumentor in the short-lived HTTP sender. This tests
    # only the Inventory boundary. The authenticated MCP workflow ran separately.
    script = """
import concurrent.futures, http.client, sys, json, threading
barrier = threading.Barrier(2)
def read(row):
    trace, parent, cid = row
    conn = http.client.HTTPConnection('127.0.0.1', 8000, timeout=10)
    barrier.wait(5)
    conn.request('GET', '/items', headers={'traceparent': '00-'+trace+'-'+parent+'-01',
                                          'X-Correlation-ID': cid})
    response = conn.getresponse()
    assert response.status == 200 and response.getheader('X-Correlation-ID') == cid
    response.read()
    conn.close()
with concurrent.futures.ThreadPoolExecutor(2) as pool:
    list(pool.map(read, json.loads(sys.argv[1])))
"""
    lab("exec", "deploy/guitar-inventory", "-c", "app", "--", "python", "-BS", "-c", script, json.dumps(ids))
    time.sleep(8)
    for (tid, pid, cid), doc in zip(ids, batch([t for t, _, _ in ids]), strict=True):
        servers = [s for s in spans(doc) if s["kind"] in (2, "SPAN_KIND_SERVER")]
        _require(len(servers) == 1 and servers[0]["service"] == "guitar-inventory"
                 and servers[0]["trace"] == tid and servers[0]["parent"] == pid
                 and servers[0]["attrs"].get("correlation_id") == cid, "duplicate or mismatched HTTP spans")
    print("PASS concurrent W3C requests have different trace IDs, exact parents and correlation IDs")


def verify_delivery(docs: list[dict]):
    """Join across the outbox *by correlation*, never by an invented parent."""
    decisions, delivered = {}, {}
    for doc in docs:
        group = spans(doc)
        for s in group:
            if s["service"] != "guitar-inventory":
                continue
            attrs = s["attrs"]
            if s["name"] == "inventory.reserve" and attrs.get("inventory.outcome") in {"reserved", "replay"}:
                parent, = [p for p in group if p["id"] == s["parent"] and p["trace"] == s["trace"]
                           and p["service"] == s["service"] and p["kind"] in (2, "SPAN_KIND_SERVER")]
                cid = UUID(parent["attrs"]["correlation_id"])
                _require(cid not in decisions, "duplicate business span")
                decisions[cid] = (attrs["inventory.outcome"], s["trace"])
        # Pika 0.66b3 wraps both BlockingChannel and its delegated Channel.
        # Count physical delivery chains, not nested send spans. The consumer
        # must reference the *inner* publisher, the one that set the carrier.
        sends = [s for s in group if s["service"] == "guitar-inventory"
                 and s["name"] == "rabbitmq.publish" and s["kind"] in (4, "SPAN_KIND_PRODUCER")
                 and s["attrs"].get("messaging.message.id") == "DEMO-1:reserved"]
        if not sends:
            continue
        root, = [s for s in sends if not s["parent"]]
        cid = UUID(root["attrs"]["messaging.conversation_id"])
        _require(1 <= len(sends) <= 2 and all(
            s["trace"] == root["trace"] and UUID(s["attrs"]["messaging.conversation_id"]) == cid
            and s["parent"] in ("", root["id"]) for s in sends
        ), "unexpected producer ancestry")
        inner = next((s for s in sends if s["parent"] == root["id"]), root)
        if any(c["name"] == "rabbitmq.receive" and c["service"] == "guitar-fulfillment"
               and c["parent"] == inner["id"] and c["trace"] == root["trace"]
               and c["kind"] in (5, "SPAN_KIND_CONSUMER")
               and c["attrs"].get("messaging.message.id") == "DEMO-1:reserved"
               and c["attrs"].get("messaging.conversation_id") == str(cid) for c in group):
            delivered[cid] = root["trace"]
    _require(sorted(d[0] for d in decisions.values()) == ["replay", "reserved"], "expected reservation and replay")
    _require(set(decisions) == set(delivered) and len(set(delivered.values())) == 2,
             "Pika did not preserve two distinct producer/consumer chains")
    for cid, (outcome, tid) in decisions.items():
        _require(tid != delivered[cid], "outbox unexpectedly continued request context")
        print(f"PASS {outcome} HTTP {tid} -> distinct RabbitMQ trace {delivered[cid]} matched by correlation")


def main():
    _verify_lab()
    _require(0 < int(os.environ.get("ARC_SHOP_START", "0")) <= int(time.time()),
             "missing shop activation timestamp")
    def lab(*args):
        return subprocess.check_output([LABCTL, "kubectl", "-n", ENVOY_NS, *args], timeout=60)

    endpoints = json.loads(lab("get", "ciliumendpoints.cilium.io", "-o", "json"))["items"]
    for service in SERVICES:
        matches = [e for e in endpoints if e["metadata"]["name"].startswith(service + "-")]
        _require(len(matches) == 1 and matches[0]["status"]["state"] == "ready", "missing Cilium endpoint " + service)
    check_interleaved(lab)
    services = SERVICES + ["guitar-identity", "envoy", "vmcp"]
    queries = ['{resource.service.name="' + name + '" && kind=server}' for name in SERVICES]
    queries += ['{resource.service.name="' + name + '"}' for name in services[len(SERVICES):]]
    for delay in (3, 8, 15, 25, 30):
        time.sleep(delay)
        result = batch([*queries, DECISIONS, RESERVED])
        missing = [s for s, r in zip(services, result[:-2], strict=True) if not r.get("traces")]
        if missing or any(len(r.get("traces", [])) < 2 for r in result[-2:]):
            continue
        requested = {item["traceID"].zfill(32) for r in result[-2:] for item in r["traces"]}
        docs = batch(sorted(requested))
        observed = [span for doc in docs for span in spans(doc)]
        outcomes = {s["attrs"].get("inventory.outcome") for s in observed}
        received = {s["trace"] for s in observed if s["name"] == "rabbitmq.receive"
                    and s["service"] == "guitar-fulfillment"}
        if {"reserved", "replay"} <= outcomes and len(received) >= 2:
            verify_delivery(docs)
            print("PASS six FastAPI services, native Keycloak, Envoy and vMCP observed in Tempo")
            return
    _require(False, "missing spans for " + (", ".join(missing) or "reservations or deliveries"))


if __name__ == "__main__":
    main()
