"""Loopback HTTP probe for the real Inventory app. No cluster, broker or real identity.

Use Python 3.12 and the app packages from shop/library.py. Check with
opentelemetry-sdk 1.45.3 and opentelemetry-instrumentation-fastapi 0.66b3.
The optional --endpoint also needs opentelemetry-exporter-otlp-proto-http 1.45.3.
The storage adapter translates the fixture's PostgreSQL statements to an in-memory
SQLite database. Only the FastAPI instrumentor and Inventory itself create spans.
"""

import argparse
import asyncio
import json
import os
import socket
import sqlite3
import subprocess
import sys
import threading
import unittest
from contextlib import contextmanager, nullcontext
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from uuid import uuid4

DESTINATION = "http://127.0.0.1:24918/v1/traces"
PACKAGES = ("fastapi", "uvicorn", "httpx", "pika", "redis", "psycopg",
            "opentelemetry-sdk", "opentelemetry-instrumentation-fastapi")


def missing_packages(packages):
    missing = []
    for package in packages:
        try:
            version(package)
        except PackageNotFoundError:
            missing.append(package)
    return missing


class InventoryHTTP(unittest.TestCase):
    def test_http_context(self):
        missing = missing_packages(PACKAGES)
        if missing:
            self.skipTest("Optional HTTP probe needs " + ", ".join(missing))
        # Keep the global OTel provider, instrumentation and app imports out of discovery.
        subprocess.run([sys.executable, "-B", __file__], check=True, timeout=30)


class InventoryDB:
    """Serialize writes in place of FOR UPDATE. Keep the original outbox insert."""

    def __init__(self):
        sqlite3.register_converter("JSONB", json.loads)
        self.db = sqlite3.connect(":memory:", check_same_thread=False, detect_types=sqlite3.PARSE_DECLTYPES)
        self.lock = threading.Lock()
        self.pair = None

    @contextmanager
    def transaction(self):
        # Rendezvous before taking the lock to guarantee overlapping request contexts.
        if self.pair is not None:
            self.pair.wait(timeout=4)
        with self.lock, self.db:
            self.db.execute("BEGIN")
            yield

    def execute(self, statement, args=()):
        from psycopg.types.json import Jsonb

        sql = statement.replace("bigserial", "INTEGER").replace(" FOR UPDATE", "").replace("%s", "?")
        params = tuple(json.dumps(a.obj) if isinstance(a, Jsonb) else a for a in args)
        return self.db.execute(sql, params)


async def exercise(client, db, storage, *, root_http=False):
    import workflow

    requests = {}
    remaining = workflow.inventory.initial()["stock"][workflow.SKU] - 1

    async def reserve(expected):
        cid = str(uuid4())
        headers = {"x-correlation-id": cid}
        tid = pid = None
        if not root_http:
            tid, pid = uuid4().hex, uuid4().hex[:16]
            headers["traceparent"] = f"00-{tid}-{pid}-01"
        if expected != 403:
            # Simulates the trusted upstream marker, not authentication.
            headers["x-verified-user"] = "fixture"
        response = await client.post("/reserve", headers=headers)
        assert response.status_code == expected and response.headers["x-correlation-id"] == cid
        if expected == 200:
            assert response.json() == {"order_id": workflow.ORDER, "sku": workflow.SKU,
                                       "status": "reserved", "stock": remaining}
        requests[cid] = (tid, pid, expected)
        return cid

    conflict = await reserve(409)
    with db.transaction():
        state = storage.load_for_update(db)
        assert state == workflow.inventory.initial()
        item = next(i for i in workflow.catalog.initial()["items"] if i["sku"] == workflow.SKU)
        workflow.update_inventory(state, "order.created", item)
        storage.save(db, state)
    db.pair = threading.Barrier(2)
    one, denied, two = await asyncio.gather(reserve(200), reserve(403), reserve(200))
    db.pair = None
    assert storage.snapshot(db)["stock"][workflow.SKU] == remaining
    rows = db.db.execute("SELECT eid,topic,cid FROM outbox ORDER BY seq").fetchall()
    assert len(rows) == 2 and {r[2] for r in rows} == {one, two}
    assert rows[0][0] == rows[1][0] and all(row[1] == "stock.reserved" for row in rows)
    return requests, {conflict: "conflict", denied: "denied", rows[0][2]: "reserved", rows[1][2]: "replay"}


