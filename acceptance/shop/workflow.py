"""Single-order business rules, independent of FastAPI and message delivery.

Each deployment owns one JSONB document. Commands returning None are
idempotent no-ops. Projections always persist, even when they return no
follow-up topic. Catalog edits use a separate employee-only transaction.
"""

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

ORDER = "DEMO-1"
SKU = "GC-01"
State = dict[str, Any]
Command = Callable[[State], str | None]
Projection = Callable[[State, str, State], str | None]


class Conflict(Exception):
    """The command is known but its prerequisites have not arrived yet."""


@dataclass(frozen=True)
class Service:
    name: str
    initial: Callable[[], State]
    read: Callable[[State], State | list[State]]
    commands: Mapping[str, Command]
    subscriptions: tuple[str, ...] = ()
    project: Projection | None = None


def summary(state: State, **fields: Any) -> State:
    return dict(order_id=ORDER, sku=SKU, status=state["status"], **fields)


def catalog_seed() -> State:
    return {"items": json.loads(Path(__file__).with_name("catalog.json").read_text())}


catalog = Service("catalog", initial=catalog_seed, read=lambda state: state["items"], commands={})


def create(state: State) -> str | None:
    if state["status"] != "empty":
        return None
    if "listed_price" not in state:
        raise Conflict
    # Subsequent catalog edits update the listing, never this order's price.
    state.update(status="created", price_cents=state["listed_price"])
    return "order.created"


def update_order(state: State, topic: str, body: State) -> None:
    if topic == "catalog.listed":
        state["listed_price"] = body["price_cents"]
    elif topic == "delivery.dispatched":
        state["shipped"] = True
    else:
        record_progress(state, topic)
    if state["status"] == "empty":
        return
    # Events from different producers can arrive in either order.
    if state.get("reserved") is False:
        state["status"] = "released"
    elif state.get("payment") == "refunded":
        state["status"] = "refunded"
    elif state.get("shipped"):
        state["status"] = "shipped"
    elif state.get("payment"):
        state["status"] = state["payment"]
    elif state.get("reserved"):
        state["status"] = "reserved"


def record_progress(state: State, topic: str) -> None:
    if topic.startswith("payment."):
        state["payment"] = topic.partition(".")[2]
    elif topic in ("stock.reserved", "stock.released"):
        state["reserved"] = topic == "stock.reserved"


orders = Service(
    "orders",
    initial=lambda: {"status": "empty"},
    read=lambda state: summary(state, price_cents=state.get("price_cents")),
    commands={"create": create},
    subscriptions=("catalog.listed", "stock.*", "payment.*", "delivery.dispatched"),
    project=update_order,
)


def inventory_seed() -> State:
    counts = (3, 8, 2, 0, 5, 1)
    return {
        "stock": {f"GC-{index:02}": count for index, count in enumerate(counts, 1)},
        "status": "waiting",
    }


def stock_list(state: State) -> list[State]:
    return [{"sku": sku, "stock": count} for sku, count in sorted(state["stock"].items())]


def reserve(state: State) -> str:
    # Only Inventory loads the optional API. The platform owns the tracer provider.
    try:
        from opentelemetry import trace
    except ImportError:
        from contextlib import nullcontext

        reservation = nullcontext()
    else:
        reservation = trace.get_tracer(__name__).start_as_current_span("inventory.reserve")

    with reservation as span:
        if state["status"] == "reserved":
            outcome = "replay"  # Republish the original event without decrementing again.
        elif state["status"] != "available" or state["stock"][SKU] <= 0:
            outcome = "conflict"
        else:
            state["stock"][SKU] -= 1
            state["status"] = "reserved"
            outcome = "reserved"
        if span is not None:
            span.set_attribute("inventory.outcome", outcome)

    # A 409 is a normal business decision. Keep it out of span exception events.
    if outcome == "conflict":
        raise Conflict
    return "stock.reserved"


