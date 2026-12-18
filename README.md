# Auto-Kube-MCP
From an OpenAPI service to MCP Catalog in 1 minute

Connect Codex once to **one Streamable HTTP endpoint**. Five separately
deployed FastAPI examples publish six approved tools through it. Search the
live read-only catalog in a browser or on a phone. Cold starts depend on
image and package downloads.

## Run on the local K3s lab

Prerequisites are Bash, Python 3.9+, Git, the existing running Lima K3s lab
with its executable `labctl` wrapper, and a dedicated `fastapi-mcp-demo`
namespace. The scripts can create this namespace. They assume its demo
resource names are reserved. The wrapper runs kubectl in the guest and
forwards guest loopback to the Mac. It is external to this repository.
Use the absolute path to the wrapper if cloning elsewhere. No default
kubeconfig, public ingress or domain is needed.

From the lab directory containing `labctl`, run in terminal A

```bash
export LABCTL="$PWD/labctl"
git clone https://github.com/F4doraOfDoom/Auto-Kube-MCP.git
cd Auto-Kube-MCP
./deploy.sh && ./test.sh && ./forward.sh
```

Leave the forward running. Open [the local catalog](http://127.0.0.1:18765/)
on the Mac. Look for five Services and six tools. In terminal B, with
Codex CLI installed, register once under the unused name `autokube`

```bash
codex mcp add autokube --url http://127.0.0.1:18765/mcp
```

If only Node.js and npm are installed, you can use
`npx --yes @openai/codex@0.179.0` in place of `codex` in the registration
command. The first run downloads the CLI.

Start a new Codex session and ask it to use `inventory__get_item` for SKU
`basil`. Expect 14 in stock. Restart the forward after a Pod replacement.
Reconnect clients that cache tool lists after membership changes. The
adapter checks active bindings even if the client remembers a withdrawn name.

For a nonpersistent check instead, run `python3 codex_check.py` from the
checkout while forwarding. It uses a temporary CODEX_HOME, lists tools
through Codex's app-server and calls all six. Tested with Codex CLI 0.179.0.
The app-server test uses experimental methods and starts no model turn.

### Phone preview on trusted Wi-Fi

Keep terminal A open. In the checkout on the Mac, identify the Wi-Fi device
with `networksetup -listallhardwareports`. Substitute its name for en1 below.

```bash
python3 preview.py "$(ipconfig getifaddr en1)"
```

Open the full random URL printed in the terminal on a phone on the same
private /24 network. The link expires after ten minutes. Ctrl-C stops it
sooner. Only the viewer and its filtered catalog data are available on
this listener. It cannot invoke tools. The link uses plain HTTP, so use
only synthetic data on a trusted LAN. Never share the link publicly.
A firewall or Wi-Fi client isolation may prevent phone access.

## Architecture

| Component | Responsibility |
| --- | --- |
| Five FastAPI apps | Own business logic and generate OpenAPI schemas. |
| Kubernetes Services | Provide stable internal names and request enrollment with annotations. |
| AutoKubeMCP controller | Watches approved names and grants short-lived per-Service leases. |
| Shared adapter | Compiles allowed GET operations to tools and translates MCP calls into HTTP. |
| Catalog and viewer | Show active bindings and inputs. They grant no access. |

```mermaid
flowchart TB
    C["Codex or MCP client"] -->|"tools/list and tools/call"| M
    V["Browser or read-only phone preview"] -->|"GET catalog"| D
    subgraph Pod["Adapter Pod"]
        W["Watcher sidecar"] -->|"Lease per Service"| B
        P["Platform operation and path allowlist"] --> B
        B["Active bindings in adapter"] --> M["Shared MCP endpoint /mcp"]
        B --> D["Read-only directory /catalog"]
    end
    K["Kubernetes API"] -->|"Named Service watches"| W
    S["Five opted-in ClusterIP Services"] -.->|"Metadata"| K
    M -->|"Approved GET"| S
    S --> F["Inventory · Nursery · Weather · Orders · Metrics"]
    F -->|"OpenAPI via Services"| B
    X["Remove opt-in"] -->|"Watcher withdraws one lease"| B
```

**Text alternative.** The watcher and adapter share a Pod. Each approved
Service has its own watch, lease and schema refresh. The adapter fetches
OpenAPI through that Service. It uses one live table for the catalog,
tool discovery and calls. Withdrawing inventory disables its binding,
removes both inventory tools and denies cached calls. The remaining four
APIs keep serving the same MCP URL. No catalog write or adapter restart
is required.

| Service | Generated tool names | Example |
| --- | --- | --- |
| inventory | `inventory__get_item`, `inventory__list_items` | Basil, 14 in stock |
| nursery | `nursery__list_items` | Rosemary and thyme |
| weather | `weather__forecast` | Sunny, 23 °C |
| orders | `orders__get_order` | demo-1 is ready |
| metrics | `metrics__read_metrics` | Soil moisture 56% |

## Admission and boundaries

The controller has list/watch permission for only five named Services in
one namespace. Each requires literal opt-in, named TCP port `http` on 8000,
the expected selector and origin-relative `/openapi.json`. Only the watcher
mounts the projected API token. Endpoints are fixed by policy. Redirects
are disabled and HTTP bodies are limited to 128 KiB.

An operation needs GET, literal `x-mcp: true`, a unique operation ID within
its spec, a supported input schema and an approved path in [policy.py](policy.py).
Service prefixes disambiguate the two list_items operations. Missing approvals
or schema failures close only the affected binding. Leases and snapshots
expire after 12 seconds. Reconciliation is asynchronous. An already dispatched
HTTP request cannot be recalled. Recreated Services matching policy re-enroll.

This synthetic pilot trusts namespace administrators and backend identity.
It lacks per-principal authorization, application TLS and enforced egress
isolation. Cluster clients may access the underlying APIs directly. It does
not discover arbitrary routes or federate native MCP servers. Production
needs workload and EndpointSlice verification, reviewed schema revisions,
per-call authorization, audit and rate limits. The lab installs dependencies
at startup. Air-gapped use requires internally mirrored, digest-pinned images
with locked dependencies and offline cold-start testing.

Optional future components include agentgateway for translation after policy
testing, ToolHive Registry for a searchable directory and Traefik or Gateway
API for routing. None is required for Service discovery. See [AGENTS.md](AGENTS.md)
for inspection, revocation tests and cleanup.