async def probe(db, provider, *, root_http=False):
    import httpx
    import uvicorn
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

    FastAPIInstrumentor().instrument(
        tracer_provider=provider, exclude_spans=["receive", "send"],
        http_capture_headers_server_request=["x-correlation-id"],
    )
    import services

    services.storage.prepare(db, services.inventory)
    services.storage.connect = lambda: nullcontext(db)
    # Skip the real worker lifespan. No AMQP connection or message simulation.
    services.app.state.ready = threading.Event()
    services.app.state.ready.set()
    config = uvicorn.Config(services.app, host="127.0.0.1", lifespan="off", ws="none",
                            proxy_headers=False, access_log=False, log_level="error")
    server = uvicorn.Server(config)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        running = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            async with asyncio.timeout(5):
                while not server.started:
                    if running.done():
                        raise RuntimeError("Uvicorn startup failed")
                    await asyncio.sleep(0.01)
            async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", trust_env=False,
                                         timeout=7) as client:
                return await exercise(client, db, services.storage, root_http=root_http)
        finally:
            server.should_exit = True
            await running


def verify(spans, requests, outcomes):
    from opentelemetry import trace

    assert len(spans) == 7
    trace_ids = {}
    for cid, outcome in outcomes.items():
        tid, pid, status = requests[cid]
        server, = [s for s in spans if s.kind == trace.SpanKind.SERVER
                   and list(s.attributes["http.request.header.x_correlation_id"]) == [cid]]
        assert server.name == "POST /reserve"
        if pid is None:
            assert server.parent is None
        else:
            assert server.context.trace_id == int(tid, 16)
            assert server.parent.is_remote and server.parent.span_id == int(pid, 16)
        assert server.attributes["http.status_code"] == status
        group = [s for s in spans if s.context.trace_id == server.context.trace_id]
        trace_ids[cid] = f"{server.context.trace_id:032x}"
        if status == 403:
            assert len(group) == 1
        else:
            child, = [s for s in group if s.name == "inventory.reserve"]
            assert child.parent == server.context and dict(child.attributes) == {"inventory.outcome": outcome}
            assert not child.events
        print(f"PASS {outcome} HTTP {status} trace={trace_ids[cid]}")
    assert len(set(trace_ids.values())) == 4
    return trace_ids


def export(spans):
    import httpx
    from opentelemetry.exporter.otlp.proto.common.trace_encoder import encode_spans
    from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceResponse

    # Send only the validated spans. Never follow redirects or use environment proxies.
    response = httpx.post(
        DESTINATION,
        content=encode_spans(spans).SerializeToString(),
        headers={"Content-Type": "application/x-protobuf"},
        follow_redirects=False, trust_env=False, timeout=5,
    )
    assert response.status_code == 200
    result = ExportTraceServiceResponse.FromString(response.content)
    assert result.partial_success.rejected_spans == 0
    print(f"PASS loopback OTLP HTTP accepted {len(spans)} spans")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", choices=[DESTINATION])
    parser.add_argument("--root-http", action="store_true", help="Omit traceparent and verify HTTP roots")
    args = parser.parse_args()
    if not __debug__:
        parser.error("Run without Python optimization")
    packages = PACKAGES
    if args.endpoint:
        packages += ("opentelemetry-exporter-otlp-proto-http",)
    missing = missing_packages(packages)
    if missing:
        message = "Optional HTTP probe needs " + ", ".join(missing)
        if args.endpoint:
            parser.error(message)
        print("SKIP", message)
        return

    # Disallow ambient collectors, header capture and infrastructure credentials.
    for key in list(os.environ):
        if key.startswith("OTEL_") or key in {"DATABASE_URL", "AMQP_URL", "REDIS_URL"}:
            del os.environ[key]
    os.environ.update(SYSTEM="inventory", OTEL_PROPAGATORS="tracecontext")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "shop"))
    from opentelemetry import trace
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    provider = TracerProvider(resource=Resource({"service.name": "guitar-inventory"}), shutdown_on_exit=False)
    trace.set_tracer_provider(provider)
    memory = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(memory))
    db = InventoryDB()
    try:
        requests, outcomes = asyncio.run(probe(db, provider, root_http=args.root_http))
        spans = memory.get_finished_spans()
        verify(spans, requests, outcomes)
        print("PASS loopback HTTP + SQLite, 4 server spans, 3 Inventory children, no broker")
        if args.endpoint:
            export(spans)
    finally:
        db.db.close()
        provider.shutdown()


if __name__ == "__main__":
    main()
