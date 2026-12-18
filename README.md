# Auto-Kube-MCP
From an OpenAPI service to MCP Catalog in 1 minute

**Zero FastAPI changes.** Keep your existing routes, decorators and OpenAPI
document. In Kubernetes, opt in the Service and approve specific GET paths
in a separate ConfigMap. One Codex connection discovers all six tools from
the five examples. Cold starts depend on image and package downloads.

![Five unchanged FastAPI apps serve one MCP adapter. The watcher checks Service opt-in and the platform ConfigMap approves routes. Codex calls tools and browsers read the catalog.](architecture.svg)

The green arrows show client and HTTP traffic. The dashed blue arrows show
discovery and approval. A browser can see the same active tools as Codex
without invoking them. Neither discovery nor approval requires an Ingress.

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

## How an ordinary API becomes a tool

The [weather app](weather.py) has a plain FastAPI route

```python
@app.get("/forecast")
def forecast():
    return {"forecast": "sunny", "celsius": 23}
```

1. **Service owner** — The [weather Service](weather-service.yaml) opts in,
   selecting named port `http` and the relative schema path `/openapi.json`.
2. **Platform owner** — [approvals.yaml](approvals.yaml) scopes a route
   to namespace `fastapi-mcp-demo` and Service `weather`. Its rule is
   `{"method":"GET","path":"/forecast","tool":"forecast"}`.
3. **Adapter** — The adapter matches the exact GET path in OpenAPI and
   generates the tool description and input schema. Codex sees
   `weather__forecast` even if the function or its generated operation ID
   changes. No custom extension, hand-written ID or MCP wrapper is needed.

Zero application changes assumes an existing reachable OpenAPI document
with supported operations. This pilot deliberately restricts discovery to
five named Services. Adding another requires platform registration in
[policy.py](policy.py), matching [RBAC](rbac.yaml), Service metadata and
route approvals. It does not require modifying that API.

## Architecture

| Component | Responsibility |
| --- | --- |
| Five FastAPI apps | Own business logic and generate OpenAPI schemas. |
| Kubernetes Services | Provide stable internal names and request enrollment with annotations. |
| AutoKubeMCP controller | Watches approved names and grants short-lived per-Service leases. |
| Platform approvals | Bind namespace, Service, GET path and stable tool alias outside the apps. |
| Shared adapter | Compiles allowed GET operations to tools and translates MCP calls into HTTP. |
| Catalog and viewer | Show active bindings and inputs. They grant no access. |

The watcher and adapter share a Pod. Each approved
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

Only exact GET templates from the platform ConfigMap can become tools.
The adapter ignores operation IDs, OpenAPI server URLs and custom opt-in
extensions. It supports primitive query and path inputs. Duplicate aliases,
overlapping GET templates, missing approved routes and unsupported schemas
fail closed for the affected Service. Unlisted GETs and all writes are
excluded. The platform must review each GET for side effects.

### Policy updates and revocation

The deployment script applies the checked-in demo policy. To change only
the policy, edit [approvals.yaml](approvals.yaml) and apply it separately

```bash
"${LABCTL:-../labctl}" kubectl -n fastapi-mcp-demo apply -f - < approvals.yaml
```

The adapter reads a read-only directory mount with one key per Service.
Remove a rule to withdraw one tool, or use an empty routes array to
withdraw the Service. Policy changes are **eventually consistent**. Wait
for [Kubernetes volume projection](https://kubernetes.io/docs/concepts/configuration/configmap/#mounted-configmaps-are-updated-automatically)
and schema refresh, then verify the catalog and direct calls. The 12-second
watcher lease and schema expiry do not bound policy propagation. A kubelet
outage can leave an old policy mounted. Service opt-out is an independent
withdrawal mechanism. Requests already sent cannot be recalled. The
adapter rechecks the grant and policy before returning a result.

The demo assumes a trusted lab operator. The watcher Role grants no
ConfigMap writes and the adapter has no Kubernetes API token. Anyone
already able to modify the policy, adapter workload or source ConfigMap
can influence exposure. In production, restrict these writes to platform
owners through RBAC and admission controls. Keep API owners separate and
protect Service selectors and endpoints. Use a freshness check against
the authority if policy revocation must have a bounded deadline.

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
