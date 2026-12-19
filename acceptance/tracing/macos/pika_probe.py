"""Publish the actual HTTP probe's SQLite outbox, then consume it as Fulfillment."""

import asyncio
from contextlib import contextmanager, ExitStack
from functools import partial
from pathlib import Path
import sys
import time

import pika
from opentelemetry import trace
from opentelemetry.instrumentation.pika import PikaInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

ACCEPTANCE = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ACCEPTANCE), str(ACCEPTANCE / "shop")]
from tracing import test_http


@contextmanager
def channel(provider, port, password):
    # New auto-instrumented connection per service. No manual spans or injections.
    parameters = pika.ConnectionParameters(
        host="127.0.0.1", port=port, virtual_host="guitar",
        credentials=pika.PlainCredentials("guitar", password),
        socket_timeout=4, stack_timeout=8, blocked_connection_timeout=6, heartbeat=12,
    )
    agent = PikaInstrumentor()
    agent.instrument(tracer_provider=provider)
    try:
        with pika.BlockingConnection(parameters) as connection:
            yield connection, connection.channel()
    finally:
        agent.uninstrument()


def verify_delivery(spans, rows, trace_ids):
    http_ids = {int(tid, 16) for tid in trace_ids.values()}
    deliveries = set()
    for eid, cid in rows:
        group = [s for s in spans if s.attributes.get("messaging.conversation_id") == cid]
        assert group and all(s.attributes["messaging.message.id"] == eid for s in group)
        assert all(s.attributes["messaging.system"] == "rabbitmq" for s in group)
        assert all(s.attributes["messaging.destination"] == "guitar.events" for s in group)
        producers = [s for s in group if s.kind == trace.SpanKind.PRODUCER]
        consumer, = [s for s in group if s.kind == trace.SpanKind.CONSUMER]
        assert consumer.parent.is_remote and consumer.resource.attributes["service.name"] == "guitar-fulfillment"
        trace_id = consumer.context.trace_id
        assert trace_id not in http_ids | deliveries
        deliveries.add(trace_id)
        # Pika's BlockingChannel delegates to the underlying Channel. An agent
        # may wrap both. Count observed spans separately from physical messages.
        assert producers and all(s.context.trace_id == trace_id for s in producers)
        assert all(s.resource.attributes["service.name"] == "guitar-inventory" for s in producers)
        assert sum(s.parent is None for s in producers) == 1
        assert any(s.context.span_id == consumer.parent.span_id for s in producers)
        assert all(not s.events and not s.links for s in group)
        print(f"PASS cid={cid} HTTP={trace_ids[cid]} AMQP={trace_id:032x} "
              f"producer_spans={len(producers)} consumer_spans=1 remote_parent=yes", flush=True)
    assert len(deliveries) == 2


def run(port, password, root_http):
    with ExitStack() as cleanup:
        def provider(name):
            result = TracerProvider(resource=Resource({"service.name": name}), shutdown_on_exit=False)
            cleanup.callback(result.shutdown)
            memory = InMemorySpanExporter()
            result.add_span_processor(SimpleSpanProcessor(memory))
            return result, memory

        inventory, publishes = provider("guitar-inventory")
        fulfillment, consumes = provider("guitar-fulfillment")
        trace.set_tracer_provider(inventory)
        source, target = test_http.InventoryDB(), test_http.InventoryDB()
        cleanup.callback(source.db.close)
        cleanup.callback(target.db.close)
        requests, outcomes = asyncio.run(test_http.probe(source, inventory, root_http=root_http))
        http = publishes.get_finished_spans()
        trace_ids = test_http.verify(http, requests, outcomes)
        import events
        import storage
        import workflow

        rows = source.db.execute("SELECT eid,cid FROM outbox WHERE NOT sent ORDER BY seq").fetchall()
        assert [outcomes[cid] for _, cid in rows] == ["reserved", "replay"]
        assert rows[0][0] == rows[1][0]
        storage.prepare(target, workflow.fulfillment)
        queue = "guitar.fulfillment"
        with channel(inventory, port, password) as (_, publisher):
            events.bind(publisher)
            assert publisher.queue_declare(queue=queue, passive=True).method.message_count == 0
            for _ in rows:
                events.publish(workflow.inventory, source, publisher)
            assert publisher.queue_declare(queue=queue, passive=True).method.message_count == 2
            assert source.db.execute("SELECT COUNT(*) FROM outbox WHERE sent").fetchone() == (2,)

        with channel(fulfillment, port, password) as (connection, consumer):
            events.bind(consumer)
            consumer.basic_qos(prefetch_count=1)
            consumer.basic_consume(queue, partial(events.receive, workflow.fulfillment, target))
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                connection.process_data_events(time_limit=0.2)
                if storage.snapshot(target)["duplicate_count"]:
                    break
        state = storage.snapshot(target)
        assert state["task_count"] == 1 and state["duplicate_count"] == 1
        assert target.db.execute("SELECT eid,cid FROM inbox").fetchall() == rows[:1]
        spans = publishes.get_finished_spans() + consumes.get_finished_spans()
        verify_delivery(spans[len(http):], rows, trace_ids)
        print("PASS real RabbitMQ: two deliveries, one pick, one duplicate. SQLite only.", flush=True)
        return spans
