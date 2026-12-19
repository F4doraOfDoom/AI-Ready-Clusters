"""Catalog-only employee endpoints. No MCP route or gateway header grants editing."""

import json
import re
from pathlib import Path

import jwt
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from storage import database, enqueue, load_for_update, save
from workflow import SKU, State

router = APIRouter()


class Edit(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    sku: str = Field(pattern=r"^GC-0[1-6]$")
    name: str = Field(min_length=1, max_length=60)
    price_cents: int = Field(ge=1, le=9999999)


def authorize(request: Request) -> None:
    """Use kid only to select a projected local signing key. Never follow token URLs.
    The issuer also serves agents, so verify the employee client and role independently.
    """
    raw = request.headers.get("authorization", "")
    if not raw.startswith("Bearer ") or len(raw) > 12000:
        raise HTTPException(401, "Sign in required")
    token = raw[7:]
    try:
        kid = jwt.get_unverified_header(token)["kid"]
        keys = json.loads(Path("/trust/keys.json").read_text())["keys"]
        key = next(
            k for k in keys if k["kid"] == kid and k.get("use") == "sig" and k.get("alg") == "RS256"
        )
        claims = jwt.decode(
            token,
            jwt.PyJWK.from_dict(key).key,
            algorithms=["RS256"],
            issuer="http://127.0.0.1:19804/realms/chain",
            audience="catalog-edit",
            options={"require": ["sub", "exp", "iat"]},
        )
    except (jwt.PyJWTError, StopIteration, KeyError, ValueError, TypeError):
        raise HTTPException(401, "Sign in required")
    roles = claims.get("employee_roles")
    if (
        claims.get("azp") != "employee"
        or claims.get("typ") != "Bearer"
        or not isinstance(roles, list)
        or "CatalogEditors" not in roles
    ):
        raise HTTPException(403, "Catalog editor required")


@router.api_route("/employee", methods=["GET", "PATCH"])
async def employee(request: Request):
    # Check access before disclosing validation details.
    authorize(request)
    if request.method == "GET":
        return {"editor": True}
    try:
        change = Edit.model_validate_json(await request.body())
    except ValidationError:
        raise HTTPException(422, "Invalid catalog fields")
    if (
        not re.fullmatch(r"[\w][\w .&'()+/-]{0,59}", change.name)
        or change.name != change.name.strip()
    ):
        raise HTTPException(422, "Invalid name")

    return await run_in_threadpool(update, change, request.state.cid)


def update(change: Edit, cid: str) -> State:
    with database() as db, db.transaction():
        state = load_for_update(db)
        item = next((x for x in state["items"] if x["sku"] == change.sku), None)
        if item is None:
            raise HTTPException(404, "Unknown guitar")
        previous = item["price_cents"]
        item.update(name=change.name, price_cents=change.price_cents)
        save(db, state)
        if change.sku == SKU and previous != change.price_cents:
            enqueue(db, "catalog.listed", cid, item)
        return item
