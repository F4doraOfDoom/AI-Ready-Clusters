"""Six separate deployments. Each process opens only its own database.

This fixture supports one order and one reservation. PostgreSQL holds each
service's state, transactional outbox and inbox. RabbitMQ publishes at least
once. Repeating /reserve deliberately repeats the original event ID.
"""
import json
import logging
import os
import threading
import uuid
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path

import pika
import psycopg
from psycopg.types.json import Jsonb
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

SYSTEM = os.environ["SYSTEM"]
ORDER, SKU = "DEMO-1", "GC-01"
EXCHANGE = "guitar.events"
BINDINGS = {
    "orders": ("catalog.listed", "stock.*", "payment.*", "delivery.dispatched"),
    "inventory": ("order.created", "payment.*"),
    "payments": ("stock.*",),
    "fulfillment": ("stock.*", "payment.*"),
    "delivery": ("stock.*", "payment.*", "pick.ready"),
}
WRITES = {
    "orders": ("create",),
    "inventory": ("reserve", "release"),
    "payments": ("authorize", "capture", "void", "refund"),
    "delivery": ("dispatch",),
}
if SYSTEM not in {"catalog", *BINDINGS}:
    raise ValueError("Invalid shop system")
cache = None
if SYSTEM == "delivery":
    import redis

    cache = redis.Redis.from_url(os.environ["REDIS_URL"], socket_timeout=2,
                                 socket_connect_timeout=2, decode_responses=True)

# Pika's diagnostic logs may include connection details. Emit only our own
# event IDs, safe request IDs and exception classes, never inputs or headers.
for logger in ("pika", "psycopg", "uvicorn.access"):
    logging.getLogger(logger).setLevel(logging.CRITICAL + 1)
ready, stop = threading.Event(), threading.Event()
slots = threading.BoundedSemaphore(3)


def trace(action, cid=None, **fields):
    print(json.dumps({"service": SYSTEM, "action": action,
                      "correlation_id": cid, **fields}), flush=True)


def new_id():
    return str(uuid.uuid4())


def request_id(request):
    raw = request.headers.get("x-correlation-id") or request.headers.get("x-request-id")
    try:
        return str(uuid.UUID(raw)) if raw else new_id()
    except ValueError:
        return new_id()


def initial():
    if SYSTEM == "catalog":
        return {"items": json.loads(Path(__file__).with_name("catalog.json").read_text())}
    if SYSTEM == "inventory":
        return {"stock": dict(zip(("GC-%02d" % n for n in range(1, 7)), (3, 8, 2, 0, 5, 1))),
                "status": "waiting"}
    if SYSTEM == "orders":
        return {"status": "empty"}
    if SYSTEM == "payments":
        return {"status": "waiting"}
    if SYSTEM == "fulfillment":
        return {"status": "waiting", "task_count": 0, "duplicate_count": 0}
    return {"status": "waiting", "tracking_id": None, "shipment_count": 0}


def view(s):
    if SYSTEM == "catalog":
        return s["items"]
    out = {"order_id": ORDER, "sku": SKU, "status": s["status"]}
    if SYSTEM == "inventory":
        out["stock"] = s["stock"][SKU]
    elif SYSTEM == "orders":
        out["price_cents"] = s.get("price_cents")
    elif SYSTEM == "payments":
        out["amount_cents"] = s.get("amount_cents")
    elif SYSTEM == "fulfillment":
        out.update(task_count=s["task_count"], duplicate_count=s["duplicate_count"])
    elif SYSTEM == "delivery":
        out.update(shipment_count=s["shipment_count"], tracking_id=s["tracking_id"])
    return out


def require(allowed):
    if not allowed:
        raise HTTPException(409, "Transition unavailable in the current state")


def transition(s, command):
    """Return an outbox topic or None for a successful idempotent retry."""
    status = s["status"]
    if command == "create":
        if status != "empty":
            return None
        require("listed_price" in s)
        s.update(status="created", price_cents=s["listed_price"])
        return "order.created"
    if command == "reserve":
        if status == "reserved":
            return "stock.reserved"  # deliberate redelivery, no second allocation
        require(status == "available" and s["stock"][SKU] > 0)
        s["stock"][SKU] -= 1
        s["status"] = "reserved"
        return "stock.reserved"
    if command == "release":
        if status == "released":
            return None
        require(status == "reserved" and s.get("payment") not in {"authorized", "captured"})
        s["stock"][SKU] += 1
        s["status"] = "released"
        return "stock.released"
    if command == "dispatch":
        if status == "dispatched":
            return None
        require(status == "ready")
        s.update(status="dispatched", tracking_id="TRACK-" + ORDER)
        return "delivery.dispatched"
    allowed, target = {
        "authorize": ({"pending", "voided"}, "authorized"),
        "capture": ({"authorized"}, "captured"),
        "void": ({"authorized"}, "voided"),
        "refund": ({"captured"}, "refunded"),
    }[command]
    if status == target:
        return None
    require(status in allowed)
    s["status"] = target
    return "payment." + target


