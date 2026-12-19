# Tracing the Guitar Co lab

The [three Grafana recordings](../../README.md#guitar-co-tracing) are local evidence. The browser ran as an authenticated Viewer. No tunnel, DNS, public viewer or change to a live cluster is part of this branch.

## Choose a test

| Check | Verified scope |
|---|---|
| Python startup | Six original FastAPI apps, one process at a time. Each returned 403 to an anonymous POST and emitted one server span with the expected W3C parent and correlation header. App lifespan and workers were disabled. |
| Reservation | Real Uvicorn requests with SQLite in place of PostgreSQL, a synthetic actor header and test-managed SDK providers. Concurrent successful requests decremented stock once. Conflict returned 409. A 403 never entered the reservation function. |
| Delivery | The same HTTP outbox fed a private RabbitMQ 4.4.2 broker. Inventory published twice and Fulfillment acknowledged two deliveries with a single task and a duplicate recorded. The focused test calls the real publish and receive functions directly. |
| Visualization | Collector 0.164.0 to native macOS Tempo **3.1.2** and Grafana **13.2.3** over loopback. The Viewer queried both dashboards. Anonymous API requests returned 401, the Viewer received 403 on server settings and lacked save, edit, delete and admin rights. |
| Fresh K3s | Chart rendered, manifests and admission contracts checked. Runtime rollout, Cilium verdicts, all native exporters, the authenticated workflow with quotas and PostgreSQL, and the private VM viewer launcher still require a VM run. Tempo **2.10.5** is pinned in the Linux overlay and lacks a native macOS release. |

## Fresh cluster switch

Start in the repository root on this branch. Use the [Apple Silicon prerequisites](../README.md#quickstart), Helm 3 (rendered with 3.19.2) and Google Chrome for the viewer. Reserve four CPUs, 7 GiB for the VM plus host headroom, a 24 GiB sparse disk and loopback ports 19800–19809. The tracing profile is designed for a trusted, disposable, single-user host. It rejects elevated Mac memory pressure. A normal reading alone cannot establish spare capacity.

```sh
ARC_TRACING=1 KEEP_LAB=1 ./test-e2e
```

The switch is read once for a new VM. The default profile, including its networking, remains unchanged. Never use this bootstrap to replace a running CNI. Do not combine tracing with `BASELINE_ONLY=1`.

1. [Cilium bootstrap](cilium.py) derives the Lima profile from the pinned K3s template. It disables Flannel and the redundant K3s policy controller before first boot, retaining kube-proxy. Only an owned, empty guest waiting for CNI can receive the digest-checked Cilium 1.20.6 chart. IPAM uses the node's Pod CIDR. Hubble listens locally, with no UI, relay or L7 proxy.
2. [Storage](store.yaml) runs a private Collector, single-process Tempo and Grafana behind ClusterIP Services. The launcher generates separate random bootstrap and viewer secrets. Network policies restrict the OTLP ports to the lab workloads, Tempo reads to Grafana and Grafana ingress to a short-lived probe. OTLP is plaintext inside this isolated guest. Use authenticated, encrypted transport for any shared deployment.
3. [Native exporters](native.py) configure Envoy Gateway 1.10.1, Keycloak 26.8.3 and ToolHive vMCP 0.81.0. Keycloak uses OTLP/gRPC. vMCP uses OTLP/HTTP. The shared pod receives one additional policy for these exports. Envoy's tracing provider uses the private collector host and port. Recheck that syntax before upgrading Envoy Gateway.
4. A [MutatingAdmissionPolicy and Operator webhook](admission.py) on K3s 1.37 select matching app and system labels and the existing `services:app` command. Only the `app` container in Catalog, Inventory, Orders, Payments, Fulfillment and Delivery qualifies. Web, projection siblings, preconfigured pods and mismatched labels are excluded. The [pinned Operator 0.165.0 webhook and Python 0.66b3 image](admission.yaml) inject at creation time. Team templates keep their original `/deps` mount and read-only root. Inventory imports only the API inside `reserve()` and works without it.
5. Admission timeouts allow app startup. The tracing test fails on a missed injection, lost mount, extra SDK distribution or missing exporter evidence. The init image must be pullable. The generated webhook certificate lasts 48 hours. A retained VM is a short-lived lab.
6. The ordinary acceptance suite still checks narrow access, direct-call denials, duplicate delivery and 429 across renewal. [Hubble verification](hubble.py) requires a policy denial for the unrelated pod's TCP connection to the fixture. It does not extract a trace ID from encrypted traffic. [Trace verification](verify.py) checks Cilium endpoints, two interleaved Inventory HTTP requests, six server identities and native spans after the shop starts, business decisions, and two distinct AMQP traces. Require exit 0 and **PASS baseline and Guitar Co**.

This bootstrap downloads images and packages. An air-gapped mirror must cover Ubuntu, K3s, Helm, Cilium, the Operator manifest and images, the trace stack and all original lab dependencies. `OTEL_OPERATOR_MANIFEST` accepts a local byte-for-byte copy of the pinned release. Offline installation has not been tested.

## Open the viewer and roll back

After a passing retained run, set `STATE` to the exact directory printed by the runner, then run from the repository root.

```sh
export STATE
export RUN_ID="$(cat "$STATE/owner")" LIMA_HOME="$STATE/vm"
"$STATE/venv/bin/python" acceptance/tracing/store-lab.py open
```

The launcher uses an isolated Chrome profile and a short-lived in-cluster Viewer login over a loopback-only forward on port 19808. Close the tab to end the forward. The admin password stays out of the browser. Never share a state directory, session cookie or Secret. For a private check without a browser, use the same command ending in `verify` instead of `open`.

Grafana's **Guitar Co traces** dashboard shows the last 30 minutes. Follow **View this trace** from a trace ID or a span ID. Use **Back to traces** to switch between the HTTP decision and the message. If the list is empty, wait for indexing and refresh. The disposable Tempo target retains blocks for about two hours. Both stores use bounded ephemeral volumes. Pod replacement can discard data.

Close the viewer and run `./acceptance/cleanup "$STATE"` for a tagged, retained VM. It checks ownership before deleting the guest. Without `KEEP_LAB=1`, the runner cleans up on exit. A failure before the ownership tag requires checking the exact state, owner file and private Lima home before removing the new VM. Rerun `./test-e2e` without the switch for the baseline.

## Trace boundaries

- The HTTP relay builds its own `X-Correlation-ID`. Use the ID that reached Inventory. The relay uses raw Python HTTP clients and servers. Instrumenting urllib alone cannot continue that trace. The web projection is also a separate loopback hop.
- [Storage](../shop/storage.py) persists the topic, event ID, correlation UUID and body. The worker has no request context. A new producer trace starts when [Pika publishes](../shop/events.py). A consumer inherits that context. The pinned instrumentor wraps both the blocking and underlying channel. Two nested producer spans can describe **one** send. Count queue deliveries and inbox effects independently.
- Compare `correlation_id` on the server span to `messaging.conversation_id` after normalizing UUID hyphens. HTTP and AMQP traces have different IDs. The event ID `DEMO-1:reserved` is intentionally shared by the replay. It identifies a deduplication key. Logs show `published`, `consumed` and `duplicate` against the same UUIDs.
- Sampling is 100% for this short synthetic run. SQL polling, Redis command instrumentation, JDBC and cache instrumentation are disabled. The Collector limits service names, attributes and values before storage, drops events and spans with links and clears status text. No raw headers, SQL, MCP arguments, cookies, request bodies or per-user labels belong in Tempo. Monitor resource pressure and collector failures before expanding scope.

## Focused local replay

From `acceptance/`, use a private virtual environment outside the checkout. These checks need no cluster, host kubeconfig or cloud login.

```sh
umask 077
export ARC_BROKER_HOME="$(mktemp -d)"
uv venv --python 3.12 "$ARC_BROKER_HOME/venv"
source "$ARC_BROKER_HOME/venv/bin/activate"
uv pip install fastapi==0.116.1 uvicorn==0.35.0 'psycopg[binary]==3.2.13' \
  pika==1.3.2 redis==6.4.0 httpx==0.28.1 pyjwt==2.10.1 cryptography==51.0.1 pyyaml==6.0.3 \
  opentelemetry-sdk==1.45.3 opentelemetry-distro==0.66b3 \
  opentelemetry-instrumentation-fastapi==0.66b3 opentelemetry-instrumentation-pika==0.66b3 \
  opentelemetry-exporter-otlp-proto-http==1.45.3
python -B -m unittest tracing.test_auto tracing.test_http tracing.test_inventory
python -B -m unittest tracing.test_native tracing.test_boundary tracing.admission_test
python -B tracing/store-lab.py check
curl -fsSL https://helm.cilium.io/cilium-1.20.6.tgz -o "$ARC_BROKER_HOME/cilium.tgz"
python -B tracing/cilium.py check --chart "$ARC_BROKER_HOME/cilium.tgz"
```

For actual message delivery on Apple Silicon, use [RabbitMQ's generic archive](https://github.com/rabbitmq/rabbitmq-server/releases/tag/v4.4.2) and the [Erlang Ecosystem Foundation's ARM64 build](https://github.com/erlef/otp_builds/releases/tag/OTP-29.2). These commands verify the archives before extraction. Keep the directory private. The probe starts its own broker and epmd with generated credentials and loopback ports 24779, 24782 and 24783. It stops both processes and removes their session directory before exporting any spans.

```sh
(
  set -eu
  cd "$ARC_BROKER_HOME"
  curl -fsSLO https://github.com/rabbitmq/rabbitmq-server/releases/download/v4.4.2/rabbitmq-server-generic-unix-4.4.2.tar.xz
  curl -fsSLO https://github.com/erlef/otp_builds/releases/download/OTP-29.2/otp-aarch64-apple-darwin.tar.gz
  shasum -a 256 -c - <<'SUMS'
0760d7f6e6701efce0cd2dd54a74eb17676b82934247b46cf674137c98d99280  rabbitmq-server-generic-unix-4.4.2.tar.xz
f9fce77979a54aac1e0a8a7b95c1fa4c2d2e54b4151901dec811b5998384efbb  otp-aarch64-apple-darwin.tar.gz
SUMS
  mkdir otp
  tar -xzf otp-aarch64-apple-darwin.tar.gz -C otp
  tar -xf rabbitmq-server-generic-unix-4.4.2.tar.xz
)
python -B tracing/macos/run.py --check
python -B tracing/macos/run.py --run
```

The default probe tests W3C caller parents. The recorded run used `--root-http` to start the trace at Inventory. With a private local Collector already on loopback, append `--endpoint http://127.0.0.1:24918/v1/traces` to export only the validated synthetic spans. The probe never starts Grafana or installs a service. Deactivate the virtual environment and discard the temporary directory after use.
