# Guitar Co private deployment

Guitar Co consists of six FastAPI services, a browser storefront, PostgreSQL, RabbitMQ, a Delivery cache and a private MCP runtime. The default release builder needs only the root `deploy` script and `stack/`. It does not create a VM, pick a Kubernetes context or run an order.

**Current status.** The offline bundle is ready for platform review. A retained installation and restart recovery still need verification. No identity, isolation, credential or public routing changes are part of this bundle.

## Build a release

Use Python 3.12 and PyYAML 6.0.3. For example, from the repository root with uv installed, use a new private directory outside the checkout.

```sh
uv venv --python 3.12 ../guitar-build
. ../guitar-build/bin/activate
uv pip install PyYAML==6.0.3
./deploy --output ../guitar-release
(cd ../guitar-release && shasum -a 256 -c SHA256SUMS)
```

Only dependency installation needs a package source. Rendering works offline and refuses to overwrite an existing release. Keep old bundles for rollback. The release contains code, public image digests and references to platform inputs. Do not add credentials to the files.

## Before installing anything

Use a dedicated single-node K3s environment with local-path storage and enforced NetworkPolicy. The retained application uses **guitar-shop** and **guitar-data**. Both must be reserved for this release. Never reuse a namespace, database, identity or PVC from the disposable tests. A conflicting name, missing isolation rule or failed admission check stops installation.

**ClusterIP alone allows other pods to reach the shop.** The release does not install NetworkPolicies, accounts, RBAC, Secrets, Gateway routes or an issuer. The workflow APIs trust the verified actor header on POST. Without the platform controls below, another pod could impersonate a caller. The lab's same-namespace policies cannot simply be copied to the retained namespaces.

- Require default-deny isolation in both namespaces before any workload starts. Permit DNS and specific dependencies only. Keep the storefront on loopback. It needs Catalog and Inventory projections on 8088 and, only for employee use, Catalog on 8000. The employee relay uses a fixed path. NetworkPolicy alone cannot restrict a URL path.
- Only the approved Envoy data plane should reach workflow APIs on 8000. Require exact operations, verified JWT claims, replacement of caller-supplied actor headers, audience checks and shared rate limits. Separate cross-namespace routing and permissions require review.
- Limit PostgreSQL 5432 and RabbitMQ 5672 to the six API pods and Redis 6379 to Delivery. Permit the installer to use only an approved package source. Validate the available Pod Security profile before rollout. The existing pip installer runs as the image default user and the application pods lack an explicit seccomp profile. Restricted admission needs a reviewed change to those templates. Do not relax enforcement.
- Require backups of durable data and the corresponding private bootstrap material. Confirm a restore in isolation. Reserve disk beyond PVC sizes for images, WAL, broker overhead and backups. A local-path claim is tied to one node. It does not survive loss of the VM disk.

### Platform inputs

| Namespace | Existing resource | Required contract |
| --- | --- | --- |
| guitar-data | Secret `postgres-bootstrap` | `admin` and `bootstrap.sql` for an empty PGDATA. One database and limited login per service, named after its system. Deny cross-database connections. |
| guitar-data | Secret `rabbitmq-bootstrap` | `definitions.json` and `rabbitmq.conf` importing the guitar vhost and restricted non-admin identity. The demo trusts all six publishers. |
| guitar-data | Secret `redis-bootstrap` | `redis.conf` with authentication, bounded disposable cache and no quota state. |
| guitar-shop | Six Secrets named `guitar-<system>` | Matching `DATABASE_URL` and `AMQP_URL`. Delivery alone also needs `REDIS_URL`. No database administrator credentials in apps. |
| guitar-shop | Employee and MCP inputs | Provide only for the approved integrations below. Keep these credentials separate from public demo accounts. |

[The lab bootstrap](shop/infra.py) documents the exact store formats. Its CLI targets disposable guests only. Never run it to initialize retained data. Changing a Secret alone will not rotate passwords in an initialized store.

## Rollout order

After the platform owner has verified the target, capacity, backups, isolation and credentials, review and apply **one file at a time** with that cluster's authorized deployment tooling. Do not apply the entire directory.

| Stage | Wait for this before advancing | Requests / limits for memory |
| --- | --- | --- |
| `01-stores.yaml` | Three StatefulSets ready, PostgreSQL and RabbitMQ claims bound, six database logins isolated, broker and cache authentication verified | 200 / 612 MiB |
| `02-dependencies.yaml` | `guitar-deps` Job complete. All apps mount its 320 MiB claim read-only. Do not rerun pip against a populated or in-use volume. | 128 / 512 MiB during setup |
| `03-shop.yaml` | All six API Deployments and guitar-web ready. Check the storefront via the local forward below. | 391 / 1,070 MiB |
| `04-mcp.yaml` | Only after issuer, exchange, policy, CA and gateway are ready. Verify an authenticated tool list, permitted read and denied operation. | 148 / 372 MiB |

