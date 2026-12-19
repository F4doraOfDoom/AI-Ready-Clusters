# AI Ready Clusters · Auto-Kube-MCP

Auto-Kube-MCP turns selected FastAPI operations into MCP tools. This repository also includes a separate end-to-end lab that tests who can use a tool, which service receives a call and how much each caller can consume.

[Open the illustrated operator walkthrough](#operator-walkthrough)

## Start here

[Open the public Keycloak demo console](https://keycloak.uklisty.dev/admin/console-lab/console/). This instance uses local demo accounts only. The Samba AD sign-in in the walkthrough uses a separate private realm. The console does not grant access to the Guitar Co editor.

**Try the sign-in boundary** with the intentionally public fixture `console-guest` and password `SignIn-Only-26`. A successful login ends with **access denied**. This guest has no console permissions. It cannot see the Users list or edit the visitor. The edit described below was tested with a separate, private administrator.

## Test this repo

The acceptance suite lives on this feature branch. To get it from a fresh checkout, run

```sh
git clone --branch feature/ai-ready-clusters-lab --single-branch https://github.com/F4doraOfDoom/AI-Ready-Clusters.git
cd AI-Ready-Clusters
```

On an Apple Silicon Mac with Lima 2.3.1, uv, OpenSSL 3, curl, Bash, four virtual CPUs and 4 GiB of guest RAM available, run

```sh
./test-e2e
```

The runner downloads a pinned Ubuntu image and starts a new K3s VM. It generates its own credentials and test certificates. It leaves the current Kubernetes context alone. Allow 18 GiB of sparse disk space, Internet access to public package and image registries and free loopback ports 19800–19809. See the [acceptance guide](acceptance/README.md) for browser options, timing, evidence and teardown.

## What the acceptance test proves

```mermaid
flowchart TD
    Browser["Browser · authorization code + PKCE"] --> KC["Keycloak"]
    KC -->|"Read-only LDAPS"| AD["Samba AD"]
    Browser -->|"Commission token"| Broker["Bounded grant broker"]
    Broker -->|"Fixed workload slot"| KC
    Broker -->|"90-second agent token"| Client["Python MCP client"]
    Client -->|"tools/list and tools/call"| V["ToolHive vMCP + Cedar"]
    V -->|"Standard token exchange"| KC
    V -->|"30-second target token"| Adapter["Approved HTTP operations"]
    Adapter -->|"Verified TLS"| EG["Envoy Gateway · two replicas"]
    EG --> RLS["Rate Limit Service + Redis"]
    EG --> API["Synthetic FastAPI backend"]
```

| Choice | Responsibility and reason | Limit |
| --- | --- | --- |
| Lima and K3s | Isolate Kubernetes, CRDs and generated identities on a disposable guest. | The runner targets Apple Silicon and needs network access for bootstrap. |
| Samba AD and Keycloak | Test read-only group federation, real browser login and audience-bound tokens. | No Windows Server or enterprise identity connection. |
| Local commissioning broker | Restrict a user to a preassigned agent slot and an allowed grant. | Volatile state, fixed pool and no persistent autonomous credential. |
| ToolHive vMCP and Cedar | Use one MCP URL with role-aware discovery and call checks. | ToolHive Registry, desktop and commercial management UI are separate products or components. |
| Keycloak standard token exchange | Preserve the subject while issuing a token just for the downstream service. | A revoked grant can leave an already issued token valid until expiry. |
| Envoy Gateway, Rate Limit Service and Redis | Check the target token and coordinate limits across replicas. | One Redis instance and one rate limit service. No availability guarantee. |
| Python and FastAPI | Return verifiable synthetic state and exercise a reversible write. | No real transaction, personal record or public endpoint. |

The acceptance fixture has a small explicit tool adapter. The original Service watcher and five-app OpenAPI example below are independently runnable. The lab does not require Cloudflare, a domain, or a remote account.

## Guitar Co

The default test runs the identity and quota checks first, then switches the disposable lab to a fictional guitar shop. Six Python FastAPI deployments expose standard OpenAPI documents. The platform selects exact operations at setup and builds one logical MCP backend per service. A single ToolHive vMCP connection gives every authenticated fixture user six reads. The reservation agent can change inventory, while only a designated human can capture a synthetic payment or dispatch an order.

```mermaid
flowchart LR
    Web[Storefront] --> Catalog
    Web --> Inventory
    V[One vMCP URL] --> A[OpenAPI adapter]
    A --> E[Envoy Gateway]
    E --> Orders
    E --> Inventory
    E --> Payments
    E --> Catalog
    E --> Fulfillment
    E --> Delivery
    Inventory -->|stock.reserved| MQ[RabbitMQ]
    MQ --> Fulfillment
    Payments --> MQ
    MQ --> Delivery
    Delivery --> Redis[Tracking cache]
```

Each service owns a distinct PostgreSQL database. RabbitMQ carries state changes so retries can be tested against one pick task. Delivery uses a separate Redis cache to protect quota counters from cache eviction. The storefront reads live data and supports search, saved items and stable detail URLs. The test client places the synthetic order. There is no checkout or real payment.

To keep the shop for browsing, run `KEEP_LAB=1 ./test-e2e`. Set STATE to the printed state directory and run `./acceptance/preview "$STATE"`. Open http://127.0.0.1:19809 on the same Mac. Stop the forward, then run `./acceptance/cleanup "$STATE"`.

### Optional read-only storefront

The [read-only origin guide](acceptance/storefront/README.md) describes a separately staged K3s release for browsing. Envoy Gateway terminates HTTPS and sends only exact GET routes to NGINX. The immutable snapshot uses the six original fixture records and illustrations. It omits employee authentication and has no connection to live stock, databases, MCP or the acceptance guest. The default test never publishes a site.

### Which demo am I opening?

| Entry point | What it reaches | What was checked |
|---|---|---|
| [Guitar Co](https://guitarco.uklisty.dev/) | Cloudflare Tunnel → Envoy Gateway → NGINX snapshot | HTTPS browsing, direct products and assets. Employee editing is absent. |
| [Keycloak demo](https://keycloak.uklisty.dev/) | Separate tunnel route → dedicated Envoy proxy → native Keycloak console | Synthetic local accounts only. The demo editor updated one visitor and restored it. Anonymous and ordinary writes returned 401 and 403. |
| Private interactive shop | Employee sign-in → Keycloak → FastAPI Catalog → PostgreSQL | The new header opened login at phone and desktop widths. A focused test with local Keycloak users verified the editor save and rollback and denied an ordinary user. The separate full lab uses Samba AD. |

The hosted shop, console and status page run independently of the disposable test. The console cannot edit the shop. See the [restricted console example](acceptance/console/README.md) for route and identity boundaries. LAM user provisioning remains private. The ToolHive guest page exposes only sampled synthetic status.

### Inside the FastAPI services

[services.create_app](acceptance/shop/services.py) wires one deployment to its [commands and subscriptions](acceptance/shop/workflow.py). PostgreSQL commits state and an outbox entry together. RabbitMQ may redeliver an event, so the receiving service records its ID before acknowledging it. [Follow a request through the code and run focused tests](acceptance/README.md#where-a-request-goes).

### Employee login

In the private interactive shop header, select **Employee sign-in** and sign in through Keycloak. The editor supports guitar names and USD prices. Casey belongs to the synthetic AD CatalogEditors group. Alice can operate the order workflow but cannot change prices. Shoppers can browse without signing in.

**Samba AD → Keycloak → employee portal → FastAPI Catalog → PostgreSQL.** The portal uses authorization code with PKCE. Catalog validates the signed employee token and editor role on every write, including direct requests. The role grants no agent tools. [Demo steps and trust boundaries](acceptance/README.md#employee-catalog-access).

Focused Chrome checks on the retained K3s guest verified login, a saved edit in PostgreSQL and the public product view, rollback, invalid fields and denied writes.

**Verification scope.** The clean staged package passed `LOCAL_CHROME=1 KEEP_LAB=1 ./test-e2e` on Apple Silicon in a new K3s guest. The first agent stock read returned 200. The individual and aggregate limits returned 429, and the expired token returned 401. Guitar Co passed the desktop and phone-width browser checks, employee edit and rollback, order workflow and agent renewal checks. The [quota RPC deadline](acceptance/README.md#quota-service-deadline) remains fail-closed. [See the checks and boundaries](acceptance/README.md#guitar-co).

## Operator walkthrough

These recordings follow a lab operator across **separate test identities**. Start with a disposable user in the private directory sandbox. The read-only agent and catalog editor already have their own grants. Creating a Samba account grants neither. Steps 8–10 have public browser links. The public Keycloak demo uses separate local accounts.

The full acceptance lab requires the prerequisites above. The private LAM registrar, Showroom test realm, diagnostic callback and status viewer were separate operator checks. Running the acceptance command does not create these extra interfaces. The recordings omit password entry, session details and access tokens. The terminal clips show selected lines from actual test output.

### 1. Create a synthetic user · Private LAM
![LAM New user form before and after filling the disposable shoptrial record](docs/steps/create.gif)

In LDAP Account Manager, open **Users → New user** in the dedicated Signup OU. Fill the synthetic name fields, set a unique test password and save. The registrar created the test record in Samba AD over LDAPS. The footage stops before password entry.

### 2. Assign the Showroom group · Private LAM
![Selecting the test user and returning to the Showroom group with that member](docs/steps/member.gif)

Open **Showroom → Edit members**, select the test user, add it and save. Reopen the group to verify membership. Showroom has no administrative rights.

### 3. Sign in with the Samba account · Private Keycloak
![Private realm login and successful return to the test callback with credential entry omitted](docs/steps/adlogin.gif)

Start the private browser client and sign in with the newly created user. The private realm uses read-only Samba federation. The callback validates the authorization response and exchanges the code using PKCE.

### 4. Inspect the group claim · Private test callback
![Expanding the verified group and the denied admin user-list result](docs/steps/claim.gif)

Open **Inspect verified claim** in the test callback. The test verified the signature, issuer, audience and expiry, then checked the Showroom claim. The admin user-list request returned 401. AD owns membership. Keycloak maps it into the token. No Keycloak admin role was granted. We removed the membership and deleted the disposable user after verification.

### 5. Review the [Cedar policy in Git](acceptance/chain/sidecar.py#L7-L11)
![The baseline policy generator open in Vim with its call_tool rule selected](docs/steps/cedar.gif)

In the baseline fixture, review the tool list and the condition for each permit rule. The write requires ChainWriters. Change policy through review and redeploy the fixture to apply it. The editor shows the policy source, and vMCP evaluates the generated rules.

### 6. Call an allowed read · Private ToolHive vMCP
![The read-only agent lists stock and weather tools and receives a successful stock read](docs/steps/read.gif)

Switch to the lab's read-only agent. Initialize MCP, list tools and call stock_read. The recorded call returned 200 and the test checked the actor and fixture data. Earlier attempts on this retained lab returned 500 intermittently. This clip shows the successful check and does not establish reliability.

### 7. Verify a denied write · Private ToolHive vMCP
![Direct stock_flag call by the same read-only identity rejected with HTTP 403](docs/steps/deny.gif)

Call stock_flag by its known name with the same identity. The tool was absent from discovery and the direct call returned 403. Hiding the tool alone would be insufficient.

### 8. Refresh the [public ToolHive status page](https://toolhive.uklisty.dev/)
![Custom ToolHive page refreshing its timestamp and showing two visible tools](docs/steps/status.gif)

Use the intentionally public demo username `status-guest` and password `TwoTools-Preview-26` in the browser prompt. Refresh to see the latest readiness result, tool count and UTC check time. A private test client samples vMCP `tools/list`. Its sample expires after three minutes.

The recording shows the private test. The public guest can only view status. This page cannot invoke tools, change permissions, edit Registry entries or administer ToolHive.

### 9. Search the [public Guitar Co collection](https://guitarco.uklisty.dev/)
![Filtering the six-guitar collection to Harbor](docs/steps/browse.gif)

Enter Harbor in search. The hosted snapshot is read-only and uses fixture stock.

### 10. Open [Harbor on the public shop](https://guitarco.uklisty.dev/guitars/GC-02)
![Opening Harbor from the results to see its price and inventory](docs/steps/open.gif)

Select the Harbor card. Check the SKU, price and available stock on the product page.

### 11. Use Employee sign-in · Private interactive shop
![Opening the employee entry from the phone-width header and reaching the signed-in editor](docs/steps/login.gif)

Switch to the private shop preview. Select **Employee sign-in → Sign in with Keycloak**. This focused recording uses a temporary Keycloak editor with CatalogEditors membership. An ordinary account received 403. The public snapshot has no employee entry.

### 12. Save a catalog edit · Private interactive shop
![Changing Harbor to Harbor Studio and saving a price of 490.25 dollars](docs/steps/edit.gif)

Select GC-02. Change the name and price, then save. The check confirmed both the PostgreSQL row and the updated private product page.

### 13. Restore the fixture · Private interactive shop
![Restoring the name Harbor and its original 489 dollar price](docs/steps/restore.gif)

Restore Harbor and $489.00, then save again. The test reread PostgreSQL to verify both original values. The hosted snapshot did not change.

## Original Service discovery example

**Zero FastAPI changes.** Keep your existing routes, decorators and OpenAPI
document. In Kubernetes, opt in the Service and approve specific GET paths
in a separate ConfigMap. One Codex connection discovers all six tools from
the five examples. Cold starts depend on image and package downloads.

## How it works

Five ordinary FastAPI apps share one MCP connection. The platform decides
which operations become tools. The apps keep serving HTTP as usual.

1. **Discover and approve.** In Kubernetes (K3s here), the Service owner sets
   `mcp.example.org/enabled=true`, `mcp.example.org/port=http` and
   `mcp.example.org/openapi-path=/openapi.json`. Our custom Auto-Kube-MCP
   operator runs as a watcher sidecar in the adapter Pod. It checks the
   Service and refreshes a short-lived grant. The adapter reads the separate
   `platform-approvals` ConfigMap, fetches FastAPI's OpenAPI document through
   the Service and turns matching GET routes into tools with typed inputs.
2. **Call a tool.** Codex connects to `/mcp` over Streamable HTTP. It discovers
   `inventory__get_item` with `tools/list`. When Codex sends `tools/call` with
   SKU `basil`, the adapter checks the active binding and sends
   `GET /items/basil` to the inventory Service. FastAPI returns the item and
   the adapter returns the result to Codex.
3. **Browse without calling.** The custom mobile page at `/` reads
   `GET /catalog` from the same live bindings. Once the watcher observes
   inventory opt-out, its tools disappear from discovery and the next catalog
   refresh. Calls using their old names fail. The other four apps stay available.

### What each component gives us

| Technology or component | What it gives us | What it does not do |
| --- | --- | --- |
| Kubernetes / K3s | Runs the Pods and provides stable Service names, annotations and watch events. | A Service annotation alone cannot approve a route. |
| FastAPI / OpenAPI | Runs business logic and describes routes and inputs automatically. | A documented GET is not automatically an MCP tool. |
| Custom Auto-Kube-MCP operator (`watcher.py`) | Turns Service opt-in and withdrawal into expiring grants for known Services in one namespace. | It cannot authorize a new path or discover arbitrary hosts. |
| Platform allowlist (`approvals.yaml`) | Binds an exact namespace, Service, GET path and stable tool alias independently of app code. | It does not check individual users or guarantee a GET is safe. |
| Shared MCP adapter (`adapter.py`, Python MCP SDK, Starlette and HTTPX) | Generates tools, checks current grants and policy, and translates calls into HTTP. | It does not proxy arbitrary URLs or aggregate native MCP servers. |
| Custom browser catalog (`catalog.html`) | Lets phone users search active tools and inspect inputs without an MCP client. | It cannot execute tools or grant access. |
| Codex | Uses one MCP connection for discovery and calls across all five apps. | It does not watch Kubernetes or decide which routes qualify. |
| ToolHive Registry — evaluated, not deployed | Could provide a directory of existing MCP servers. | It would not replace our annotated Service discovery, route approvals or live tool revocation. |
| agentgateway — evaluated, not deployed | Could translate OpenAPI operations into MCP tools. | Translation alone would not enforce this lab's Service grants and approval lifecycle. |
| External routing | An optional tunnel can transport traffic to an internal gateway. | No public route or identity service is provisioned by this repository. |

ToolHive Registry is one component of the broader ToolHive project. With one
MCP endpoint, we need to show the tools currently available inside that
endpoint. Reading the adapter's live state directly keeps the custom viewer
in sync without maintaining a separate server directory.

![Five unchanged FastAPI apps serve one MCP adapter. The watcher checks Service opt-in and the platform ConfigMap approves routes. Codex calls tools and browsers read the catalog.](architecture.svg)

The green arrows show client and HTTP traffic. The dashed blue arrows show
discovery and approval. A browser can see the same active tools as Codex
without invoking them. Neither discovery nor approval requires an Ingress.

[Why we chose this design](#why-we-chose-this-design)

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
git clone --branch feature/ai-ready-clusters-lab --single-branch https://github.com/F4doraOfDoom/AI-Ready-Clusters.git
cd AI-Ready-Clusters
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

## Why we chose this design

**Tested in the lab.** One Codex connection reached six tools across five
Services. With inventory opted out, calls using its old tool names failed
while the other four Services kept working. The comparisons below explain
our design choices. We did not benchmark the alternatives.

### Keep applications unchanged

- **K3s on Lima.** The existing Mac lab already provided Kubernetes watches,
  RBAC and Service DNS. Adding kind or minikube would mean managing a second
  cluster. The tradeoff is a quickstart tied to `labctl`. A disposable kind
  cluster would be useful for CI on machines without this lab.
- **FastAPI's standard OpenAPI document.** Per-app MCP SDKs or `x-mcp`
  markers would ask every API owner to change code or schema metadata.
  Reading the existing document lets us generate typed inputs centrally.
  The adapter supports only a narrow subset. An app-owned SDK makes sense
  for a multi-step task that one HTTP operation cannot express.
- **Service annotations.** A Service gives us a stable destination and a
  named port across Pod replacements. A Deployment describes replicas,
  while an Ingress can route to several backends and may be absent for
  internal APIs. We require a matching ClusterIP Service and leave traffic
  routing independent of enrollment.

### Control which tools can run

- **One watcher and an explicit GET allowlist.** Publishing the whole spec
  could expose writes or sensitive reads. Injecting a sidecar into every
  application Deployment would require workload rollouts. A watcher beside
  the adapter can withdraw a Service without touching its Pods. The platform
  must review each path, and mounted ConfigMap changes can take time to
  arrive. A strict revocation deadline would require fresher policy checks.
- **One shared MCP adapter.** Codex needs one URL. Separate runtimes offer
  isolation but would need aggregation. Sharing a live tool table keeps
  discovery and calls consistent, at the cost of a common failure point.
  [agentgateway's OpenAPI support](https://agentgateway.dev/docs/standalone/latest/integrations/mcp/servers/openapi/)
  could replace our translation code once integration tests show that
  route filtering, stable names and denial of withdrawn tools still hold.

### Let people browse safely

- **A mobile web catalog.** We need the current tools inside one endpoint.
  [ToolHive Registry](https://docs.stacklok.com/toolhive/guides-ui/registry)
  would help people find multiple MCP servers. The
  [ToolHive desktop UI](https://docs.stacklok.com/toolhive/guides-ui/)
  targets a different device. We maintain a small phone page that reads
  live bindings. If we add a registry later, the adapter still checks calls.
- **A separate loopback origin.** The adapter also serves `/mcp`. Forwarding
  it directly would give viewers a path to invoke tools. Outside this repo,
  the lab runs a filter that permits only `GET /` and filtered `GET /catalog`.
  We verified route and method denials. The extra forward needs supervision
  and a running Mac session.
- **External transport is optional.** A tunnel could avoid an inbound router port. A separately deployed private gateway would still need to enforce identity and route restrictions. The disposable runner stays local.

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

## Active bindings and examples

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

Traefik or Gateway API could handle routing separately from Service discovery.
See [AGENTS.md](AGENTS.md) for inspection, revocation tests and cleanup.
