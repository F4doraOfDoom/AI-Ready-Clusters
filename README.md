# Auto-Kube-MCP
From an OpenAPI service to MCP Catalog in 1 minute

A small Kubernetes operator turns an opted-in Garden Inventory Service into
one logical MCP server. It uses built-in resources and a sidecar. No CRD,
ToolHive installation or ingress is required. See [AGENTS.md](AGENTS.md)
for prerequisites, inspection, expected output and cleanup.

```bash
./deploy.sh && ./test.sh && ./lifecycle.sh
```

## Architecture

| Component | Role in the experiment |
| --- | --- |
| FastAPI | Runs the inventory logic and serves the OpenAPI description. |
| Kubernetes Service | Provides a stable network address. Its annotations request discovery. |
| AutoKubeMCP controller | Watches the Service and reconciles its metadata against policy. A short-lived lease tells the adapter which Service is approved. |
| MCP adapter | Reads OpenAPI, applies the operation allowlist and translates MCP tool calls into HTTP GET requests. |
| Read-only catalog | Lists the active MCP endpoint. It grants no access and makes no authorization decisions. |

Optional components are outside this deployment. Agentgateway could replace
the translation layer after policy testing. ToolHive Registry could replace
the directory. Traefik or a Gateway API implementation could route client
traffic. Discovery would still come from the Service watcher.

The watcher runs beside the shared MCP adapter in the same Pod. The adapter
process owns the schema compiler, active binding, catalog and MCP endpoint.
The diagram separates their responsibilities and shows the order of events.

```mermaid
sequenceDiagram
    accTitle: AutoKubeMCP discovery, tool calls and withdrawal
    accDescr: A watcher approves the inventory Service. The adapter compiles approved GET tools, serves a catalog and rejects cached calls after opt-out.
    participant A as Agent
    participant C as Catalog
    participant M as MCP adapter
    participant W as Watcher
    participant S as Inventory Service
    participant F as FastAPI

    rect rgba(50, 130, 230, 0.12)
        Note over A,F: 1. Publish an approved binding
        Note over W,S: Namespace watch via Kubernetes API<br/>Opt-in, named port http, path /openapi.json
        S-->>W: Service metadata and spec
        W->>M: Expiring Service UID lease
        M->>S: GET /openapi.json
        S->>F: Forward schema request
        F-->>M: OpenAPI via Service
        M->>M: Check GET and x-mcp against<br/>platform operation and path allowlist
        M->>M: Activate binding
        M-->>C: Expose active server URL
    end

    rect rgba(30, 170, 100, 0.12)
        Note over A,F: 2. Discover and call tools
        A->>C: GET /catalog
        C-->>A: /mcp/inventory URL
        A->>M: Initialize and tools/list
        M-->>A: list_items and get_item
        A->>M: tools/call get_item
        M->>S: Approved GET /items/basil
        S->>F: Forward request
        F-->>M: Inventory via Service
        M-->>A: Basil, 14 in stock
    end

    rect rgba(230, 140, 30, 0.12)
        Note over A,F: 3. Reconcile opt-out
        S-->>W: Opt-in removed or Service deleted
        W->>M: Withdraw lease
        M->>M: Disable binding
        M-->>C: Omit server from catalog
        A->>M: Call cached URL
        M-->>A: HTTP 404, no upstream request
    end
```

**Text alternative.** The watcher receives Service changes through the
Kubernetes API. With a valid lease, the adapter fetches FastAPI's schema
through the Service and applies a separate platform allowlist. The agent
looks up the URL in the read-only catalog, then lists and calls tools
directly on the adapter. Only approved calls reach FastAPI. Once the watcher
reconciles an opt-out or deletion, the binding becomes inactive. The catalog
omits that server and new requests to its cached URL return HTTP 404.
Both outcomes follow from the same state, with no separate catalog write.

## How it works

1. [inventory-service.yaml](inventory-service.yaml) requests discovery with
   enabled=true, the named TCP port http and the origin-relative path
   /openapi.json. The watcher lists and watches only inventory in
   fastapi-mcp-demo. It requires the exact selector, ClusterIP type and
   port mapping approved for this pilot. Arbitrary URLs are never used.
2. Only the watcher mounts a projected API token. It atomically writes an
   expiring Service UID to a shared volume mounted read-only in the adapter.
   A five-second watch is followed by a fresh list. Errors withdraw approval.
3. The adapter fetches the fixed local Service schema without redirects,
   refreshes it every second after completion and compiles primitive path
   and query inputs. GET, literal x-mcp=true, a unique operation ID, the
   deployment allowlist and a matching platform path are all required.
   Both approved operations must compile. New endpoints stay hidden.
4. GET /catalog returns the current internal server URL. The SDK connects
   over Streamable HTTP at /mcp/inventory, lists tools and calls FastAPI.
   The same live state gates discovery and calls. A failed schema refresh
   closes the binding. Schema and watcher leases expire after 8 and 12
   seconds respectively. Watch delivery and refresh are asynchronous.
   Already dispatched HTTP requests cannot be recalled.

## Boundaries

This is a single-Service pilot with a lightweight catalog, not an implementation
of the MCP Registry API. Recreated Services matching the policy re-enroll.
It trusts namespace owners and endpoint mappings. It has no per-user access
control, workload identity checks, TLS on application traffic or enforced
egress isolation. Cluster clients may reach the HTTP API directly.
GET alone cannot guarantee an operation is safe. Keep this lab synthetic.

For production, validate EndpointSlice ownership and contract revisions,
authenticate callers, filter discovery and authorize each call at the API,
bound response sizes and audit access. For an air gap, replace startup
pip installs and floating base tags with reviewed, digest-pinned images
containing locked dependencies in an internal registry. Test cold starts
without internet before introducing real workloads.