The 11 steady pods request **739 MiB and 385 millicores** after defaulting omitted requests to limits. Memory limits total **2,054 MiB**. These are specifications, not usage measurements. Budget separately for K3s, the operating system, Keycloak and its database, directory, Envoy, quota service, quota Redis, DNS and safety margin. The single-node RWO claims request 1 GiB for PostgreSQL, 512 MiB for RabbitMQ and 320 MiB for Python packages. Delivery's cache can be rebuilt. Package downloads and transitive versions still need a source at install time.

### Private identity and MCP

- Employee login uses Keycloak at `http://127.0.0.1:19804/realms/chain`, the exact callback `http://127.0.0.1:19809/employee` and PKCE. Catalog validates the signature against `employee-trust` ConfigMap key `keys.json`, audience `catalog-edit`, client `employee` and `CatalogEditors`. Without trust, edits fail closed. Use only approved local test identities. Refresh trust on rotation.
- Collect one reviewed OpenAPI JSON file per running service outside the checkout. Name the files `catalog.json`, `inventory.json`, `orders.json`, `payments.json`, `fulfillment.json` and `delivery.json`. Run `python3 stack/shop/bindings.py ../schemas > ../bindings.json` against that directory. Use the result only after a successful exit and review. Preserve file order. [The compiler](shop/bindings.py) checks [six reads and eight writes](shop/approved.py) against the schemas. No employee edits, health endpoints or caller-selected paths are eligible.
- Supply ConfigMap `chain-config` with reviewed `bindings.json` and `config.yaml`, ConfigMap `chain-ca` with `ca.crt` and Secret `chain-clients` with key `vmcp`. Require trusted issuer and JWKS, audience `vmcp`, deny-by-default ToolHive vMCP aggregation, Cedar authorization and token exchange for audience `guitar-api`. Use the rendered `cedar-policies.json` array as `incomingAuth.authz.policies` in that reviewed configuration. The [lab generator](shop/configure.py) consumes the same permission source directly. Never install the raw `stack/config.yaml` pilot template.
- The [translator](shop/translate.py) listens on pod loopback ports 8100–8105 in the compiler's order. It calls the fixed TLS destination `chain-edge.envoy-gateway-system.svc:8443`. The aggregate vMCP listener binds pod loopback on 4483, with no Service. Validate through a private loopback forward. Pod readiness alone cannot prove the handshake. No managed issuer or gateway is installed by this step.
- Retained operation requires durable Keycloak storage, renewable certificates, a trusted read-only directory integration if used, and the approved bounded commissioning flow. The test issuer uses in-memory data and the test gateway certificate lasts two days. Do not promote those fixtures or point the bundle at existing public realms.

### Edit MCP permissions

Edit [`cedar-permissions.json`](shop/cedar-permissions.json). Keys are exact tool names. Each value lists the Keycloak-backed groups that Cedar permits; `@human` preserves the read-only grant for the existing human client. Use `[]` to remove all grants for a tool. Keycloak still controls membership, and the downstream API and gateway still enforce their own checks.

The separate [approved-operation allowlist](shop/approved.py) decides which OpenAPI operations may become tools. Changing Cedar grants cannot add an operation to that allowlist. Run the offline tests and render into a new release directory; review the diff in `cedar-policies.json` before applying the corresponding vMCP configuration. The JSON output is not a Kubernetes manifest. Verify an allowed and denied call after an approved rollout.

This release compiles a **snapshot** of six explicit APIs. It neither watches annotated Kubernetes Services nor revokes bindings on Service opt-out. Schema changes require review, regeneration and restart of the affected components. Recheck both discovery and calls to cached tool names. Dynamic opt-in and revocation remain a separate experiment.

## Verify and recover

After an approved local rollout, forward only `deployment/guitar-web` port 8000 in `guitar-shop` to `127.0.0.1:19809`. From the matching checkout run `python3 stack/smoke.py`. It checks the home page, a deep link, six live catalog and stock rows, CSS, JavaScript and six illustrations with GETs only. Persisted edits and valid stock changes are allowed. It does not test writes, login, MCP or the broker.

For restart verification, compare an approved test edit, inventory state, inbox and outbox records and broker state before and after one controlled restart at a time. [Storage initialization](shop/storage.py) inserts missing rows and only publishes the seed price on first creation. [The worker](shop/events.py) confirms publication and deduplicates event IDs on consumption. Preserve the broker's node identity and volume. PostgreSQL and RabbitMQ need a coordinated recovery point.

This is still a **single-order** demo for `DEMO-1` and `GC-01`. The completed order remains completed. Repeated purchases need a separate order model. Never run the disposable order scenario or its cleanup against a retained shop. The independent `./test-e2e` runner builds the same release, uses its shop payload in a fresh namespace and reuses the store, package and MCP templates with disposable identity and quota fixtures.

Roll back application code with the prior verified bundle and matching compatible configuration. Keep the original stores and claims. Do not delete the namespace or apply a blanket delete. StatefulSet claim retention protects against scaling down or deleting the controller. Explicitly deleting a PVC can still destroy its backing data under a Delete reclaim policy.
