# ![AI Ready Clusters](docs/banner.svg)

Connect an outside agent to Guitar Co, a fictional guitar shop on Kubernetes. Ask what’s in stock, then verify that the same agent cannot reserve a guitar.

[Outside agent](#start-here) · [Request path](#how-it-works) · [Storefront](#guitar-co) · [Operator walkthrough](#operator-walkthrough) · [Deployment](#deployment) · [Tests](#test-this-repo)

## Start here

**Live MCP endpoint** · `https://mcp.uklisty.dev/mcp` · Streamable HTTP

The endpoint accepts a short-lived bearer token from a privately enrolled read agent. Anyone can check the sign-in challenge. The MCP host has no public agent sign-up, browser login or renewal endpoint. The browser demo logins below grant no MCP access.

### 1. Check the endpoint and supply a read token

From a checkout on the client computer, use [uv](https://docs.astral.sh/uv/) with Python 3.12. No Kubernetes account is needed. The first command installs the Python client dependencies in uv’s cache.

```sh
uv run examples/outside-agent/check.py --anonymous
```

Expect **HTTP 401** and a Guitar Co bearer challenge. The check also validates both discovery documents if the server advertises them. Without an enrolled identity, stop here or try the [private lab](#test-this-repo). With one, have your credential provider inject a fresh 90-second Keycloak access token for audience `vmcp` into `GUITAR_MCP_TOKEN` for the Codex process. Keep the token out of prompts, URLs, shell history, project files and logs.

Register the URL once in a trusted Codex profile with the name `guitar` available. Codex saves the variable name. Only the second command needs the injected environment.

```sh
codex mcp add guitar --url https://mcp.uklisty.dev/mcp --bearer-token-env-var GUITAR_MCP_TOKEN
codex
```

### 2. Discover tools and read inventory

Ask Codex **“List the tools on guitar. Call inventory_items with no arguments and tell me the stock for GC-01.”**

The read identity sees `inventory_items`, `catalog_items`, `orders_status`, `payments_status`, `fulfillment_status` and `delivery_status`. Inventory returns six SKUs. In a verified Codex model turn, the tool returned 3 units of GC-01 and Codex reported 3. Check the current value on each run.

### 3. Check the denied write and quota

Run the [standalone MCP check](examples/outside-agent/check.py) with a fresh read token at the hidden terminal prompt. It checks discovery and inventory, then sends an inert direct request for the unlisted `inventory_reserve`. The server must return **403**. No reservation is created.

```sh
uv run examples/outside-agent/check.py
```

To include the quota test, run the following **instead**. It waits for a new minute before prompting. Use an idle test identity because this consumes its Catalog allowance.

```sh
uv run examples/outside-agent/check.py --quota
```

Three `catalog_items` calls succeed. Envoy limits the fourth downstream request. The MCP POST still returns **HTTP 200**, with `isError: true` and error `429` in the tool result. This limit applies to API calls, independently of connecting or listing tools.

### 4. Read again after expiry

**Today** the private issuer must supply another bearer. Start Codex again with the replacement injected and repeat the inventory read. The checker never stores or renews credentials.

**Browser sign-in is staged privately.** In the disposable lab, Codex and Keycloak completed browser sign-in with PKCE. The same Codex thread read inventory again after the first token expired, without another sign-in. A separate HTTPS preflight connected the dedicated reader realm to the running shop. Public browser sign-in and an independent off-network run are still pending. [See the verification record](examples/outside-agent/README.md).

Unattended agents need their own scoped workload identities and a trusted token provider. A human browser session or shared shop login cannot substitute for that setup.

## How it works

```mermaid
flowchart TD
    KC["Private Keycloak"] -->|"Short-lived read token"| C["Codex or MCP SDK"]
    C -->|"HTTPS · /mcp"| T["Cloudflare Tunnel"]
    T -->|"Verified origin TLS"| E["Envoy · agent token check"]
    E --> V["ToolHive vMCP · Cedar"]
    V <-->|"Exchange for API audience"| KC
    V --> A["Approved OpenAPI adapters"]
    A --> G["Private Envoy · API token and quota"]
    G --> Q["Rate Limit Service + Redis"]
    G --> F["Guitar Co · six FastAPI services"]
```

ToolHive vMCP evaluates Cedar at discovery and again on direct calls. The adapters translate [approved operations](stack/shop/approved.py) into HTTP requests. Keycloak exchanges the agent token for a `guitar-api` token. Private Envoy checks that token, applies quotas and removes the Authorization header before forwarding to FastAPI. ToolHive Registry stays private. Codex uses the configured URL and asks vMCP for its tools.

## Guitar Co

[Browse the collection](https://guitarco.uklisty.dev/) without signing in. The [employee entry](https://guitarco.uklisty.dev/employee) uses a separate Keycloak client. Catalog checks `CatalogEditors` for every name or price edit. Those edits are outside the agent tool set. The [public status viewer](https://toolhive.uklisty.dev/) reports readiness and cannot administer policy.

Catalog and Inventory supply the storefront. Orders, Payments, Fulfillment and Delivery complete a [simulated purchase](acceptance/README.md#where-a-request-goes) in the private lab. Each service owns its PostgreSQL data. Inventory commits a reservation and outgoing event together. Fulfillment deduplicates RabbitMQ deliveries by event ID. Delivery caches tracking in Redis.

## Directory and role demos

**Create a user, then give it a role.** These browser demos use the intentionally public fixture **`test`** / **`12345678`**. Each has its own permissions.

1. [Create a fictional user in LAM](https://ad.uklisty.dev/templates/login.php). Leave `test` selected and enter `12345678`. Follow step 1 below and keep the username.
2. [Assign the role in Keycloak](https://roles.uklisty.dev/admin/showroom/console/). Sign in as `test` with `12345678`. Under **Users**, search for the exact username. Allow a minute or two for the read-only directory import, then search again. Open **Groups → Join Group**, check **Showroom Viewers** and select **Join**. The next sign-in gets `showroom-viewer`. Choose **Leave** to revoke it. An existing token can remain valid for up to 75 seconds.

The role guest can only add or remove those eight directory users from **Showroom Viewers**. It cannot edit accounts, grant admin roles or give itself access. **Showroom** in LAM is a separate, optional AD group. Neither group grants MCP or Guitar Co editor access.

**Clean up** after testing. Leave **Showroom Viewers**, then delete only your own test record under **Users** in LAM. Reusing a deleted username does not restore its Keycloak role.

**Use fictional data and throwaway passwords only.** Everyone shares eight slots. Anyone with the demo login can create users, edit display names, delete records and change Showroom membership. There is no automatic reset. Records stay until a visitor deletes them or the owner resets the sandbox manually. The disposable lab has no durable backup. The sandbox allows six login attempts and 30 form submissions per minute across visitors. If you see HTTP 429, wait a minute.

The [separate local-account Keycloak console](https://keycloak.uklisty.dev/admin/console-lab/console/) returned HTTP 502 during the last check. It uses local demo accounts only. Use the role console above for Samba AD users. The console does not grant access to the Guitar Co editor.

**When available**, try the sign-in boundary with the intentionally public fixture `test` and password `12345678`. A successful login ends with **access denied**. This guest has no console permissions. It cannot see the Users list or edit the visitor. Editing the synthetic visitor requires a separate private administrator account.

## Operator walkthrough

**Try steps 1–2 and 8–10 in your browser.** Steps 3–4 use a private diagnostic client. Steps 5–7 show the private stock and weather fixture. The public Guitar Co tool names are listed in [Start here](#start-here). Creating a directory user grants neither agent access nor catalog editing rights.

The [acceptance test](#test-this-repo) creates its own fixtures. It does not install the LDAP Account Manager (LAM) registrar, Showroom realm, diagnostic callback or hosted status viewer. The clips omit credentials and show selected test output.

### 1. Create a synthetic user · [Public LAM sandbox](https://ad.uklisty.dev/templates/login.php)
![LAM New user form before and after filling the disposable shoptrial record](docs/steps/create.gif)

In **Users → New user**, pick an unused slot from `shoptrial` or `shopdemo1` through `shopdemo7`. Use that exact lowercase value for both the username and CN. Fill in fictional names, select **Set password** and save. Reopen the user to edit **Display name**.

### 2. Optionally assign the Showroom group · [Public LAM groups](https://ad.uklisty.dev/templates/lists/list.php?type=group)
![Selecting the test user and returning to the Showroom group with that member](docs/steps/member.gif)

Open **Showroom → Edit members**, add your user and save. This clip shows AD membership only. To grant the application role, use the [Keycloak role console](https://roles.uklisty.dev/admin/showroom/console/) as described in [Directory and role demos](#directory-and-role-demos). Keep the record until you finish testing.

### 3. Sign in with the Samba account · Private diagnostic client
![Federated login and successful return to the test callback with credential entry omitted](docs/steps/adlogin.gif)

Start the private browser client and sign in with the newly created user. The Showroom realm reads Samba AD over LDAPS. The callback validates the authorization response and exchanges the code using PKCE.

### 4. Inspect the group claim · Private test callback
![Expanding the verified group and the denied admin user-list result](docs/steps/claim.gif)

Open **Inspect verified claim**. AD owns Showroom membership and Keycloak maps it into the token. The callback checked the signature, issuer, audience and expiry. The user could not list admin users. The separate `showroom_roles` claim reflects Keycloak membership in **Showroom Viewers**. After testing, remove your memberships and delete your test user.

### 5. Review the [Cedar policy in Git](stack/chain/sidecar.py#L23-L33)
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

Enter Harbor in search. The original recording uses fixture stock. Shared demo edits can change names and prices.

### 10. Open [Harbor on the public shop](https://guitarco.uklisty.dev/guitars/GC-02)
![Opening Harbor from the results to see its price and inventory](docs/steps/open.gif)

Select the Harbor card. Check the SKU, price and available stock on the product page.

### 11. Use Employee sign-in · Private interactive shop
![Opening the employee entry from the phone-width header and reaching the signed-in editor](docs/steps/login.gif)

Switch to the private shop preview. Select **Employee sign-in → Sign in with Keycloak**. This focused recording uses a temporary Keycloak editor with CatalogEditors membership. An ordinary account received 403. The hosted [Employee sign-in](https://guitarco.uklisty.dev/employee) uses a separate demo realm and the shared browser fixture. Start with a fresh private window. Changes there are visible to other visitors. Use the private shop for the exercise below.

### 12. Save a catalog edit · Private interactive shop
![Changing Harbor to Harbor Studio and saving a price of 490.25 dollars](docs/steps/edit.gif)

Select GC-02. Record its original name and price, then change both and save. The check confirmed both the PostgreSQL row and the updated private product page.

### 13. Restore the fixture · Private interactive shop
![Restoring the name Harbor and its original 489 dollar price](docs/steps/restore.gif)

Restore the exact original values you recorded before editing. The clip shows Harbor and $489.00. This private check confirmed both original values in PostgreSQL.

## Deployment

**Build the private application bundle.** Use Python 3.12 with PyYAML 6.0.3 installed. Run this from the root of the checkout. Choose a new output directory.

```sh
./deploy --output ../guitar-release
```

`./deploy` renders the shop, data stores and a private ToolHive vMCP workload offline for review. It leaves clusters and public sites untouched. The [deployment guide](stack/README.md) covers the resources you supply separately, including isolation, credentials, Keycloak, Cedar policy and Envoy routing.

## Find the code

| Area | Entry points |
| --- | --- |
| Private application | [Deployment guide](stack/README.md), [FastAPI server](stack/shop/services.py), [order and payment rules](stack/shop/workflow.py), [PostgreSQL](stack/shop/storage.py) and [RabbitMQ events](stack/shop/events.py) |
| Storefront and employee editor | [Browser assets](stack/shop/web/), [web server](stack/shop/webapp.py) and [employee access](stack/shop/employee.py) |
| Private lab integrations | [Keycloak realm](stack/keycloak/realm.py), [grant broker](stack/chain/broker.py), [MCP and Cedar configuration](stack/shop/configure.py) and [Envoy routes](stack/shop/routing.py) |
| Tests | [Offline tests](acceptance/tests/), [baseline identity and quota checks](stack/chain/suite.py), [shop scenario](stack/shop/acceptance.py) and [browser checks](stack/shop/web_check.py) |
| Separately hosted demos | [Original read-only storefront deployment](acceptance/storefront/README.md) and [local-account console](acceptance/console/README.md) |

## Test this repo

Use a trusted, single-user Apple Silicon Mac with Git, Bash, curl, OpenSSL 3, uv and Lima with VZ support (tested with 2.3.1). Put `limactl` on your PATH. Allow 4 virtual CPUs, 4 GiB of guest RAM, an 18 GiB sparse disk and free loopback ports 19800–19809. The first run needs internet access for images, packages and Chromium.

From the repository root, run `./test-e2e`. The [acceptance runner](acceptance/test-e2e) uses the same shop workload manifests as the private bundle and adds disposable identity, gateway and test fixtures. See [what the test proves](#what-the-acceptance-test-proves).

The runner creates a private K3s VM with temporary credentials and leaves your Kubernetes context alone. Expect **PASS baseline and Guitar Co** and automatic VM cleanup. Failures exit nonzero. Keep local evidence and VM state private.

- **Fast check** with Python 3.10+ and PyYAML 6.0.3 from the repository root — `(cd acceptance && python3 -m unittest discover -s tests)`.
- **Interactive shop** — use `KEEP_LAB=1` on the initial run and follow the [loopback preview](acceptance/README.md#guitar-co) and [cleanup](acceptance/README.md#cleanup) instructions.
- **Browser options, versions and diagnostics** — see the [acceptance guide](acceptance/README.md).

## What the acceptance test proves

The runner first checks a small stock and weather fixture. After that passes it switches the same disposable cluster to Guitar Co. The public sites stay separate.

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

The test checks denied writes, invalid tokens and per-caller and shared quotas across two Envoy replicas. A single rate limit service uses a Redis store separate from the Delivery cache. The test covers Samba AD. Windows Server AD, high availability and offline installation remain untested.
