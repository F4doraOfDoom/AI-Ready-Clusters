"""FastAPI composition root. Each pod serves exactly one Guitar Co system."""

import json
import os
import threading
from contextlib import asynccontextmanager
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from redis import Redis

import storage
from events import run_worker, trace
from workflow import (
    ORDER,
    SERVICES,
    SKU,
    Conflict,
    Service,
    catalog,
    delivery,
    inventory,
    orders,
    summary,
)


def request_id(request: Request) -> str:
    raw = request.headers.get("x-correlation-id") or request.headers.get("x-request-id")
    if raw:
        try:
            return str(UUID(raw))
        except ValueError:
            pass
    return str(uuid4())


def denied(service: Service, request: Request) -> bool:
    """Envoy strips JWTs on workflow calls. Only Catalog accepts a bearer
    token directly, and the employee handler must verify it independently.
    Actor headers are meaningful only under the lab's pod NetworkPolicies.
    """
    if "authorization" in request.headers:
        employee = service is catalog and request.url.path == "/employee"
        return not employee or request.method not in {"GET", "PATCH"}
    return request.method == "POST" and not request.headers.get("x-verified-user", "").strip()


def tracking(cache: Redis) -> dict:
    # Hold a shared lock until the cache lookup completes. Committing a new
    # revision makes the old key unreachable without a cache invalidation race.
    with storage.database() as db, db.transaction():
        revision = db.execute(
            "SELECT revision FROM aggregate_state WHERE order_id=%s FOR SHARE", (ORDER,)
        ).fetchone()[0]
        key = f"delivery:{ORDER}:{revision}"
        cached = cache.get(key)
        if cached is not None:
            return dict(json.loads(cached), cache_hit=True)
        result = delivery.read(storage.snapshot(db))
        cache.setex(key, 60, json.dumps(result))
        return dict(result, cache_hit=False)


def create_app(service: Service) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        stop = threading.Event()
        app.state.ready = threading.Event()
        cache = None
        if service is delivery:
            cache = Redis.from_url(
                os.environ["REDIS_URL"],
                socket_timeout=2,
                socket_connect_timeout=2,
                decode_responses=True,
            )
        app.state.cache = cache
        worker = threading.Thread(
            target=run_worker, args=(service, app.state.ready, stop), daemon=True
        )
        worker.start()
        try:
            yield
        finally:
            stop.set()
            worker.join(timeout=2)
            if cache is not None:
                cache.close()

    app = FastAPI(
        title="Guitar Co " + service.name, lifespan=lifespan, docs_url=None, redoc_url=None
    )

    @app.middleware("http")
    async def boundary(request: Request, call_next):
        cid = request.state.cid = request_id(request)
        if denied(service, request):
            response = JSONResponse({"detail": "Denied"}, status_code=403)
        elif not app.state.ready.is_set():
            response = JSONResponse({"detail": "Starting"}, status_code=503)
        else:
            try:
                response = await call_next(request)
            except Exception as exc:
                trace(service, "unavailable", cid, error=type(exc).__name__)
                response = JSONResponse({"detail": "Dependency unavailable"}, status_code=503)
        response.headers["X-Correlation-ID"] = cid
        response.headers["Cache-Control"] = "no-store"
        if request.url.path != "/health":
            trace(service, "http", cid, method=request.method, code=response.status_code)
        return response

    @app.get("/health")
    def health():
        with storage.database() as db:
            state = storage.snapshot(db)
            if service is orders and "listed_price" not in state:
                raise HTTPException(503, "Waiting for catalog")
        if app.state.cache is not None:
            app.state.cache.ping()
        return {"ready": True, "system": service.name}

    def read():
        if service is delivery:
            return tracking(app.state.cache)
        with storage.database() as db:
            return service.read(storage.snapshot(db))

    def write(request: Request):
        command = service.commands[request.scope["route"].name]
        with storage.database() as db, db.transaction():
            state = storage.load_for_update(db)
            try:
                topic = command(state)
            except Conflict as exc:
                raise HTTPException(409, "Transition unavailable in the current state") from exc
            if topic:
                storage.save(db, state)
                storage.enqueue(db, topic, request.state.cid, state)
        # GET lists all inventory. A reservation receipt describes just the order SKU.
        if service is inventory:
            return summary(state, stock=state["stock"][SKU])
        return service.read(state)

    app.add_api_route("/items" if service in (catalog, inventory) else "/status", read)
    for operation in service.commands:
        app.add_api_route("/" + operation, write, methods=["POST"], name=operation)
    if service is catalog:
        from employee import router

        app.include_router(router)
    return app


app = create_app(SERVICES[os.environ["SYSTEM"]])
