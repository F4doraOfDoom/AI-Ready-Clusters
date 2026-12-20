# ![AI Ready Clusters](docs/banner.svg)

Guitar Co is a fictional guitar shop with a browser storefront and six FastAPI services that run on Kubernetes.

[Deployment guide](stack/README.md) · [Operator walkthrough](#operator-walkthrough) · [How it works](#how-it-works) · [Find the code](#find-the-code) · [Test this repo](#test-this-repo)

## Start here

**Build the private application bundle.** Use Python 3.12 with PyYAML 6.0.3 installed. Run this from the root of the checkout. Choose a new output directory.

```sh
./deploy --output ../guitar-release
```

`./deploy` renders the shop, data stores and a private ToolHive vMCP workload offline for review. It leaves clusters and public sites untouched. The [deployment guide](stack/README.md) covers the resources you supply separately, including isolation, credentials, Keycloak, Cedar policy and Envoy routing.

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

### 5. Review Cedar permissions
![The baseline policy generator open in Vim with its call_tool rule selected](docs/steps/cedar.gif)

**Baseline fixture (shown above):** The [baseline Cedar generator](stack/chain/sidecar.py#L23-L33) lists the original test tools. Its stock write requires `ChainWriters`.

**Guitar Co:** Edit the [Cedar permissions JSON](stack/shop/cedar-permissions.json), one entry per tool. Follow the [policy change workflow](stack/README.md#edit-mcp-permissions) to test and review the generated rules before rollout. ToolHive vMCP evaluates the generated Cedar policies.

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

## Guitar Co

The storefront combines product details from Catalog with stock counts from Inventory. Orders, Payments, Fulfillment and Delivery handle the rest of a fictional purchase. Payments are simulated. The [workflow guide](acceptance/README.md#where-a-request-goes) follows one order through the six services.

## How it works

Each service owns its PostgreSQL data. A stock reservation and its outgoing event commit together. RabbitMQ delivers that event to Fulfillment, which uses the event ID to avoid creating a second pick task on redelivery. Delivery caches tracking results in Redis.

The private lab connects two separately authorized paths to the shop.

- **MCP clients** use one ToolHive vMCP endpoint. Setup reads six OpenAPI schemas and builds tools from the [approved operations](stack/shop/approved.py). Cedar controls which tools a caller can discover and invoke. Envoy Gateway checks the exchanged token before forwarding the request.
- **Employees** sign in with Keycloak to [edit the catalog](acceptance/README.md#employee-catalog-access). Catalog checks for `CatalogEditors` on every edit. Employee edits are excluded from the MCP allowlist.

## Find the code

| Area | Entry points |
| --- | --- |
| Private application | [Deployment guide](stack/README.md), [FastAPI server](stack/shop/services.py), [order and payment rules](stack/shop/workflow.py), [PostgreSQL](stack/shop/storage.py) and [RabbitMQ events](stack/shop/events.py) |
| Storefront and employee editor | [Browser assets](stack/shop/web/), [web server](stack/shop/webapp.py) and [employee access](stack/shop/employee.py) |
| Private lab integrations | [Keycloak realm](stack/keycloak/realm.py), [grant broker](stack/chain/broker.py), [MCP and Cedar configuration](stack/shop/configure.py) and [Envoy routes](stack/shop/routing.py) |
| Tests | [Offline tests](acceptance/tests/), [baseline identity and quota checks](stack/chain/suite.py), [shop scenario](stack/shop/acceptance.py) and [browser checks](stack/shop/web_check.py) |
| Separately hosted demos | [Read-only storefront](acceptance/storefront/README.md) and [local-account console](acceptance/console/README.md) |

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
