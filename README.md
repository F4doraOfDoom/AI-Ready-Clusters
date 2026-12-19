# ![AI Ready Clusters](docs/banner.svg)

Auto-Kube-MCP turns approved FastAPI routes into MCP tools. The Kubernetes lab tests who can call them and how rate limits apply.

[Operator walkthrough](#operator-walkthrough) · [Test and setup](#test-this-repo) · [Grafana traces](#guitar-co-tracing) · [Lab architecture](#what-the-acceptance-test-proves) · [Service discovery](#how-it-works)

## Start here

**Create a user, then give it a role.** All four public demos use **`test`** / **`12345678`**. Each has its own permissions. Guitar Co browsing needs no login.

1. [Create a fictional user in LAM](https://ad.uklisty.dev/templates/login.php). Leave `test` selected and enter `12345678`. Follow step 1 below and keep the username.
2. [Assign the role in Keycloak](https://roles.uklisty.dev/admin/showroom/console/). Sign in as `test` with `12345678`. Under **Users**, search for the exact username. Allow a minute or two for the read-only directory import, then search again. Open **Groups → Join Group**, check **Showroom Viewers** and select **Join**. The next sign-in gets `showroom-viewer`. Choose **Leave** to revoke it. An existing token can remain valid for up to 75 seconds.

The role guest can only add or remove those eight directory users from **Showroom Viewers**. It cannot edit accounts, grant admin roles or give itself access. **Showroom** in LAM is a separate, optional AD group. Neither group grants MCP or Guitar Co editor access.

**Clean up** after testing. Leave **Showroom Viewers**, then delete only your own test record under **Users** in LAM. Reusing a deleted username does not restore its Keycloak role.

**Use fictional data and throwaway passwords only.** Everyone shares eight slots. Anyone with the demo login can create users, edit display names, delete records and change Showroom membership. There is no automatic reset. Records stay until a visitor deletes them or the owner resets the sandbox manually. The disposable lab has no durable backup. The sandbox allows six login attempts and 30 form submissions per minute across visitors. If you see HTTP 429, wait a minute.

[Separate local-account Keycloak console](https://keycloak.uklisty.dev/admin/console-lab/console/). This instance uses local demo accounts only. Use the role console above for Samba AD users. The console does not grant access to the Guitar Co editor.

**Try the sign-in boundary** with the intentionally public fixture `test` and password `12345678`. A successful login ends with **access denied**. This guest has no console permissions. It cannot see the Users list or edit the visitor. Editing the synthetic visitor requires a separate private administrator account.

## Operator walkthrough

**Try steps 1–2 and 8–10 in your browser.** Steps 3–4 use a private diagnostic client. Other private labs have separate identities. Creating a directory user grants neither agent access nor catalog editing rights.

The [acceptance test](#test-this-repo) creates its own fixtures. It does not install the LDAP Account Manager (LAM) registrar, Showroom realm, diagnostic callback or hosted status viewer. The clips omit credentials and show selected test output.

### 1. Create a synthetic user · [Public LAM sandbox](https://ad.uklisty.dev/templates/login.php)
![LAM New user form before and after filling the disposable shoptrial record](docs/steps/create.gif)

In **Users → New user**, pick an unused slot from `shoptrial` or `shopdemo1` through `shopdemo7`. Use that exact lowercase value for both the username and CN. Fill in fictional names, select **Set password** and save. Reopen the user to edit **Display name**.

### 2. Optionally assign the Showroom group · [Public LAM groups](https://ad.uklisty.dev/templates/lists/list.php?type=group)
![Selecting the test user and returning to the Showroom group with that member](docs/steps/member.gif)

Open **Showroom → Edit members**, add your user and save. This clip shows AD membership only. To grant the application role, use the [Keycloak role console](https://roles.uklisty.dev/admin/showroom/console/) as described in [Start here](#start-here). Keep the record until you finish testing.

### 3. Sign in with the Samba account · Private diagnostic client
![Federated login and successful return to the test callback with credential entry omitted](docs/steps/adlogin.gif)

Start the private browser client and sign in with the newly created user. The Showroom realm reads Samba AD over LDAPS. The callback validates the authorization response and exchanges the code using PKCE.

### 4. Inspect the group claim · Private test callback
![Expanding the verified group and the denied admin user-list result](docs/steps/claim.gif)

Open **Inspect verified claim**. AD owns Showroom membership and Keycloak maps it into the token. The callback checked the signature, issuer, audience and expiry. The user could not list admin users. The separate `showroom_roles` claim reflects Keycloak membership in **Showroom Viewers**. After testing, remove your memberships and delete your test user.

### 5. Review the [Cedar policy in Git](acceptance/chain/sidecar.py#L13-L17)
![The baseline policy generator open in Vim with its call_tool rule selected](docs/steps/cedar.gif)

In the baseline fixture, review the tool list and the condition for each permit rule. The write requires ChainWriters. Change policy through review and redeploy the fixture to apply it. The editor shows the policy source, and vMCP evaluates the generated rules.

### 6. Call an allowed read · Private ToolHive vMCP
![The read-only agent lists stock and weather tools and receives a successful stock read](docs/steps/read.gif)

As the read-only agent, list tools and call `stock_read`. The recorded check verified the actor and stock data. See the [quota timeout notes](acceptance/README.md#quota-service-deadline) for the limits of this check.

### 7. Verify a denied write · Private ToolHive vMCP
![Direct stock_flag call by the same read-only identity rejected with HTTP 403](docs/steps/deny.gif)

Call `stock_flag` directly as the same agent. It is missing from the tool list and the call returns 403.

### 8. Refresh the [public ToolHive status page](https://toolhive.uklisty.dev/)
![Custom ToolHive page refreshing its timestamp and showing two visible tools](docs/steps/status.gif)

Use the intentionally public demo username `test` and password `12345678` in the browser prompt. The clip shows the earlier private preview. Refresh the public page to see the latest readiness result, tool count and UTC check time. A private test client samples vMCP `tools/list`. Its sample expires after three minutes.

The clip shows the private check. The public status page cannot run tools, change permissions or administer ToolHive Registry.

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

## Test this repo

Use a trusted, single-user Apple Silicon Mac with Git, Bash, curl, OpenSSL 3, uv and Lima with VZ support (tested with 2.3.1). Put `limactl` on your PATH. Allow 4 virtual CPUs, 4 GiB of guest RAM, an 18 GiB sparse disk and free loopback ports 19800–19809. The first run needs internet access for images, packages and Chromium.

```sh
git clone https://github.com/F4doraOfDoom/AI-Ready-Clusters.git
cd AI-Ready-Clusters
./test-e2e
```

The runner creates a private K3s VM with temporary credentials and leaves your Kubernetes context alone. Expect **PASS baseline and Guitar Co** and automatic VM cleanup. Failures exit nonzero. Keep local evidence and VM state private.

- **Fast check** with Python 3.10+ from the repository root — `(cd acceptance && python3 -m unittest discover -s tests)`.
- **Interactive shop** — use `KEEP_LAB=1` on the initial run and follow the [loopback preview](acceptance/README.md#guitar-co) and [cleanup](acceptance/README.md#cleanup) instructions.
- **Browser options, versions and diagnostics** — see the [acceptance guide](acceptance/README.md).

## Guitar Co tracing

**Private preview.** The three recordings below come from a real local Grafana Viewer session with synthetic requests. The public storefront is a static snapshot. No hosted Grafana or public trace login is available. The six-service K3s rollout and its Cilium checks still need a fresh VM.

**Enable tracing for one fresh cluster** with `ARC_TRACING=1 KEEP_LAB=1 ./test-e2e` from this branch. Follow the [test prerequisites](#test-this-repo) and add Helm 3, Chrome, **7 GiB of available guest RAM** and a 24 GiB sparse disk. The runner refuses elevated Mac memory pressure. Follow the [private viewer and cleanup steps](acceptance/tracing/README.md#open-the-viewer-and-roll-back) after a passing run. Omit `ARC_TRACING` to keep the original profile.

K3s starts with Cilium and Hubble. Kubernetes admission selects six FastAPI containers for OpenTelemetry Python instrumentation. The platform also configures native tracing in Keycloak, ToolHive vMCP and Envoy Gateway. The OpenTelemetry Collector filters OTLP spans before sending them to Tempo. Grafana reads Tempo through a private data source. Only [Inventory’s reservation decision](acceptance/shop/workflow.py#L108) adds a business span. Other services, deployment templates and Dockerfiles stay unchanged.

### 1. Find a reservation in Grafana · Local recording
![Grafana Viewer opening the trace ID for a Guitar Co POST /reserve request](docs/tracing/find.gif)

Open **Guitar Co traces**. Choose a `POST /reserve` trace ID and **View this trace**. The detail dashboard shows the HTTP request and its child. Trace IDs change each run.

### 2. Inspect Inventory’s decision · Local recording
![Expanding inventory.reserve to read the reserved outcome and then opening the HTTP parent for its correlation ID](docs/tracing/reserve.gif)

Select **inventory.reserve**. Its `inventory.outcome` is `reserved`, `replay` or `conflict`. It records the decision before commit. Open **POST /reserve** to find the Inventory-side `correlation_id`.

### 3. Follow the delivery to Fulfillment · Local recording
![Matching the HTTP correlation ID to the RabbitMQ conversation ID on a Fulfillment consumer span](docs/tracing/rabbit.gif)

Use **Back to traces**. Open a matching `rabbitmq.publish` trace and select **rabbitmq.receive**. Compare `messaging.conversation_id` with the HTTP UUID, ignoring hyphens. The outbox stores the UUID but drops the W3C parent. Pika starts a new trace at publication and carries it to the consumer. Both deliveries reused the event ID. Fulfillment created one pick.

**What ran locally** · Six FastAPI apps emitted server spans for denied requests with Python startup injection. The recorded reservation and replay used Uvicorn, a SQLite test adapter, RabbitMQ 4.4.2, OpenTelemetry Collector 0.164.0, Tempo 3.1.2 and Grafana 13.2.3. [Reproduction, version differences and gaps](acceptance/tracing/README.md) cover PostgreSQL, the MCP relay, Hubble and the unverified cluster path.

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

The broker limits each synthetic user to a preassigned agent and permitted grants. ToolHive vMCP applies Cedar to discovery and direct calls. Keycloak exchanges the agent token for a short-lived token scoped to the backend. A grant change may leave issued tokens valid until expiry.

The test checks denied writes, invalid tokens and per-caller and shared quotas across two Envoy replicas. It uses Samba AD and a single rate limit service and Redis store for quotas. It does not test Windows Server AD, high availability or offline installation.

## Guitar Co

Six FastAPI services share a fictional order ID. Each owns its PostgreSQL state. RabbitMQ carries events between services and a separate Redis cache serves delivery status. The [workflow guide](acceptance/README.md#where-a-request-goes) explains duplicate delivery and the single-order fixture. Payments are simulated.

The private [employee editor](acceptance/README.md#employee-catalog-access) requires a Keycloak token with `CatalogEditors`. Catalog checks every edit. The MCP allowlist excludes employee edits. The [public storefront](acceptance/storefront/README.md) serves a separate read-only snapshot and the [demo console](acceptance/console/README.md) uses local accounts.

## How it works

The [optional Service discovery lab](architecture.svg) runs separately from the acceptance test, which has its own explicit adapter. In this lab, a watcher tracks five named Services. The [weather Service](weather-service.yaml) opts in with port `http` and path `/openapi.json`. The adapter matches `GET /forecast` against [platform approvals](approvals.yaml) and publishes `weather__forecast` without changing FastAPI code.

Only reviewed GET routes with supported inputs qualify. Review each for side effects. Register new Services in [policy](policy.py) and [RBAC](rbac.yaml). The watcher restricts destinations and rejects redirects. This example lacks per-user authorization, application TLS and enforced egress isolation. Keep it private.

### Run on the local K3s lab

Follow the [setup, tests and cleanup](AGENTS.md#optional-auto-kube-mcp-experiment) for an existing disposable Lima K3s lab with an external `labctl` wrapper. Expect five Services and six tools. With the loopback forward running, optionally register a persistent Codex connection under an unused name.

```sh
codex mcp add autokube --url http://127.0.0.1:18765/mcp
```

For a read-only phone preview, keep the forward open and run `python3 preview.py <Mac-Wi-Fi-IPv4>` with your private Wi-Fi address. Open the temporary link on the same /24. Use synthetic data on a trusted network only. The link uses plain HTTP. Never expose MCP or Kubernetes on the LAN.

### Policy updates and revocation

To restore the demo policy after an interrupted approval test, run this from the repository root with `LABCTL` pointing at the disposable lab wrapper.

```sh
"${LABCTL:-../labctl}" kubectl -n fastapi-mcp-demo apply -f - < approvals.yaml
```

Wait for ConfigMap projection and schema refresh before running `./test.sh` to verify restoration. An unhealthy kubelet can leave old approvals mounted. After withdrawing a rule, verify both the tool list and a direct call by its old name. In-flight requests cannot be recalled.
