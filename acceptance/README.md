# Disposable acceptance suite

For the retained product, use the [deployment guide](../stack/README.md). These commands run from the `acceptance/` directory and use a separate, disposable VM.

A disposable acceptance test for a person commissioning a limited agent. Everything runs locally using synthetic identities and data. No workplace account or cloud tenant is required.

## Quickstart

On Apple Silicon macOS install Lima with VZ support (tested 2.3.1), uv, curl, OpenSSL 3 and Bash. Put limactl on PATH. Allow four virtual CPUs, 4 GiB guest RAM, an 18 GiB sparse disk and free loopback ports 19800–19809. Use a clean writable directory and a trusted single-user machine. The script downloads the pinned Ubuntu image, K3s, gateway manifests, container images, Python packages and a headless Chromium build. Debian packages and pip dependencies inside Pods also need Internet access. This is an online bootstrap. It does not use a host kubecontext. There is no existing-cluster mode.

```sh
./test-e2e
```

For an installed stable Chrome use `LOCAL_CHROME=1 ./test-e2e`. The Makefile is optional. On a Mac without an accepted Xcode license, use the shell entry point directly. An agent asked to “test this repo” uses the same script. With PyYAML 6.0.3 installed, the separate offline smoke check is `python3 -m unittest discover -s tests`.

## Evidence and boundaries

The driver creates a random Lima VM and labels its test namespace. Each VM owns a single K3s cluster. Fixed object names are isolated by VM. The success criteria include a fresh interactive authorization code login, a role-restricted grant, known-name denials, real MCP list and call, an approved reversible write, a 429 on renewal and a shared cap. The expiry check deliberately waits for the JWT lifetime. Failure exits nonzero. The ignored evidence directory holds stage summaries and storefront screenshots. Logs can contain local state paths. Never share the Lima state directory.

1. Samba AD provides synthetic Alice, Bob and Casey. Keycloak validates the LDAPS certificate and uses a read-only, uncached directory connection. Playwright signs in with PKCE. No password grant is used.
2. The local broker validates the commission audience, browser client, issuer, signature, expiry and owner. Each user has a preassigned workload slot. The only possible grants are read access or the specific stock action for Alice with ChainWriters. An agent gets only an access token. It cannot register a client, see a secret, choose its subject or grant itself new roles. The test runner is a trusted provisioner. It supplies fixture secrets to the broker over a private pipe. No account has realm admin privileges.
3. The Python MCP SDK connects to ToolHive vMCP over Streamable HTTP. vMCP verifies its own audience. Platform Cedar rules enumerate every approved read tool and require ChainWriters for the stock flag. All signed-in synthetic humans can read. Tool visibility and direct invocation are tested separately.
4. ToolHive uses Keycloak standard OAuth token exchange. The exchanged token keeps the subject but targets greenhouse for 30 seconds. The loopback adapter can issue only the named operations. Its TLS client validates the generated Envoy certificate. Envoy validates the target JWT, replaces actor and subject headers and removes Authorization before FastAPI. The backend admits only the two gateway replicas by NetworkPolicy.
5. Global rate limits use Envoy Rate Limit Service and Redis. Three attempts per agent, eight per human and twelve in aggregate share a minute window across routes. Matched attempts count even if another limit rejects them. The aggregate test counts the rejected fourth agent request. The second agent encounters the aggregate cap before exceeding its own allowance.

The slot lasts for the commissioning token's lifetime. Broker revocation stops renewal. A previously issued JWT can survive revocation or group loss for up to 90 seconds, and a late renewal can outlive the grant. Existing exchanged tokens expire independently. This is a fixed synthetic pool with short-lived workload tokens, no autonomous long-lived credentials. The mapping assumes these exact three users and immutable usernames. Production needs durable owner binding, subject lifecycle controls, key rotation, network isolation resistant to untrusted pod creators, audit, resilient quotas and a real identity service. The development issuer and vMCP use HTTP only on pod loopback and local forwards. Do not expose the lab.

## Cleanup

By default the runner removes only the VM it generated and verifies the ownership marker and namespace label before teardown. KEEP_LAB=1 retains a test VM for diagnostics. This is for trusted local debugging only. Check the printed state directory and its owner file, use that directory's vm subdirectory as LIMA_HOME, and remove only that generated instance. The local Python environment and Lima download cache can be reused or discarded after the run. Never remove another VM or a shared GatewayClass.

To close a successful retained lab run `./cleanup "$STATE"` with STATE set to the exact printed folder. This checks both ownership markers. The generated VM contains disposable credentials, including its own SSH key material. Treat the state folder as sensitive and do not copy it into the repo.

The stock image can stall before the first SSH handshake. The runner retries the new guest once after 90 seconds only when its own Lima state shows an SSH wait, there is no SSH host record and no fixture has been installed. It never restarts an existing lab. Kubernetes may create the namespace's default service account asynchronously, so fixture setup waits for it.

