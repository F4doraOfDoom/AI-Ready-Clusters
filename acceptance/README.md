# AI Ready Clusters

A disposable acceptance test for a person commissioning a limited agent. Everything runs locally using synthetic identities and data. No workplace account or cloud tenant is required.

## Quickstart

On Apple Silicon macOS install Lima with VZ support (tested 2.3.1), uv, curl, OpenSSL 3 and Bash. Put limactl on PATH. Allow four virtual CPUs, 4 GiB guest RAM, an 18 GiB sparse disk and free loopback ports 19800–19809. Use a clean writable directory and a trusted single-user machine. The script downloads the pinned Ubuntu image, K3s, gateway manifests, container images, Python packages and a headless Chromium build. Debian packages and pip dependencies inside Pods also need Internet access. This is an online bootstrap. It does not use a host kubecontext. There is no existing-cluster mode.

```sh
./test-e2e
```

For an installed stable Chrome use `LOCAL_CHROME=1 ./test-e2e`. The Makefile is optional. On a Mac without an accepted Xcode license, use the shell entry point directly. An agent asked to “test this repo” uses the same script. The separate offline smoke check is `python3 -m unittest discover -s tests`.

## Evidence and boundaries

The driver creates a random Lima VM and labels its test namespace. Each VM owns a single K3s cluster. Fixed object names are isolated by VM. The success criteria include a fresh interactive authorization code login, a role-restricted grant, known-name denials, real MCP list and call, an approved reversible write, a 429 on renewal and a shared cap. The expiry check deliberately waits for the JWT lifetime. Failure exits nonzero. The evidence directory contains only stage and test summaries. Never share the Lima state directory.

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

The Apple Silicon profile uses K3s v1.37.4+k3s1, Ubuntu 26.04 ARM64, Samba AD DC 4.22.11 on Debian trixie, Keycloak 26.8.3, vMCP 0.81.0, Envoy Gateway 1.10.1, K3s Gateway API CRDs, Envoy 1.40.2, Envoy RLS a7a61514 and Redis 7.4.7. See isolated.yaml, packages.sh, keycloak/, vmcp.yaml and envoy/install.py for pins. PyPI transitive dependencies in the application container and Debian transitive dependencies are not fully locked. Future mirror snapshots may be needed when package versions rotate.

Before quota assertions, the harness verifies wrong-audience and unauthorized requests directly against both Envoy pods, checks that an unrelated pod cannot reach FastAPI and requires a successful warm-up GET. It allows up to three warm-up attempts for transient 5xx responses. It then waits for the next quota minute and runs strict assertions without write retries. The workload used only for readiness has no write role.