def project(s, topic, body):
    """Apply a committed upstream event to the local aggregate only."""
    if topic == "catalog.listed":
        s["listed_price"] = body["price_cents"]
    elif topic == "order.created":
        s.update(status="available", price_cents=body["price_cents"])
    elif topic.startswith("payment."):
        s["payment"] = topic.split(".")[1]
    elif topic == "stock.reserved":
        s["reserved"] = True
        if SYSTEM == "payments":
            s.update(status="pending", amount_cents=body["price_cents"])
        if SYSTEM == "fulfillment":
            s.update(status="picking", task_count=1)
    elif topic == "stock.released":
        s["reserved"] = False
        if SYSTEM == "payments" and s["status"] not in {"refunded", "voided"}:
            s["status"] = "cancelled"
    elif topic == "pick.ready":
        s["picked"] = True
    elif topic == "delivery.dispatched":
        s["shipped"] = True

    payment = s.get("payment")
    if SYSTEM == "orders" and s["status"] != "empty":
        if s.get("reserved") is False:
            s["status"] = "released"
        elif payment == "refunded":
            s["status"] = "refunded"
        elif s.get("shipped"):
            s["status"] = "shipped"
        elif payment:
            s["status"] = payment
        elif s.get("reserved"):
            s["status"] = "reserved"
    if SYSTEM == "fulfillment":
        if s.get("reserved") is False or payment == "refunded":
            s["status"] = "cancelled"
        elif s.get("reserved") and payment in {"authorized", "captured"}:
            if s["status"] != "ready":
                s["status"] = "ready"
                return "pick.ready"
        elif s.get("reserved"):
            s["status"] = "picking"
    if SYSTEM == "delivery" and s["status"] != "dispatched":
        if s.get("reserved") and payment in {"authorized", "captured"}:
            s["shipment_count"] = 1
        if s.get("reserved") is False or payment == "refunded":
            s["status"] = "cancelled"
        elif s.get("reserved") and s.get("picked") and payment == "captured":
            s["status"] = "ready"
        else:
            s["status"] = "waiting"
    return None


def connect():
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


def enqueue(db, topic, cid, s):
    if not topic:
        return
    # Keep the same message ID even on a manual redelivery of the reservation.
    eid = ORDER + ":reserved" if topic == "stock.reserved" else new_id()
    body = {"order_id": ORDER, "sku": SKU}
    if topic in {"catalog.listed", "order.created", "stock.reserved"}:
        body["price_cents"] = s["price_cents"]
    db.execute("INSERT INTO outbox(eid,topic,cid,body) VALUES(%s,%s,%s,%s)",
               (eid, topic, cid, Jsonb(body)))


def prepare(db):
    with db.transaction():
        db.execute("""CREATE TABLE IF NOT EXISTS aggregate_state(
                   order_id text PRIMARY KEY, data jsonb NOT NULL, revision bigint DEFAULT 1)""")
        db.execute("""CREATE TABLE IF NOT EXISTS outbox(
                   seq bigserial PRIMARY KEY, eid text NOT NULL, topic text NOT NULL,
                   cid text NOT NULL, body jsonb NOT NULL, sent boolean DEFAULT false)""")
        db.execute("""CREATE TABLE IF NOT EXISTS inbox(
                   eid text PRIMARY KEY, topic text NOT NULL, cid text NOT NULL)""")
        s = initial()
        created = db.execute("""INSERT INTO aggregate_state(order_id,data) VALUES (%s,%s)
                              ON CONFLICT DO NOTHING RETURNING order_id""", (ORDER, Jsonb(s))).fetchone()
        if created and SYSTEM == "catalog":
            item = next(p for p in s["items"] if p["sku"] == SKU)
            enqueue(db, "catalog.listed", new_id(), item)


def load(db):
    return db.execute("SELECT data FROM aggregate_state WHERE order_id=%s FOR UPDATE",
                      (ORDER,)).fetchone()[0]


