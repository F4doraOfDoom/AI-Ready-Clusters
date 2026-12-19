"""The watcher and adapter share a fixed Service boundary. Only policy names routes."""
import json
import re
from pathlib import Path

NAMESPACE = "fastapi-mcp-demo"
SERVICES = ("inventory", "nursery", "weather", "orders", "metrics")
SEGMENT = r"(?:[a-zA-Z0-9_-]+|\{[a-zA-Z_][a-zA-Z_0-9]*\})"
PATH = re.compile(rf"/{SEGMENT}(?:/{SEGMENT})*")
APPROVALS = Path("/approvals")


def origin(service):
    if service not in SERVICES:
        raise ValueError("Unregistered Service")
    return f"http://{service}.{NAMESPACE}.svc:8000"


def unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("Duplicate policy key")
    return dict(pairs)


def parse_policy(service, data):
    obj = json.loads(data, object_pairs_hook=unique)
    if (service not in SERVICES or not isinstance(obj, dict)
            or set(obj) != {"namespace", "service", "routes"}
            or obj["namespace"] != NAMESPACE or obj["service"] != service
            or not isinstance(obj["routes"], list)):
        raise ValueError("Invalid approval scope")
    approved = {}
    for rule in obj["routes"]:
        if (not isinstance(rule, dict) or set(rule) != {"method", "path", "tool"}
                or rule["method"] != "GET" or not isinstance(rule["tool"], str)
                or not re.fullmatch(r"[a-z][a-z0-9_]{0,39}", rule["tool"])
                or not isinstance(rule["path"], str) or not PATH.fullmatch(rule["path"])
                or rule["tool"] in approved or rule["path"] in approved.values()):
            raise ValueError("Invalid or duplicate route")
        approved[rule["tool"]] = rule["path"]
    return approved


def approvals(service):
    if service not in SERVICES:
        return {}
    try:
        return parse_policy(service, (APPROVALS / service).read_text())
    except (OSError, ValueError, RecursionError):
        return {}
