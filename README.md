# ![AI Ready Clusters](docs/banner.svg)

Guitar Co is a fictional guitar shop for testing how people and AI agents use six FastAPI services through Kubernetes, Keycloak and MCP.

[Operator walkthrough](#operator-walkthrough) · [Test and setup](#test-this-repo) · [Find the code](#find-the-code) · [Architecture](#what-the-acceptance-test-proves) · [Service discovery example](#how-it-works)

## Start here

[Browse Guitar Co](https://guitarco.uklisty.dev/) without signing in. The public shop is a **read-only snapshot**. The [private lab](#test-this-repo) runs the full order workflow and employee editor with its own synthetic accounts.

**Create a user, then give it a role.** The four public sign-in demos share the intentionally public login **`test`** / **`12345678`**. Each has its own permissions.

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

### 5. Review the [Cedar policy in Git](acceptance/chain/sidecar.py#L7-L11)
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

The public status page cannot run tools, change permissions or administer ToolHive Registry.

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

## Find the code

The `acceptance/` directory contains both the application and the machinery that runs it. Start with the code for the part you want to change.

| Area | Entry points |
| --- | --- |
| Guitar Co application | [FastAPI server](acceptance/shop/services.py), [order and payment rules](acceptance/shop/workflow.py), [PostgreSQL](acceptance/shop/storage.py) and [RabbitMQ events](acceptance/shop/events.py) |
| Storefront and employee editor | [Browser assets](acceptance/shop/web/), [web server](acceptance/shop/webapp.py) and [employee access](acceptance/shop/employee.py) |
| Identity and tools | [Keycloak realm](acceptance/keycloak/realm.py), [grant broker](acceptance/chain/broker.py), [approved shop operations](acceptance/shop/approved.py) and [MCP and Cedar configuration](acceptance/shop/configure.py) |
| Tests | [Offline tests](acceptance/tests/), [baseline identity and quota checks](acceptance/chain/suite.py), [shop scenario](acceptance/shop/acceptance.py) and [browser checks](acceptance/shop/web_check.py) |
| Optional deployments | [Read-only storefront](acceptance/storefront/README.md), [local-account console](acceptance/console/README.md) and [Auto-Kube-MCP discovery](examples/auto-kube-mcp/README.md) |

## What the acceptance test proves

The [runner](acceptance/test-e2e) first checks a small stock and weather fixture. After that passes it switches the same disposable cluster to Guitar Co. The public sites stay separate.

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

The [Auto-Kube-MCP example](examples/auto-kube-mcp/README.md) shows automatic Service discovery in isolation. A watcher reads opt-in annotations and an adapter publishes only approved GET routes from five FastAPI apps. Guitar Co builds its own tool list from six OpenAPI schemas and an explicit operation list during setup. Running `./test-e2e` does not require the example.
