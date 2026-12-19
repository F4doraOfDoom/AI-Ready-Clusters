"""One worker owns the blocking PostgreSQL and RabbitMQ connections."""

import json
import logging
import os
import threading
from functools import partial

import pika

from storage import connect, consume, prepare
from workflow import ORDER, SERVICES, SKU, Service

EXCHANGE = "guitar.events"
# Pika's diagnostic logs may include connection details. Emit only our own
# event IDs, safe request IDs and exception classes, never inputs or headers.
for logger in ("pika", "psycopg", "uvicorn.access"):
    logging.getLogger(logger).setLevel(logging.CRITICAL + 1)


def trace(service: Service, action: str, cid=None, **fields):
    print(
        json.dumps({"service": service.name, "action": action, "correlation_id": cid, **fields}),
        flush=True,
    )


def publish(service: Service, db, channel) -> None:
    """A crash after broker confirmation but before commit can redeliver an ID."""
    with db.transaction():
        row = db.execute("""SELECT seq,eid,topic,cid,body FROM outbox
                          WHERE NOT sent ORDER BY seq LIMIT 1 FOR UPDATE""").fetchone()
        if not row:
            return
        seq, eid, topic, cid, body = row
        props = pika.BasicProperties(
            message_id=eid, correlation_id=cid, delivery_mode=2, content_type="application/json"
        )
        channel.basic_publish(EXCHANGE, topic, json.dumps(body).encode(), props, mandatory=True)
        db.execute("UPDATE outbox SET sent=true WHERE seq=%s", (seq,))
    trace(service, "published", cid, event=topic, event_id=eid)


def receive(service: Service, db, channel, method, props, payload) -> None:
    topic, eid, cid = method.routing_key, props.message_id, props.correlation_id
    body = json.loads(payload)
    if body["order_id"] != ORDER or body["sku"] != SKU:
        channel.basic_reject(method.delivery_tag, requeue=False)
        return
    # ACK only after commit. A disconnected consumer leaves work for redelivery.
    first = consume(db, service, eid, topic, cid, body)
    channel.basic_ack(method.delivery_tag)
    trace(service, "consumed" if first else "duplicate", cid, event=topic, event_id=eid)


def bind(channel) -> None:
    """Pre-bind all queues so a publisher can start before any consumer."""
    channel.exchange_declare(exchange=EXCHANGE, exchange_type="topic", durable=True)
    for service in SERVICES.values():
        if not service.subscriptions:
            continue
        queue = "guitar." + service.name
        channel.queue_declare(queue=queue, durable=True)
        for topic in service.subscriptions:
            channel.queue_bind(queue, EXCHANGE, routing_key=topic)
    channel.confirm_delivery()


def run_worker(service: Service, ready: threading.Event, stop: threading.Event) -> None:
    params = pika.URLParameters(os.environ["AMQP_URL"])
    params.heartbeat, params.blocked_connection_timeout = 30, 8
    while not stop.is_set():
        try:
            with connect() as db, pika.BlockingConnection(params) as connection:
                channel = connection.channel()
                bind(channel)
                prepare(db, service)
                if service.subscriptions:
                    channel.basic_qos(prefetch_count=1)
                    channel.basic_consume("guitar." + service.name, partial(receive, service, db))
                while not stop.is_set():
                    publish(service, db, channel)
                    ready.set()
                    connection.process_data_events(time_limit=0.2)
        except Exception as exc:
            ready.clear()
            trace(service, "worker_retry", error=type(exc).__name__)
            stop.wait(2)