def release(state: State) -> str | None:
    if state["status"] == "released":
        return None
    if state["status"] != "reserved" or state.get("payment") in {"authorized", "captured"}:
        raise Conflict
    state["stock"][SKU] += 1
    state["status"] = "released"
    return "stock.released"


def update_inventory(state: State, topic: str, body: State) -> None:
    if topic == "order.created":
        state.update(status="available", price_cents=body["price_cents"])
    else:
        record_progress(state, topic)


inventory = Service(
    "inventory",
    initial=inventory_seed,
    read=stock_list,
    commands={"reserve": reserve, "release": release},
    subscriptions=("order.created", "payment.*"),
    project=update_inventory,
)


def payment(state: State, *, allowed: tuple[str, ...], target: str) -> str | None:
    if state["status"] == target:
        return None
    if state["status"] not in allowed:
        raise Conflict
    state["status"] = target
    return "payment." + target


def update_payment(state: State, topic: str, body: State) -> None:
    record_progress(state, topic)
    if topic == "stock.reserved":
        state.update(status="pending", amount_cents=body["price_cents"])
    elif topic == "stock.released" and state["status"] not in {"refunded", "voided"}:
        state["status"] = "cancelled"


payments = Service(
    "payments",
    initial=lambda: {"status": "waiting"},
    read=lambda state: summary(state, amount_cents=state.get("amount_cents")),
    commands={
        "authorize": partial(payment, allowed=("pending", "voided"), target="authorized"),
        "capture": partial(payment, allowed=("authorized",), target="captured"),
        "void": partial(payment, allowed=("authorized",), target="voided"),
        "refund": partial(payment, allowed=("captured",), target="refunded"),
    },
    subscriptions=("stock.*",),
    project=update_payment,
)


def update_pick(state: State, topic: str, body: State) -> str | None:
    record_progress(state, topic)
    if topic == "stock.reserved":
        state.update(status="picking", task_count=1)
    if state.get("reserved") is False or state.get("payment") == "refunded":
        state["status"] = "cancelled"
    elif state.get("reserved"):
        if state.get("payment") not in {"authorized", "captured"}:
            state["status"] = "picking"
        elif state["status"] != "ready":
            state["status"] = "ready"
            return "pick.ready"
    return None


fulfillment = Service(
    "fulfillment",
    initial=lambda: {"status": "waiting", "task_count": 0, "duplicate_count": 0},
    read=lambda state: summary(
        state, task_count=state["task_count"], duplicate_count=state["duplicate_count"]
    ),
    commands={},
    subscriptions=("stock.*", "payment.*"),
    project=update_pick,
)


def dispatch(state: State) -> str | None:
    if state["status"] == "dispatched":
        return None
    if state["status"] != "ready":
        raise Conflict
    state.update(status="dispatched", tracking_id="TRACK-" + ORDER)
    return "delivery.dispatched"


def update_delivery(state: State, topic: str, body: State) -> None:
    record_progress(state, topic)
    if topic == "pick.ready":
        state["picked"] = True
    if state["status"] == "dispatched":
        return
    reserved, paid = state.get("reserved"), state.get("payment")
    if reserved and paid in {"authorized", "captured"}:
        state["shipment_count"] = 1
    if reserved is False or paid == "refunded":
        state["status"] = "cancelled"
    elif reserved and state.get("picked") and paid == "captured":
        state["status"] = "ready"
    else:
        state["status"] = "waiting"


delivery = Service(
    "delivery",
    initial=lambda: {"status": "waiting", "tracking_id": None, "shipment_count": 0},
    read=lambda state: summary(
        state, shipment_count=state["shipment_count"], tracking_id=state["tracking_id"]
    ),
    commands={"dispatch": dispatch},
    subscriptions=("stock.*", "payment.*", "pick.ready"),
    project=update_delivery,
)

SERVICES = {
    service.name: service
    for service in (catalog, orders, inventory, payments, fulfillment, delivery)
}