def save(db, s):
    db.execute("UPDATE aggregate_state SET data=%s,revision=revision+1 WHERE order_id=%s",
               (Jsonb(s), ORDER))


def publish(db, channel):
    with db.transaction():
        row = db.execute("""SELECT seq,eid,topic,cid,body FROM outbox
                          WHERE NOT sent ORDER BY seq LIMIT 1 FOR UPDATE""").fetchone()
        if not row:
            return
        seq, eid, topic, cid, body = row
        props = pika.BasicProperties(message_id=eid, correlation_id=cid, delivery_mode=2,
                                     content_type="application/json")
        channel.basic_publish(EXCHANGE, topic, json.dumps(body).encode(), props, mandatory=True)
        db.execute("UPDATE outbox SET sent=true WHERE seq=%s", (seq,))
    trace("published", cid, event=topic, event_id=eid)


def receive(db, channel, method, props, payload):
    topic, eid, cid = method.routing_key, props.message_id, props.correlation_id
    body = json.loads(payload)
    if body["order_id"] != ORDER or body["sku"] != SKU:
        channel.basic_reject(method.delivery_tag, requeue=False)
        return
    with db.transaction():
        first = db.execute("""INSERT INTO inbox(eid,topic,cid) VALUES (%s,%s,%s)
                            ON CONFLICT DO NOTHING RETURNING eid""", (eid, topic, cid)).fetchone()
        if first:
            s = load(db)
            outgoing = project(s, topic, body)
            save(db, s)
            enqueue(db, outgoing, cid, s)
        elif SYSTEM == "fulfillment" and topic == "stock.reserved":
            s = load(db)
            s["duplicate_count"] += 1
            save(db, s)
    channel.basic_ack(method.delivery_tag)
    trace("consumed" if first else "duplicate", cid, event=topic, event_id=eid)


def run_worker():
    params = pika.URLParameters(os.environ["AMQP_URL"])
    params.heartbeat, params.blocked_connection_timeout = 30, 8
    while not stop.is_set():
        try:
            with connect() as db, pika.BlockingConnection(params) as connection:
                channel = connection.channel()
                channel.exchange_declare(exchange=EXCHANGE, exchange_type="topic", durable=True)
                # Pre-bind all durable queues before the first published event,
                # independent of pod startup order in the disposable vhost.
                for consumer, topics in BINDINGS.items():
                    queue = "guitar." + consumer
                    channel.queue_declare(queue=queue, durable=True)
                    for topic in topics:
                        channel.queue_bind(queue, EXCHANGE, routing_key=topic)
                channel.confirm_delivery()
                prepare(db)
                if SYSTEM in BINDINGS:
                    channel.basic_qos(prefetch_count=1)
                    channel.basic_consume("guitar." + SYSTEM,
                                          lambda ch, m, p, body: receive(db, ch, m, p, body))
                while not stop.is_set():
                    publish(db, channel)
                    ready.set()
                    connection.process_data_events(time_limit=0.2)
        except Exception as exc:
            ready.clear()
            trace("worker_retry", error=type(exc).__name__)
            stop.wait(2)


@asynccontextmanager
async def lifespan(app):
    thread = threading.Thread(target=run_worker, daemon=True)
    thread.start()
    yield
    stop.set()
    thread.join(timeout=2)


app = FastAPI(title="Guitar Co " + SYSTEM, lifespan=lifespan, docs_url=None, redoc_url=None)


@app.middleware("http")
async def boundary(request: Request, call_next):
    cid = request.state.cid = request_id(request)
    if ("authorization" in request.headers and not (SYSTEM == "catalog" and request.url.path == "/employee" and request.method in {"GET","PATCH"})) or (
        request.method == "POST" and not request.headers.get("x-verified-user", "").strip()
    ):
        response = JSONResponse({"detail": "Denied"}, status_code=403)
    elif not ready.is_set():
        response = JSONResponse({"detail": "Starting"}, status_code=503)
    else:
        try:
            response = await call_next(request)
        except Exception as exc:
            trace("unavailable", cid, error=type(exc).__name__)
            response = JSONResponse({"detail": "Dependency unavailable"}, status_code=503)
    response.headers["X-Correlation-ID"] = cid
    response.headers["Cache-Control"] = "no-store"
    if request.url.path != "/health":
        trace("http", cid, method=request.method, code=response.status_code)
    return response