The Apple Silicon profile uses K3s v1.37.4+k3s1, Ubuntu 26.04 ARM64, Samba AD DC 4.22.11 on Debian trixie, Keycloak 26.8.3, vMCP 0.81.0, Envoy Gateway 1.10.1, K3s Gateway API CRDs, Envoy 1.40.2, Envoy RLS a7a61514 and Redis 7.4.7. See [Lima](isolated.yaml), [packages](packages.sh), [Keycloak](../stack/keycloak/keycloak.yaml), [vMCP](../stack/vmcp.yaml) and [Envoy](../stack/envoy/install.py) for pins. PyPI transitive dependencies in the application container and Debian transitive dependencies are not fully locked. Future mirror snapshots may be needed when package versions rotate.

### Quota service deadline

[The gateway configuration](../stack/envoy/install.py) gives Envoy one second to obtain a quota decision. [Envoy Gateway v1.10.1 defaults to 20 ms](https://github.com/envoyproxy/gateway/blob/v1.10.1/api/v1alpha1/envoygateway_types.go). The limiter still fails closed. A missed decision returns 500, while a confirmed limit returns 429. Never automatically replay a failed call. Its quota may already have been counted.

A prior clean run returned 500 on the first agent stock read. Its disposable guest had already been removed, so the precise cause is unknown. On an isolated retained guest, delaying the quota Redis by 450 ms reproduced a 500 with both a rate-limit error and an upstream timeout. After increasing the deadline, the same delay passed and a 1.5-second delay still failed closed. This was a controlled read-only MCP probe. The one-command test does not inject delays.

Before quota assertions, the harness verifies wrong-audience and unauthorized requests directly against both Envoy pods, checks that an unrelated pod cannot reach FastAPI and requires a successful warm-up GET. It allows up to three warm-up attempts for transient 5xx responses. It then waits for the next quota minute and runs strict assertions without write retries. The workload used only for readiness has no write role.

## Guitar Co

For the separate read-only snapshot, see [read-only origin guide](storefront/README.md). It runs independently of the acceptance test and omits employee access.

The default command runs the original authorization test first. Only after that passes, the same disposable guest switches from the three baseline tools to Guitar Co. Use `BASELINE_ONLY=1 ./test-e2e` for the original fixture alone. A full pass ends with `PASS baseline and Guitar Co`.

Run `KEEP_LAB=1 ./test-e2e` to browse afterward. From this directory, set STATE to the printed state folder, run `./preview "$STATE"` and open http://127.0.0.1:19809 on that Mac. Stop the forward with Ctrl+C before `./cleanup "$STATE"`. Browser screenshots in evidence/ are local files. No phone access or public listener is configured.

Six independent Python FastAPI deployments share source and use separate PostgreSQL 17.12 databases with distinct logins. Setup verifies all six logins and all 30 cross-database denials. RabbitMQ 4.4.2 carries events between owners. A shared non-admin vhost identity simplifies this lab, so the broker cannot enforce per-producer ownership. Use separate producer and consumer identities before trusting publishers. Delivery caches tracking reads in Redis 8.4.10, separate from Envoy counters. PostgreSQL and RabbitMQ use persistent volume claims inside the disposable VM.

| System | Read | Approved writes and evidence |
| --- | --- | --- |
| Catalog | catalog_items | Publishes fixture prices to Orders. |
| Orders | orders_status | orders_create starts DEMO-1 for GC-01. |
| Inventory | inventory_items | inventory_reserve and inventory_release update available stock. |
| Fulfillment | fulfillment_status | Consumes stock.reserved twice with the same ID and creates one pick task. |
| Payments | payments_status | payments_authorize, payments_void, payments_capture and payments_refund exercise synthetic transitions. |
| Delivery | delivery_status | delivery_dispatch requires a ready shipment. Repeated tracking reads verify a cache hit. |

The browser reads two fixed projections for products and stock. It never calls the broker or writes orders. Playwright compares six cards with the live API at desktop and phone widths and checks navigation, search, filters and saved items. The MCP client matches the displayed SKU, checks stock moves from three to two, then verifies restoration. There is one fixed scenario per fresh VM, no card data, billing, external carriers or payment processor.

The platform reads each live OpenAPI document at setup. [approved.py](../stack/shop/approved.py) selects exact method and path pairs without app annotations. [configure.py](../stack/shop/configure.py) creates six independent Streamable HTTP bindings in one adapter process. This snapshot requires redeployment on change. The original dynamic Service watcher is a separate experiment. One vMCP endpoint aggregates these bindings. All authenticated fixture users and commissioned agents can use six reads. A reservation agent cannot capture or dispatch. A designated human can create, pay and dispatch. The gateway validates the exchanged guitar-api audience for the whole sandbox and applies route-specific claims. Catalog retains the original quota profile. Other services allow 12 attempts per agent, 24 per human and 40 total per minute. The shop checks a fourth catalog attempt after renewal and independent human and second-agent access. The earlier baseline checks the aggregate ceiling across both replicas.

Structured service logs carry correlation IDs across HTTP and event processing. Full tracing, resilience under store failure, production key rotation and real-world federation remain outside this test.

### Where a request goes

1. [workloads.sources and build_pod](../stack/shop/workloads.py) project the Python files into each pod. Uvicorn imports `services:app`. [create_app](../stack/shop/services.py) selects the routes for one system and owns the worker and the optional Delivery cache for that app lifetime. The workflow routes rely on the private Envoy and NetworkPolicy boundary. A caller-supplied actor header alone is unsafe outside this lab.
2. [workflow.SERVICES](../stack/shop/workflow.py) pairs each owner’s initial state and read view with its commands and event subscriptions. [approved.ops](../stack/shop/approved.py) separately controls what vMCP may publish. Inventory lists six SKUs but a reservation receipt describes only the fixture order.
3. [storage.load_for_update, save and enqueue](../stack/shop/storage.py) keep a state change and its outbox record in one PostgreSQL transaction. A successful request alone does not prove another service processed the event. [events.publish](../stack/shop/events.py) waits for RabbitMQ confirmation. A crash before the sent marker commits can cause a second delivery.
4. [events.receive](../stack/shop/events.py) acknowledges after [storage.consume](../stack/shop/storage.py) commits the inbox ID and projection. Repeating a reservation deliberately reuses an event ID. Fulfillment counts the replay without creating another task. This fixture assumes one order, trusted publishers and one worker per deployment. There is no poison-message quarantine or distributed transaction.
5. [employee.authorize and update](../stack/shop/employee.py) handle Catalog writes separately. The employee route is absent from the MCP bindings. Delivery uses a revision-specific cache key so a later committed projection cannot read an old tracking result.

For quick checks, run `python3 -m unittest discover -s tests` here with Python 3.10 or later and PyYAML 6.0.3. To test projected imports, operation shapes, worker lifetime and failure handling without starting K3s, run the following in `../stack/shop`. It downloads local Python dependencies if uncached.

```sh
uv run --no-project --python 3.12 --with fastapi==0.116.1 --with httpx==0.28.1 --with 'psycopg[binary]==3.2.13' --with pika==1.3.2 --with redis==6.4.0 --with 'pyjwt[crypto]==2.10.1' --with pyyaml==6.0.3 python runtime_check.py
```

## Employee catalog access

Run the retained preview described above. Select **Employee sign-in** in the header, then **Sign in with Keycloak**. The test signs in with the disposable AD credentials generated in the ad-test namespace. Authorized lab operators can use their private Kubernetes secret viewer for the matching entry in ad-users. Never paste credentials into chat, files or logs. The automated test needs no manual credentials.

1. Sign in as Casey (username `casey`), who belongs to CatalogEditors. Choose a guitar, change its display name and USD price, and select **Save changes**. Reopen its product page to verify. Leave editor drops the local token. Each new login prompts for authentication.
2. Alice has workflow privileges but lacks CatalogEditors. Signing in as `alice` shows a denial and a direct PATCH also fails. Shoppers can browse and use saved items without signing in.
3. The automated test edits GC-02, checks the actual PostgreSQL row and anonymous product page, then restores both original fields. It also checks bad input, forged actor headers, unauthenticated direct Catalog access and non-editor requests. Use a fresh disposable fixture for tests and avoid editing during a test run.

The employee client is a public Keycloak authorization-code client with required S256 PKCE and one exact loopback callback. The browser checks state, issuer and nonce. It keeps the access token in memory and sends it explicitly as a bearer token. There is no ambient employee session cookie or refresh flow. The relay requires the configured Origin for PATCH and forwards only to the fixed Catalog route. FastAPI checks the RS256 signature, issuer, expiry, token type, catalog-edit audience, employee client and signed CatalogEditors membership on every edit. Case-sensitive group membership comes from read-only AD federation. The editor role is independent of ChainWriters. No employee operation is in the MCP allowlist.

Catalog validates exact fields and integer cents ($0.01–$99,999.99), locks the row and commits to PostgreSQL. Storefront reads use no-store. A GC-01 price change also queues a catalog.listed event for the Orders projection. Delivery Redis contains no product data. This single-user demo uses last-save-wins and a 90-second token. Removal from a group does not invalidate an issued JWT immediately. The public signing keys are projected at deployment. Refresh the snapshot after issuer key rotation. Both HTTP listeners are for trusted local loopback only. Remote deployment would need TLS, protected issuer routing and key refresh.
