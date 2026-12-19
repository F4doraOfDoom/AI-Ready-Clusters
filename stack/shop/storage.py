"""One PostgreSQL database per service. Each mutation locks its document
and records resulting events in the same transaction. HTTP success means
committed locally, even if other services have not consumed the event yet.
"""

import os
import threading
from contextlib import contextmanager
from uuid import uuid4

import psycopg
from fastapi import HTTPException
from psycopg.types.json import Jsonb

from workflow import ORDER, SKU, Service, State, catalog

slots = threading.BoundedSemaphore(3)


def connect() -> psycopg.Connection:
    return psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=4, autocommit=True)


@contextmanager
def database():
    if not slots.acquire(timeout=3):
        raise HTTPException(503, "Busy")
    try:
        with connect() as db:
            yield db
    finally:
        slots.release()


def enqueue(db: psycopg.Connection, topic: str | None, cid: str, state: State) -> None:
    if not topic:
        return
    # Keep the same message ID even on a manual redelivery of the reservation.
    eid = ORDER + ":reserved" if topic == "stock.reserved" else str(uuid4())
    body = {"order_id": ORDER, "sku": SKU}
    if topic in {"catalog.listed", "order.created", "stock.reserved"}:
        body["price_cents"] = state["price_cents"]
    db.execute(
        "INSERT INTO outbox(eid,topic,cid,body) VALUES(%s,%s,%s,%s)", (eid, topic, cid, Jsonb(body))
    )


def prepare(db: psycopg.Connection, service: Service) -> None:
    with db.transaction():
        db.execute("""CREATE TABLE IF NOT EXISTS aggregate_state(
                   order_id text PRIMARY KEY, data jsonb NOT NULL, revision bigint DEFAULT 1)""")
        db.execute("""CREATE TABLE IF NOT EXISTS outbox(
                   seq bigserial PRIMARY KEY, eid text NOT NULL, topic text NOT NULL,
                   cid text NOT NULL, body jsonb NOT NULL, sent boolean DEFAULT false)""")
        db.execute("""CREATE TABLE IF NOT EXISTS inbox(
                   eid text PRIMARY KEY, topic text NOT NULL, cid text NOT NULL)""")
        state = service.initial()
        created = db.execute(
            """INSERT INTO aggregate_state(order_id,data) VALUES (%s,%s)
                              ON CONFLICT DO NOTHING RETURNING order_id""",
            (ORDER, Jsonb(state)),
        ).fetchone()
        # Restarts must not overwrite edits or republish the seed price.
        if created and service is catalog:
            item = next(p for p in state["items"] if p["sku"] == SKU)
            enqueue(db, "catalog.listed", str(uuid4()), item)


def load_for_update(db: psycopg.Connection) -> State:
    return db.execute(
        "SELECT data FROM aggregate_state WHERE order_id=%s FOR UPDATE", (ORDER,)
    ).fetchone()[0]


def save(db: psycopg.Connection, state: State) -> None:
    db.execute(
        "UPDATE aggregate_state SET data=%s,revision=revision+1 WHERE order_id=%s",
        (Jsonb(state), ORDER),
    )


def snapshot(db: psycopg.Connection) -> State:
    return db.execute("SELECT data FROM aggregate_state WHERE order_id=%s", (ORDER,)).fetchone()[0]


def consume(
    db: psycopg.Connection, service: Service, eid: str, topic: str, cid: str, body: State
) -> bool:
    """Rollback must remove the inbox ID too, so a failed projection can retry."""
    if service.project is None:
        raise ValueError("No subscription")
    with db.transaction():
        first = db.execute(
            """INSERT INTO inbox(eid,topic,cid) VALUES (%s,%s,%s)
                            ON CONFLICT DO NOTHING RETURNING eid""",
            (eid, topic, cid),
        ).fetchone()
        if first:
            state = load_for_update(db)
            outgoing = service.project(state, topic, body)
            save(db, state)
            enqueue(db, outgoing, cid, state)
        elif service.name == "fulfillment" and topic == "stock.reserved":
            state = load_for_update(db)
            state["duplicate_count"] += 1
            save(db, state)
    return bool(first)