@app.get("/health")
def health():
    with database() as db:
        s = db.execute("SELECT data FROM aggregate_state WHERE order_id=%s", (ORDER,)).fetchone()[0]
        if SYSTEM == "orders" and "listed_price" not in s:
            raise HTTPException(503, "Waiting for catalog")
    if cache is not None:
        cache.ping()
    return {"ready": True, "system": SYSTEM}


def read():
    with database() as db, db.transaction():
        if cache is not None:
            # Redis holds the tracking projection, never a rate-limit key.
            # A new committed revision cannot read the old projection.
            revision = db.execute("SELECT revision FROM aggregate_state WHERE order_id=%s FOR SHARE",
                                  (ORDER,)).fetchone()[0]
            key = f"delivery:{ORDER}:{revision}"
            cached = cache.get(key)
            if cached is not None:
                return dict(json.loads(cached), cache_hit=True)
        s = db.execute("SELECT data FROM aggregate_state WHERE order_id=%s", (ORDER,)).fetchone()[0]
        if SYSTEM == "inventory":
            return [{"sku": sku, "stock": count} for sku, count in sorted(s["stock"].items())]
        result = view(s)
        if cache is not None:
            cache.setex(key, 60, json.dumps(result))
            result["cache_hit"] = False
        return result


def write(request: Request):
    command = request.scope["path"].lstrip("/")
    with database() as db, db.transaction():
        s = load(db)
        topic = transition(s, command)
        if topic:
            save(db, s)
            enqueue(db, topic, request.state.cid, s)
    return view(s)


app.add_api_route("/items" if SYSTEM in {"catalog", "inventory"} else "/status", read)
for operation in WRITES.get(SYSTEM, ()):
    app.add_api_route("/" + operation, write, methods=["POST"], name=operation)

# No MCP binding for this route. Even a direct caller must present a signed
# employee access token. Never accept the gateway's actor headers here.
if SYSTEM == "catalog":
    import jwt
    import re
    from pydantic import BaseModel, ConfigDict, Field, ValidationError

    class Edit(BaseModel):
        model_config = ConfigDict(extra="forbid", strict=True)
        sku: str = Field(pattern=r"^GC-0[1-6]$")
        name: str = Field(min_length=1, max_length=60)
        price_cents: int = Field(ge=1, le=9999999)

    def authorize(request):
        raw = request.headers.get("authorization", "")
        if not raw.startswith("Bearer ") or len(raw) > 12000:
            raise HTTPException(401, "Sign in required")
        token = raw[7:]
        try:
            kid = jwt.get_unverified_header(token)["kid"]
            keys = json.loads(Path("/trust/keys.json").read_text())["keys"]
            key = next(k for k in keys if k["kid"] == kid and k.get("use") == "sig" and k.get("alg") == "RS256")
            claims = jwt.decode(token, jwt.PyJWK.from_dict(key).key, algorithms=["RS256"],
                                issuer="http://127.0.0.1:19804/realms/chain", audience="catalog-edit",
                                options={"require": ["sub", "exp", "iat"]})
        except (jwt.PyJWTError, StopIteration, KeyError, ValueError, TypeError):
            raise HTTPException(401, "Sign in required")
        roles = claims.get("employee_roles")
        if (claims.get("azp") != "employee" or claims.get("typ") != "Bearer"
                or not isinstance(roles, list) or "CatalogEditors" not in roles):
            raise HTTPException(403, "Catalog editor required")

    @app.api_route("/employee", methods=["GET", "PATCH"])
    async def employee(request: Request):
        authorize(request)
        if request.method == "GET":
            return {"editor": True}
        try:
            change = Edit.model_validate_json(await request.body())
        except ValidationError:
            raise HTTPException(422, "Invalid catalog fields")
        if not re.fullmatch(r"[\w][\w .&'()+/-]{0,59}", change.name) or change.name != change.name.strip():
            raise HTTPException(422, "Invalid name")
        from starlette.concurrency import run_in_threadpool
        return await run_in_threadpool(update, change, request.state.cid)

    def update(change, cid):
        with database() as db, db.transaction():
            state = load(db)
            item = next((x for x in state["items"] if x["sku"] == change.sku), None)
            if item is None:
                raise HTTPException(404, "Unknown guitar")
            previous = item["price_cents"]
            item.update(name=change.name, price_cents=change.price_cents)
            save(db, state)
            if change.sku == SKU and previous != change.price_cents:
                enqueue(db, "catalog.listed", cid, item)
            return item
